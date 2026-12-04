# app/api/endpoints_cards.py
from fastapi import APIRouter, Depends, Query, HTTPException, File, UploadFile, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from .. import crud_access, crud_cards, crud_decks, crud_card_audio, crud_public_card_qr, schemas
from ..database import get_db
from ..security import get_current_active_user, get_current_studio_user, require_teacher_or_admin
from ..permissions import require_permission
from .. import models

router = APIRouter(
    prefix="", 
    tags=["decks", "cards"]
)

# === DECKS ===
@router.post("/decks/", response_model=schemas.DeckSimple)
async def create_deck(
    deck: schemas.DeckCreate,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_teacher_or_admin),
):
    return await crud_cards.create_deck(db, deck, created_by=current_user.user_pk)

@router.get("/decks/", response_model=List[schemas.Deck])
async def read_decks(
    skip: int = 0,
    limit: int = 10,
    search: str = Query(None),
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_active_user),
):
    decks = await crud_cards.get_decks(
        db,
        skip=skip,
        limit=limit,
        search=search,
        published_only=current_user.role == "etudiant",
    )
    if current_user.role == "etudiant":
        for deck in decks:
            access = await crud_access.access_response(db, current_user, "deck", deck.deck_pk)
            if not access.allowed:
                # Aperçu du catalogue sans exposer les cartes d'un deck non activé.
                deck.cards = []
    return decks

@router.get("/decks/{deck_pk}", response_model=schemas.Deck)
async def read_deck(
    deck_pk: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_active_user),
):
    deck = await crud_cards.get_deck(db, deck_pk)
    if not deck:
        raise HTTPException(status_code=404, detail="Deck not found")
    if current_user.role == "etudiant":
        if deck.visibility != "global" or deck.published_at is None:
            raise HTTPException(status_code=404, detail="Deck not found")
        access = await crud_access.access_response(db, current_user, "deck", deck_pk)
        if not access.allowed:
            deck.cards = []
    return deck

@router.post("/decks/{deck_pk}/publish", response_model=schemas.DeckSimple)
async def publish_deck(
    deck_pk: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_permission("content:publish")),
):
    deck = await crud_cards.get_deck(db, deck_pk)
    if deck is None:
        raise HTTPException(status_code=404, detail="Deck not found")
    if current_user.role != "admin" and deck.created_by != current_user.user_pk:
        raise HTTPException(status_code=403, detail="Vous ne pouvez publier que vos propres decks")
    return await crud_cards.set_deck_publication(db, deck, published=True)


@router.post("/decks/{deck_pk}/unpublish", response_model=schemas.DeckSimple)
async def unpublish_deck(
    deck_pk: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_permission("content:publish")),
):
    deck = await crud_cards.get_deck(db, deck_pk)
    if deck is None:
        raise HTTPException(status_code=404, detail="Deck not found")
    if current_user.role != "admin" and deck.created_by != current_user.user_pk:
        raise HTTPException(status_code=403, detail="Vous ne pouvez dépublier que vos propres decks")
    return await crud_cards.set_deck_publication(db, deck, published=False)


