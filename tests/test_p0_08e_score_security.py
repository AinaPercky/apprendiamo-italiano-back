from datetime import datetime
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import endpoints_users


class AsyncCall:
    def __init__(self, value):
        self.value = value
        self.calls = 0

    async def __call__(self, *args, **kwargs):
        self.calls += 1
        return self.value


def async_return(value):
    return AsyncCall(value)


async def async_none(*_args, **_kwargs):
    return None


async def async_false(*_args, **_kwargs):
    return False


def score_payload(deck_pk=8, card_pk=17):
    return SimpleNamespace(deck_pk=deck_pk, card_pk=card_pk)


@pytest.mark.asyncio
async def test_score_rejects_missing_or_unpublished_deck_before_writing(monkeypatch):
    monkeypatch.setattr(endpoints_users.crud_access, "get_quiz_accessible_deck", async_none)
    write = async_return(SimpleNamespace())
    monkeypatch.setattr(endpoints_users.crud_users, "create_score", write)

    with pytest.raises(HTTPException) as error:
        await endpoints_users.create_user_score(
            score_data=score_payload(),
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 404
    assert write.calls == 0


@pytest.mark.asyncio
async def test_score_requires_active_subscription_before_writing(monkeypatch):
    monkeypatch.setattr(
        endpoints_users.crud_access,
        "get_quiz_accessible_deck",
        async_return(SimpleNamespace()),
    )
    monkeypatch.setattr(
        endpoints_users.crud_access,
        "access_response",
        async_return(SimpleNamespace(allowed=False)),
    )
    write = async_return(SimpleNamespace())
    monkeypatch.setattr(endpoints_users.crud_users, "create_score", write)

    with pytest.raises(HTTPException) as error:
        await endpoints_users.create_user_score(
            score_data=score_payload(),
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 402
    assert write.calls == 0


@pytest.mark.asyncio
async def test_score_rejects_card_that_does_not_belong_to_deck(monkeypatch):
    monkeypatch.setattr(
        endpoints_users.crud_access,
        "get_quiz_accessible_deck",
        async_return(SimpleNamespace()),
    )
    monkeypatch.setattr(
        endpoints_users.crud_access,
        "access_response",
        async_return(SimpleNamespace(allowed=True)),
    )
    monkeypatch.setattr(endpoints_users.crud_quiz, "card_belongs_to_deck", async_false)
    write = async_return(SimpleNamespace())
    monkeypatch.setattr(endpoints_users.crud_users, "create_score", write)

    with pytest.raises(HTTPException) as error:
        await endpoints_users.create_user_score(
            score_data=score_payload(),
            current_user=SimpleNamespace(user_pk=4, role="etudiant"),
            db=object(),
        )

    assert error.value.status_code == 404
    assert write.calls == 0


@pytest.mark.asyncio
async def test_score_preserves_legacy_card_only_submission(monkeypatch):
    monkeypatch.setattr(endpoints_users.crud_users, "card_exists", async_return(True))
    create = async_return(
        SimpleNamespace(
            score_pk=1, user_pk=4, deck_pk=None, card_pk=17, score=80,
            is_correct=True, time_spent=12, quiz_type="classique",
            created_at=datetime.utcnow(),
        )
    )
    monkeypatch.setattr(endpoints_users.crud_users, "create_score", create)

    response = await endpoints_users.create_user_score(
        score_data=score_payload(deck_pk=None, card_pk=17),
        current_user=SimpleNamespace(user_pk=4, role="etudiant"),
        db=object(),
    )

    assert response.user_pk == 4
    assert create.calls == 1


@pytest.mark.asyncio
async def test_score_without_deck_or_card_keeps_legacy_behavior(monkeypatch):
    create = async_return(
        SimpleNamespace(
            score_pk=2, user_pk=4, deck_pk=None, card_pk=None, score=60,
            is_correct=False, time_spent=None, quiz_type="classique",
            created_at=datetime.utcnow(),
        )
    )
    monkeypatch.setattr(endpoints_users.crud_users, "create_score", create)

    response = await endpoints_users.create_user_score(
        score_data=score_payload(deck_pk=None, card_pk=None),
        current_user=SimpleNamespace(user_pk=4, role="etudiant"),
        db=object(),
    )

    assert response.score_pk == 2
    assert create.calls == 1


def test_user_score_schema_rejects_negative_time_and_non_positive_references():
    from pydantic import ValidationError
    from app.schemas import UserScoreCreate

    base = {"score": 50, "is_correct": False}
    with pytest.raises(ValidationError):
        UserScoreCreate(**base, time_spent=-1)
    with pytest.raises(ValidationError):
        UserScoreCreate(**base, deck_pk=0)
    with pytest.raises(ValidationError):
        UserScoreCreate(**base, card_pk=0)
