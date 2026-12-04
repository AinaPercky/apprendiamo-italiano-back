from datetime import datetime, timezone
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.api import endpoints_audios, endpoints_cards
from app import crud_audios, crud_cards


class FakeDatabase:
    def __init__(self):
        self.commits = 0
        self.refreshes = 0

    async def commit(self):
        self.commits += 1

    async def refresh(self, _item):
        self.refreshes += 1


@pytest.mark.asyncio
async def test_teacher_can_publish_own_deck(monkeypatch):
    deck = SimpleNamespace(deck_pk=3, created_by=12, visibility="private", published_at=None)
    async def get_deck(_db, _deck_pk):
        return deck
    async def set_publication(_db, item, published):
        item.visibility = "global" if published else "private"
        item.published_at = datetime.now(timezone.utc) if published else None
        return item

    monkeypatch.setattr(endpoints_cards.crud_cards, "get_deck", get_deck)
    monkeypatch.setattr(endpoints_cards.crud_cards, "set_deck_publication", set_publication)

    result = await endpoints_cards.publish_deck(
        3, object(), SimpleNamespace(user_pk=12, role="professeur")
    )
    assert result.visibility == "global"
    assert result.published_at is not None


@pytest.mark.asyncio
async def test_teacher_cannot_publish_another_teachers_deck(monkeypatch):
    deck = SimpleNamespace(deck_pk=3, created_by=99)
    async def get_deck(_db, _deck_pk):
        return deck
    async def forbidden_update(*_args, **_kwargs):
        raise AssertionError("publication must not be called")

    monkeypatch.setattr(endpoints_cards.crud_cards, "get_deck", get_deck)
    monkeypatch.setattr(endpoints_cards.crud_cards, "set_deck_publication", forbidden_update)

    with pytest.raises(HTTPException) as exc:
        await endpoints_cards.publish_deck(
            3, object(), SimpleNamespace(user_pk=12, role="professeur")
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_admin_can_unpublish_deck_without_creator(monkeypatch):
    deck = SimpleNamespace(deck_pk=3, created_by=None)
    async def get_deck(_db, _deck_pk):
        return deck
    async def set_publication(_db, item, published):
        item.visibility = "global" if published else "private"
        item.published_at = datetime.now(timezone.utc) if published else None
        return item

    monkeypatch.setattr(endpoints_cards.crud_cards, "get_deck", get_deck)
    monkeypatch.setattr(endpoints_cards.crud_cards, "set_deck_publication", set_publication)

    result = await endpoints_cards.unpublish_deck(
        3, object(), SimpleNamespace(user_pk=1, role="admin")
    )
    assert result.visibility == "private"
    assert result.published_at is None


@pytest.mark.asyncio
async def test_teacher_can_publish_own_audio(monkeypatch):
    audio = SimpleNamespace(id=8, created_by=12)
    async def get_audio(_db, _audio_id):
        return audio
    async def set_publication(_db, item, published):
        item.visibility = "global" if published else "private"
        item.published_at = datetime.now(timezone.utc) if published else None
        return item
    monkeypatch.setattr(endpoints_audios.crud_audios, "get_audio_item_record", get_audio)
    monkeypatch.setattr(endpoints_audios.crud_audios, "set_audio_publication", set_publication)
    monkeypatch.setattr(
        endpoints_audios.crud_audios,
        "_serialize_audio_item",
        lambda item: item,
    )

    result = await endpoints_audios.publish_audio(
        8, object(), SimpleNamespace(user_pk=12, role="professeur")
    )
    assert result.visibility == "global"
    assert result.published_at is not None


@pytest.mark.asyncio
async def test_teacher_cannot_unpublish_another_teachers_audio(monkeypatch):
    audio = SimpleNamespace(id=8, created_by=99)
    async def get_audio(_db, _audio_id):
        return audio
    async def forbidden_update(*_args, **_kwargs):
        raise AssertionError("publication must not be called")
    monkeypatch.setattr(endpoints_audios.crud_audios, "get_audio_item_record", get_audio)
    monkeypatch.setattr(endpoints_audios.crud_audios, "set_audio_publication", forbidden_update)

    with pytest.raises(HTTPException) as exc:
        await endpoints_audios.unpublish_audio(
            8, object(), SimpleNamespace(user_pk=12, role="professeur")
        )
    assert exc.value.status_code == 403


@pytest.mark.asyncio
async def test_publication_helpers_are_idempotent_and_use_utc_timestamps():
    db = FakeDatabase()
    published_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
    deck = SimpleNamespace(visibility="global", published_at=published_at)
    audio = SimpleNamespace(visibility="global", published_at=published_at)

    await crud_cards.set_deck_publication(db, deck, published=True)
    await crud_audios.set_audio_publication(db, audio, published=True)
    assert deck.published_at == published_at
    assert audio.published_at == published_at

    await crud_cards.set_deck_publication(db, deck, published=False)
    await crud_audios.set_audio_publication(db, audio, published=False)
    assert (deck.visibility, deck.published_at) == ("private", None)
    assert (audio.visibility, audio.published_at) == ("private", None)
    assert db.commits == 4
    assert db.refreshes == 4



@pytest.mark.asyncio
async def test_student_card_access_requires_published_deck_and_active_access(monkeypatch):
    from app.api import endpoints_cards

    class ScalarResult:
        def __init__(self, values):
            self.values = values
        def scalars(self):
            return self
        def all(self):
            return self.values

    class FakeDB:
        def __init__(self, published_ids, legacy_deck=None):
            self.published_ids = published_ids
            self.legacy_deck = legacy_deck
        async def execute(self, _query):
            return ScalarResult(self.published_ids)
        async def get(self, _model, _pk):
            return self.legacy_deck

    user = SimpleNamespace(user_pk=7, role="etudiant")
    card = SimpleNamespace(deck_pk=None)

    # Aucun deck publié : la carte est retirée du catalogue étudiant.
    assert await endpoints_cards._student_card_access_error(
        FakeDB([]), user, 21, card
    ) == 404

    async def access_denied(_db, _user, _kind, _deck_id):
        return SimpleNamespace(allowed=False)
    monkeypatch.setattr(endpoints_cards.crud_access, "access_response", access_denied)
    assert await endpoints_cards._student_card_access_error(
        FakeDB([4]), user, 21, card
    ) == 402

    async def access_allowed(_db, _user, _kind, _deck_id):
        return SimpleNamespace(allowed=True)
    monkeypatch.setattr(endpoints_cards.crud_access, "access_response", access_allowed)
    assert await endpoints_cards._student_card_access_error(
        FakeDB([4]), user, 21, card
    ) is None


@pytest.mark.asyncio
async def test_student_card_remains_accessible_through_another_published_deck(monkeypatch):
    from app.api import endpoints_cards

    class ScalarResult:
        def scalars(self):
            return self
        def all(self):
            return [8]

    class FakeDB:
        async def execute(self, _query):
            return ScalarResult()
        async def get(self, _model, _pk):
            return None

    async def access(_db, _user, _kind, deck_id):
        return SimpleNamespace(allowed=(deck_id == 8))
    monkeypatch.setattr(endpoints_cards.crud_access, "access_response", access)

    result = await endpoints_cards._student_card_access_error(
        FakeDB(),
        SimpleNamespace(user_pk=7, role="etudiant"),
        21,
        SimpleNamespace(deck_pk=3),  # deck principal potentiellement dépublié
    )
    assert result is None


@pytest.mark.asyncio
async def test_unpublished_audio_is_not_readable_by_student_or_anonymous():
    from app.audio_access import can_read_audio_item

    item = SimpleNamespace(visibility="private", published_at=None, created_by=12)
    student = SimpleNamespace(user_pk=12, role="etudiant")
    assert await can_read_audio_item(object(), item, student) is False
    assert await can_read_audio_item(object(), item, None) is False


@pytest.mark.asyncio
async def test_published_audio_is_public_and_teacher_can_read_own_private_audio():
    from app.audio_access import can_read_audio_item

    public_item = SimpleNamespace(visibility="global", published_at=datetime.now(timezone.utc), created_by=12)
    private_item = SimpleNamespace(visibility="private", published_at=None, created_by=12)
    teacher = SimpleNamespace(user_pk=12, role="professeur")
    assert await can_read_audio_item(object(), public_item, None) is True
    assert await can_read_audio_item(object(), private_item, teacher) is True