@router.delete("/decks/{deck_pk}")
async def delete_deck(
    deck_pk: int,
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    deleted = await crud_decks.delete_deck(db, deck_pk)
    if not deleted:
        raise HTTPException(status_code=404, detail="Deck not found")
    return {"detail": "Deck deleted"}

async def _student_card_access_error(
    db: AsyncSession,
    current_user: models.User,
    card_pk: int,
    card: models.Card,
) -> int | None:
    """Retourne 404 si aucun deck publié ne contient la carte, 402 si aucun pass."""
    published_decks_result = await db.execute(
        select(models.Deck.deck_pk)
        .join(models.deck_cards, models.deck_cards.c.deck_pk == models.Deck.deck_pk)
        .where(
            models.deck_cards.c.card_pk == card_pk,
            models.Deck.visibility == "global",
            models.Deck.published_at.is_not(None),
        )
    )
    deck_ids = set(published_decks_result.scalars().all())

    # Compatibilité avec les cartes historiques dont le lien principal est porté
    # par cards.deck_pk même si l'association deck_cards est absente.
    legacy_deck_pk = getattr(card, "deck_pk", None)
    if legacy_deck_pk is not None and legacy_deck_pk not in deck_ids:
        legacy_deck = await db.get(models.Deck, legacy_deck_pk)
        if (
            legacy_deck is not None
            and legacy_deck.visibility == "global"
            and legacy_deck.published_at is not None
        ):
            deck_ids.add(legacy_deck_pk)

    if not deck_ids:
        return 404

    for deck_id in deck_ids:
        access = await crud_access.access_response(db, current_user, "deck", deck_id)
        if access.allowed:
            return None
    return 402


# === CARTES – IMPORTANT : on expose maintenant les champs Anki ===
@router.post("/cards/batch_import")
async def batch_import_cards(
    cards: List[schemas.CardCreate],
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    """
    Importe une liste de cartes en mode Upsert (Mise à jour ou Création).
    - Met à jour les cartes existantes (basé sur le mot italien 'back').
    - Crée les nouvelles cartes.
    - Gère les liens Many-to-Many avec les decks.
    """
    return await crud_cards.batch_upsert_cards(db, cards)

@router.post("/cards/", response_model=schemas.Card)
async def create_card(
    card: schemas.CardCreate,
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    return await crud_cards.create_card(db, card)

@router.get("/cards/", response_model=List[schemas.Card])
async def read_cards(
    skip: int = 0,
    limit: int = 10,
    deck_pk: int = Query(None),
    search: str = Query(None),
    min_box: int = Query(None),
    due_only: bool = Query(False, description="Seulement les cartes à réviser aujourd'hui"),
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_studio_user),
):
    if current_user.role == "etudiant":
        if deck_pk is None:
            raise HTTPException(status_code=400, detail="Un deck est requis pour consulter les cartes")
        deck = await db.get(models.Deck, deck_pk)
        if deck is None or deck.visibility != "global" or deck.published_at is None:
            raise HTTPException(status_code=404, detail="Deck not found")
        access = await crud_access.access_response(db, current_user, "deck", deck_pk)
        if not access.allowed:
            raise HTTPException(status_code=402, detail="Un pass actif est requis pour accéder aux cartes")
    return await crud_cards.get_cards(
        db, skip=skip, limit=limit, deck_pk=deck_pk, search=search, 
        min_box=min_box,
        due_only=due_only,
        user_pk=current_user.user_pk if current_user.role == "etudiant" else None,
    )

@router.post("/cards/{card_pk}/audio", response_model=schemas.CardAudioPublic)
async def upload_card_audio(
    card_pk: int,
    audio_file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    try:
        audio = await crud_card_audio.upsert_card_audio(db, card_pk, audio_file)
    except crud_card_audio.CardAudioValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if audio is None:
        raise HTTPException(status_code=404, detail="Card not found")
    return audio


@router.get("/cards/{card_pk}/audio")
async def read_card_audio(
    card_pk: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_active_user),
):
    if current_user.role == "etudiant":
        card = await crud_cards.get_card(db, card_pk)
        if card is None:
            raise HTTPException(status_code=404, detail="Card not found")
        access_error = await _student_card_access_error(db, current_user, card_pk, card)
        if access_error == 404:
            raise HTTPException(status_code=404, detail="Card not found")
        if access_error == 402:
            raise HTTPException(status_code=402, detail="Un pass actif est requis pour écouter cette carte")
    audio_result = await crud_card_audio.get_card_audio_bytes(db, card_pk)
    if audio_result is None:
        raise HTTPException(status_code=404, detail="Audio pronunciation not found")
    payload, content_type = audio_result
    return Response(
        content=payload,
        media_type=content_type,
        headers={
            "Content-Disposition": 'inline; filename="pronunciation.mp3"',
            "Cache-Control": "no-store",
        },
    )


@router.delete("/cards/{card_pk}/audio")
async def remove_card_audio(
    card_pk: int,
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    deleted = await crud_card_audio.delete_card_audio(db, card_pk)
    if not deleted:
        raise HTTPException(status_code=404, detail="Audio pronunciation not found")
    return {"detail": "Card audio deleted"}


@router.post("/cards/public-qr-links", response_model=List[schemas.CardPublicQRLink])
async def create_public_qr_links(
    payload: schemas.CardPublicQRLinkRequest,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_teacher_or_admin),
):
    """Crée des capacités URL opaques et signées pour l'impression de QR codes."""
    try:
        return await crud_public_card_qr.create_public_qr_links(db, payload.card_pks, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/cards/public-qr-links/{qr_link_pk}/revoke")
async def revoke_public_qr_link(
    qr_link_pk: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_permission("content:publish")),
):
    """Révoque un QR. Les anciens liens sans créateur sont réservés à l'admin."""
    try:
        revoked = await crud_public_card_qr.revoke_public_qr_link(db, qr_link_pk, current_user)
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not revoked:
        raise HTTPException(status_code=404, detail="Lien QR introuvable")
    return {"detail": "Lien QR révoqué"}


@router.get("/public/cards/qr/{token}/{signature}", response_model=schemas.CardPublicQRView)
async def read_public_qr_card(
    token: str,
    signature: str,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    response.headers["Cache-Control"] = "no-store"
    card = await crud_public_card_qr.get_public_card_from_qr(db, token, signature)
    if not card:
        raise HTTPException(status_code=404, detail="Lien QR invalide ou révoqué", headers={"Cache-Control": "no-store"})
    return crud_public_card_qr.public_card_payload(card, token, signature)


@router.get("/public/cards/qr/{token}/{signature}/audio")
async def read_public_qr_card_audio(
    token: str,
    signature: str,
    db: AsyncSession = Depends(get_db),
):
    card = await crud_public_card_qr.get_public_card_from_qr(db, token, signature)
    if not card or not card.audio:
        raise HTTPException(
            status_code=404,
            detail="Prononciation introuvable",
            headers={"Cache-Control": "no-store"},
        )
    try:
        payload, content_type = crud_card_audio._decode_audio_data_uri(card.audio.audio_data), card.audio.content_type
    except crud_card_audio.CardAudioValidationError as exc:
        raise HTTPException(
            status_code=500,
            detail="Prononciation invalide",
            headers={"Cache-Control": "no-store"},
        ) from exc
    return Response(
        content=payload,
        media_type=content_type,
        headers={"Cache-Control": "no-store"},
    )


@router.get("/cards/{card_pk}", response_model=schemas.Card)
async def read_card(
    card_pk: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(get_current_studio_user),
):
    card = await crud_cards.get_card(db, card_pk)
    if not card:
        raise HTTPException(status_code=404, detail="Card not found")
    if current_user.role == "etudiant":
        access_error = await _student_card_access_error(db, current_user, card_pk, card)
        if access_error == 404:
            raise HTTPException(status_code=404, detail="Card not found")
        if access_error == 402:
            raise HTTPException(status_code=402, detail="Un pass actif est requis pour accéder à cette carte")
    return card

@router.put("/cards/{card_pk}", response_model=schemas.Card)
async def update_card(
    card_pk: int,
    card: schemas.CardBase,
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    updated_card = await crud_cards.update_card(db, card_pk, card)
    if not updated_card:
        raise HTTPException(status_code=404, detail="Card not found")
    return updated_card

@router.delete("/cards/{card_pk}")
async def delete_card(
    card_pk: int,
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    deleted = await crud_cards.delete_card(db, card_pk)
    if not deleted:
        raise HTTPException(status_code=404, detail="Card not found")
    return {"detail": "Card deleted"}
