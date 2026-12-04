"""Tests HTTP isolés des routes de cycle de vie des QR publics.

Les dépendances DB et d'identité sont remplacées : aucun accès à Neon/Supabase
et aucun démarrage du lifespan applicatif ne sont nécessaires.
"""
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from app import security
from app.api import endpoints_cards
from app.main import app


@pytest.fixture
def client():
    async def override_db():
        yield object()

    app.dependency_overrides[endpoints_cards.get_db] = override_db
    test_client = TestClient(app)
    try:
        yield test_client
    finally:
        app.dependency_overrides.clear()


def authenticate_as(role: str, user_pk: int = 7):
    async def current_user():
        return SimpleNamespace(role=role, user_pk=user_pk, is_active=True)

    app.dependency_overrides[security.get_current_studio_user] = current_user


def test_teacher_can_call_qr_creation_route(client, monkeypatch):
    authenticate_as("professeur")
    create_links = AsyncMock(return_value=[{
        "qr_link_pk": 42,
        "card_pk": 10,
        "token": "opaque-token",
        "signature": "signed-token",
    }])
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "create_public_qr_links",
        create_links,
    )

    response = client.post("/cards/public-qr-links", json={"card_pks": [10]})

    assert response.status_code == 200
    assert response.json()[0]["qr_link_pk"] == 42
    create_links.assert_awaited_once()


def test_student_cannot_call_qr_creation_route(client, monkeypatch):
    authenticate_as("etudiant")
    create_links = AsyncMock()
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "create_public_qr_links",
        create_links,
    )

    response = client.post("/cards/public-qr-links", json={"card_pks": [10]})

    assert response.status_code == 403
    create_links.assert_not_awaited()


def test_teacher_can_call_qr_revocation_route(client, monkeypatch):
    authenticate_as("professeur")
    revoke = AsyncMock(return_value=True)
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "revoke_public_qr_link",
        revoke,
    )

    response = client.post("/cards/public-qr-links/42/revoke")

    assert response.status_code == 200
    assert response.json() == {"detail": "Lien QR révoqué"}
    revoke.assert_awaited_once()


def test_student_cannot_call_qr_revocation_route(client, monkeypatch):
    authenticate_as("etudiant")
    revoke = AsyncMock(return_value=True)
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "revoke_public_qr_link",
        revoke,
    )

    response = client.post("/cards/public-qr-links/42/revoke")

    assert response.status_code == 403
    revoke.assert_not_awaited()


def test_public_qr_card_success_is_not_cached(client, monkeypatch):
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "get_public_card_from_qr",
        AsyncMock(return_value=object()),
    )
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "public_card_payload",
        lambda *_args: {"front": "Ciao", "back": "Bonjour"},
    )

    response = client.get("/public/cards/qr/token/signature")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"


def test_public_qr_card_not_found_is_not_cached(client, monkeypatch):
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "get_public_card_from_qr",
        AsyncMock(return_value=None),
    )

    response = client.get("/public/cards/qr/token/signature")

    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"


def test_public_qr_audio_success_is_not_cached(client, monkeypatch):
    card = SimpleNamespace(
        audio=SimpleNamespace(audio_data="data:audio/mpeg;base64,AA==", content_type="audio/mpeg")
    )
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "get_public_card_from_qr",
        AsyncMock(return_value=card),
    )
    monkeypatch.setattr(
        endpoints_cards.crud_card_audio,
        "_decode_audio_data_uri",
        lambda _value: b"audio-bytes",
    )

    response = client.get("/public/cards/qr/token/signature/audio")

    assert response.status_code == 200
    assert response.content == b"audio-bytes"
    assert response.headers["cache-control"] == "no-store"


def test_public_qr_audio_not_found_is_not_cached(client, monkeypatch):
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "get_public_card_from_qr",
        AsyncMock(return_value=None),
    )

    response = client.get("/public/cards/qr/token/signature/audio")

    assert response.status_code == 404
    assert response.headers["cache-control"] == "no-store"


def test_invalid_public_qr_audio_is_not_cached_on_server_error(client, monkeypatch):
    card = SimpleNamespace(
        audio=SimpleNamespace(audio_data="invalid", content_type="audio/mpeg")
    )
    monkeypatch.setattr(
        endpoints_cards.crud_public_card_qr,
        "get_public_card_from_qr",
        AsyncMock(return_value=card),
    )

    def invalid_audio(_value):
        raise endpoints_cards.crud_card_audio.CardAudioValidationError("internal detail")

    monkeypatch.setattr(
        endpoints_cards.crud_card_audio,
        "_decode_audio_data_uri",
        invalid_audio,
    )

    response = client.get("/public/cards/qr/token/signature/audio")

    assert response.status_code == 500
    assert response.headers["cache-control"] == "no-store"
    assert "internal detail" not in response.text
