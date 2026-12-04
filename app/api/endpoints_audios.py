from fastapi import APIRouter, Depends, Query, HTTPException, Form
from fastapi.responses import JSONResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession
from typing import List

from .. import crud_audios, schemas
from ..database import get_db
from .. import models
from ..security import require_teacher_or_admin, get_optional_current_user
from ..permissions import require_permission
from ..audio_access import can_read_audio_item

router = APIRouter(
    prefix="/audios",
    tags=["audios"]
)

# --- Audio Endpoints ---

@router.post("/", response_model=schemas.AudioItem)
async def create_audio(
    title: str = Form(...), 
    text: str = Form(...), 
    category: str = Form(...),
    language: str = Form('it'),
    description: str | None = Form(None),
    deck_pk: int | None = Form(None),
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_teacher_or_admin),
):
    try:
        return await crud_audios.create_audio_item(
            db, title, text, category, language,
            created_by=current_user.user_pk, deck_pk=deck_pk, description=description,
        )
    except HTTPException as e:
        raise e
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Erreur interne lors de la création audio: {e}")

@router.get("/", response_model=List[schemas.AudioItem])
async def list_audios(
    db: AsyncSession = Depends(get_db),
    current_user: models.User | None = Depends(get_optional_current_user),
):
    items = await crud_audios.list_audio_item_records(db)
    visible = []
    for item in items:
        if await can_read_audio_item(db, item, current_user):
            visible.append(crud_audios._serialize_audio_item(item))
    return visible

    # return await crud_audios.list_audio_items(db, skip, limit)

@router.get("/{audio_id}/file", response_class=Response)
async def stream_audio(
    audio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User | None = Depends(get_optional_current_user),
):
    item = await crud_audios.get_audio_item_record(db, audio_id)
    if item is None or not await can_read_audio_item(db, item, current_user):
        raise HTTPException(status_code=404, detail="Fichier audio introuvable")
    audio = await crud_audios.get_audio_bytes(db, audio_id)
    if audio is None:
        raise HTTPException(status_code=404, detail="Fichier audio introuvable")
    payload, content_type = audio
    # Le statut de publication peut changer : ne pas conserver une copie audio
    # publique pendant un an après une éventuelle dépublication.
    cache_control = "no-store"
    return Response(
        content=payload,
        media_type=content_type,
        headers={"Cache-Control": cache_control},
    )

@router.get("/{audio_id}", response_model=schemas.AudioItem)
async def get_audio(
    audio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User | None = Depends(get_optional_current_user),
):
    item = await crud_audios.get_audio_item_record(db, audio_id)
    if item is None or not await can_read_audio_item(db, item, current_user):
        raise HTTPException(status_code=404, detail="Audio not found")
    return crud_audios._serialize_audio_item(item)

@router.post("/{audio_id}/publish", response_model=schemas.AudioItem)
async def publish_audio(
    audio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_permission("content:publish")),
):
    item = await crud_audios.get_audio_item_record(db, audio_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Audio not found")
    if current_user.role != "admin" and item.created_by != current_user.user_pk:
        raise HTTPException(status_code=403, detail="Vous ne pouvez publier que vos propres audios")
    updated = await crud_audios.set_audio_publication(db, item, published=True)
    return crud_audios._serialize_audio_item(updated)


@router.post("/{audio_id}/unpublish", response_model=schemas.AudioItem)
async def unpublish_audio(
    audio_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: models.User = Depends(require_permission("content:publish")),
):
    item = await crud_audios.get_audio_item_record(db, audio_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Audio not found")
    if current_user.role != "admin" and item.created_by != current_user.user_pk:
        raise HTTPException(status_code=403, detail="Vous ne pouvez dépublier que vos propres audios")
    updated = await crud_audios.set_audio_publication(db, item, published=False)
    return crud_audios._serialize_audio_item(updated)


@router.delete("/{audio_id}")
async def delete_audio(
    audio_id: int,
    db: AsyncSession = Depends(get_db),
    _current_user: models.User = Depends(require_teacher_or_admin),
):
    deleted = await crud_audios.delete_audio_item(db, audio_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Audio not found")
    return {"detail": "Audio deleted"}
