from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException
from sqlalchemy.dialects import postgresql

from app import crud_access, crud_quiz
from app.api import endpoints_quiz


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeDatabase:
    def __init__(self, value=None):
        self.value = value
        self.statement = None

    async def get(self, model, key):
        return self.value

    async def execute(self, statement):
        self.statement = statement
        return ScalarResult(self.value)


def test_quiz_card_membership_query_supports_many_to_many_and_legacy_link():
    db = FakeDatabase(value=17)

    assert pytest.mark.asyncio

    async def run():
        assert await crud_quiz.card_belongs_to_deck(db, card_pk=17, deck_pk=8) is True

    import asyncio
    asyncio.run(run())
    sql = str(db.statement.compile(dialect=postgresql.dialect()))
    assert "cards.deck_pk" in sql
    assert "deck_cards.deck_pk" in sql
    assert "deck_cards.card_pk" in sql


@pytest.mark.asyncio
async def test_card_membership_returns_false_when_card_is_not_linked_to_deck():
    db = FakeDatabase(value=None)
    assert await crud_quiz.card_belongs_to_deck(db, card_pk=17, deck_pk=8) is False


@pytest.mark.asyncio
async def test_student_cannot_use_private_or_unpublished_deck():
    private_deck = SimpleNamespace(visibility="private", published_at=None)
    db = FakeDatabase(value=private_deck)
    student = SimpleNamespace(user_pk=4, role="etudiant")

    assert await crud_access.get_quiz_accessible_deck(db, student, 8) is None


@pytest.mark.asyncio
async def test_student_can_use_published_global_deck():
    published_deck = SimpleNamespace(visibility="global", published_at=datetime.utcnow())
    db = FakeDatabase(value=published_deck)
    student = SimpleNamespace(user_pk=4, role="etudiant")

    assert await crud_access.get_quiz_accessible_deck(db, student, 8) is published_deck


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["admin", "professeur"])
async def test_teacher_and_admin_keep_access_to_private_drafts(role):
    private_deck = SimpleNamespace(visibility="private", published_at=None)
    db = FakeDatabase(value=private_deck)
    user = SimpleNamespace(user_pk=4, role=role)

    assert await crud_access.get_quiz_accessible_deck(db, user, 8) is private_deck


@pytest.mark.asyncio
async def test_start_quiz_rejects_unpublished_deck_before_subscription_or_selection(monkeypatch):
    monkeypatch.setattr(endpoints_quiz.crud_access, "get_quiz_accessible_deck", async_lambda_none)
    access = async_return(SimpleNamespace(allowed=True))
    selection = async_return(([], 1, "unused"))
    monkeypatch.setattr(endpoints_quiz.crud_access, "access_response", access)
    monkeypatch.setattr(endpoints_quiz.crud_quiz, "select_cards_for_quiz", selection)

    with pytest.raises(HTTPException) as error:
        await endpoints_quiz.start_quiz(
            config=SimpleNamespace(deck_pk=8, card_count=5, quiz_type="classique"),
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 404
    assert access.calls == 0
    assert selection.calls == 0


@pytest.mark.asyncio
async def test_start_quiz_preserves_subscription_required_status(monkeypatch):
    monkeypatch.setattr(
        endpoints_quiz.crud_access,
        "get_quiz_accessible_deck",
        async_return(SimpleNamespace(visibility="global", published_at=datetime.utcnow())),
    )
    monkeypatch.setattr(
        endpoints_quiz.crud_access,
        "access_response",
        async_return(SimpleNamespace(allowed=False)),
    )

    with pytest.raises(HTTPException) as error:
        await endpoints_quiz.start_quiz(
            config=SimpleNamespace(deck_pk=8, card_count=5, quiz_type="classique"),
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 402


@pytest.mark.asyncio
async def test_record_answer_rejects_card_from_another_deck_before_writing(monkeypatch):
    monkeypatch.setattr(
        endpoints_quiz.crud_access,
        "get_quiz_accessible_deck",
        async_return(SimpleNamespace(visibility="global", published_at=datetime.utcnow())),
    )
    monkeypatch.setattr(
        endpoints_quiz.crud_access,
        "access_response",
        async_return(SimpleNamespace(allowed=True)),
    )
    monkeypatch.setattr(endpoints_quiz.crud_quiz, "card_belongs_to_deck", async_lambda_false)
    update = async_return(SimpleNamespace())
    monkeypatch.setattr(endpoints_quiz.crud_quiz, "update_card_performance", update)

    with pytest.raises(HTTPException) as error:
        await endpoints_quiz.record_answer(
            card_pk=17,
            deck_pk=8,
            is_correct=True,
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 404
    assert update.calls == 0


@pytest.mark.asyncio
async def test_record_answer_preserves_subscription_required_status(monkeypatch):
    monkeypatch.setattr(
        endpoints_quiz.crud_access,
        "get_quiz_accessible_deck",
        async_return(SimpleNamespace(visibility="global", published_at=datetime.utcnow())),
    )
    monkeypatch.setattr(
        endpoints_quiz.crud_access,
        "access_response",
        async_return(SimpleNamespace(allowed=False)),
    )
    membership = async_return(True)
    monkeypatch.setattr(endpoints_quiz.crud_quiz, "card_belongs_to_deck", membership)

    with pytest.raises(HTTPException) as error:
        await endpoints_quiz.record_answer(
            card_pk=17,
            deck_pk=8,
            is_correct=True,
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 402
    assert membership.calls == 0


class AsyncCall:
    def __init__(self, value):
        self.value = value
        self.calls = 0

    async def __call__(self, *args, **kwargs):
        self.calls += 1
        return self.value


def async_return(value):
    return AsyncCall(value)


async def async_lambda_none(*_args, **_kwargs):
    return None


async def async_lambda_false(*_args, **_kwargs):
    return False
