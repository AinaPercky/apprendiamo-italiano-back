"""Liens QR publics et sécurisés pour la consultation d'une seule flashcard."""

import hashlib
import hmac
import os
import secrets
from datetime import datetime, timezone
from typing import Iterable, Optional

from sqlalchemy import select, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from . import models
from .security import SECRET_KEY


_QR_SIGNATURE_KEY = os.getenv("QR_LINK_SECRET", SECRET_KEY).encode("utf-8")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _sign_token(token: str) -> str:
    return hmac.new(_QR_SIGNATURE_KEY, token.encode("utf-8"), hashlib.sha256).hexdigest()


def _valid_signature(token: str, signature: str) -> bool:
    return hmac.compare_digest(_sign_token(token), signature)


async def _teacher_owned_card_ids(
    db: AsyncSession,
    card_pks: list[int],
    user_pk: int,
) -> set[int]:
    """Retourne les cartes liées à au moins un deck créé par le professeur.

    Les relations many-to-many et le champ historique cards.deck_pk sont
    consultés afin de préserver les cartes créées avant la migration M2M.
    """
    if not card_pks:
        return set()

    association_result = await db.execute(
        select(models.deck_cards.c.card_pk)
        .join(models.Deck, models.Deck.deck_pk == models.deck_cards.c.deck_pk)
        .where(
            models.deck_cards.c.card_pk.in_(card_pks),
            models.Deck.created_by == user_pk,
        )
    )
    owned_ids = set(association_result.scalars().all())

    legacy_result = await db.execute(
        select(models.Card.card_pk)
        .join(models.Deck, models.Deck.deck_pk == models.Card.deck_pk)
        .where(
            models.Card.card_pk.in_(card_pks),
            models.Deck.created_by == user_pk,
        )
    )
    owned_ids.update(legacy_result.scalars().all())
    return owned_ids


async def create_public_qr_links(
    db: AsyncSession,
    card_pks: Iterable[int],
    current_user: models.User,
) -> list[dict]:
    requested = list(dict.fromkeys(card_pks))
    if not requested:
        raise ValueError("Aucune carte demandée")

    cards_result = await db.execute(
        select(models.Card.card_pk).where(models.Card.card_pk.in_(requested))
    )
    found = set(cards_result.scalars().all())
    missing = sorted(set(requested) - found)
    if missing:
        raise ValueError(f"Cartes introuvables : {', '.join(map(str, missing))}")

    if current_user.role != "admin":
        owned_ids = await _teacher_owned_card_ids(db, requested, current_user.user_pk)
        forbidden = sorted(set(requested) - owned_ids)
        if forbidden:
            raise PermissionError("Vous ne pouvez créer un QR que pour les cartes de vos propres decks")

    links: list[dict] = []
    for card_pk in requested:
        token = secrets.token_urlsafe(32)
        link = models.CardPublicQRLink(
            card_pk=card_pk,
            token_hash=_token_hash(token),
            created_by=current_user.user_pk,
        )
        db.add(link)
        links.append((link, token))

    await db.flush()
    response_links = [
        {
            "qr_link_pk": link.qr_link_pk,
            "card_pk": link.card_pk,
            "token": token,
            "signature": _sign_token(token),
        }
        for link, token in links
    ]
    await db.commit()
    return response_links


async def revoke_public_qr_link(
    db: AsyncSession,
    qr_link_pk: int,
    current_user: models.User,
) -> bool:
    result = await db.execute(
        select(models.CardPublicQRLink).where(
            models.CardPublicQRLink.qr_link_pk == qr_link_pk
        )
    )
    link = result.scalar_one_or_none()
    if link is None:
        return False

    # Les anciens liens n'ont pas de créateur enregistré : seul un admin
    # peut les révoquer, afin de ne pas attribuer leur propriété par supposition.
    if current_user.role != "admin" and link.created_by != current_user.user_pk:
        raise PermissionError("Vous ne pouvez révoquer que les QR codes que vous avez créés")

    if link.revoked_at is None:
        link.revoked_at = datetime.now(timezone.utc)
        await db.commit()
    return True


async def get_public_card_from_qr(
    db: AsyncSession,
    token: str,
    signature: str,
) -> Optional[models.Card]:
    if not _valid_signature(token, signature):
        return None

    result = await db.execute(
        select(models.CardPublicQRLink)
        .options(selectinload(models.CardPublicQRLink.card).selectinload(models.Card.audio))
        .where(
            models.CardPublicQRLink.token_hash == _token_hash(token),
            models.CardPublicQRLink.revoked_at.is_(None),
        )
    )
    link = result.scalar_one_or_none()
    return link.card if link else None


def public_card_payload(card: models.Card, token: str, signature: str) -> dict:
    audio = card.audio
    audio_url = f"/public/cards/qr/{token}/{signature}/audio" if audio else None
    return {
        "front": card.front,
        "back": card.back,
        "pronunciation": card.pronunciation,
        "image": card.image,
        "explanation_it": card.explanation_it,
        "translation_en": card.translation_en,
        "translation_de": card.translation_de,
        "translation_mg": card.translation_mg,
        "example": card.example,
        "tags": card.tags or [],
        "audio_url": audio_url,
        "audio_filename": audio.filename if audio else None,
    }
