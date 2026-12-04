from __future__ import annotations

import tempfile
import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import owned_asset, owned_project
from app.errors import AppError
from app.models import SourceAsset, User, utcnow
from app.schemas import AssetOut
from app.security import get_current_user
from app.services.media import MediaRejected, format_from_filename, inspect_file
from app.storage import CHUNK, SizeLimitExceeded, get_storage

router = APIRouter(tags=["assets"])
_MULTIPART_OVERHEAD = 64 * 1024


def _check_content_length(request: Request) -> None:
    limit = get_settings().max_upload_bytes
    cl = request.headers.get("content-length")
    if cl is None:
        raise AppError(411, "LENGTH_REQUIRED", "Content-Length header is required for uploads")
    if not cl.isdigit() or int(cl) > limit + _MULTIPART_OVERHEAD:
        raise AppError(413, "FILE_TOO_LARGE", f"File exceeds the {get_settings().max_upload_mb} MB limit")


@router.post(
    "/projects/{project_id}/assets",
    response_model=AssetOut,
    status_code=201,
    dependencies=[Depends(_check_content_length)],
)
def upload_asset(
    project_id: uuid.UUID,
    file: UploadFile = File(...),
    rights_attested: bool = Form(...),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SourceAsset:
    s = get_settings()
    project = owned_project(db, user, project_id)
    if not rights_attested:
        raise AppError(
            422,
            "RIGHTS_NOT_ATTESTED",
            "Please confirm you have the rights to use this file (or it is for personal practice)",
        )
    if any(j.status in ("queued", "running") for j in project.jobs):
        raise AppError(409, "JOB_ACTIVE", "A job is running for this project")
    filename = (file.filename or "upload").replace("\\", "/").rsplit("/", 1)[-1][:255]
    try:
        fmt = format_from_filename(filename)
    except MediaRejected as e:
        raise AppError(422, e.code, e.detail) from None

    # Stream to a private temp file with a hard size limit, then validate, then move into storage.
    with tempfile.TemporaryDirectory(prefix="sm-upload-") as td:
        tmp = Path(td) / f"upload.{fmt}"
        size = 0
        with tmp.open("wb") as out:
            while chunk := file.file.read(CHUNK):
                size += len(chunk)
                if size > s.max_upload_bytes:
                    raise AppError(413, "FILE_TOO_LARGE", f"File exceeds the {s.max_upload_mb} MB limit")
                out.write(chunk)
        try:
            info = inspect_file(tmp, filename, s.max_duration_s)
        except MediaRejected as e:
            status = 413 if e.code == "DURATION_TOO_LONG" else 422
            raise AppError(status, e.code, e.detail) from None
        asset_id = uuid.uuid4()
        key = f"projects/{project.id}/assets/{asset_id}/original.{fmt}"
        try:
            with tmp.open("rb") as src:
                size, digest = get_storage().save_stream(key, src, max_bytes=s.max_upload_bytes)
        except SizeLimitExceeded:  # pragma: no cover - already enforced above
            raise AppError(413, "FILE_TOO_LARGE", "File too large") from None

    asset = SourceAsset(
        id=asset_id,
        project_id=project.id,
        owner_id=user.id,
        kind=info.kind,
        format=info.format,
        original_filename=filename,
        mime_type=info.mime_type,
        size_bytes=size,
        sha256=digest,
        storage_key=key,
        status="ready",
        duration_s=info.duration_s,
        sample_rate=info.sample_rate,
        channels=info.channels,
        rights_attested=True,
    )
    db.add(asset)
    project.updated_at = utcnow()  # touch so the project sorts as recently edited
    db.commit()
    db.refresh(asset)
    return asset


@router.get("/projects/{project_id}/assets", response_model=list[AssetOut])
def list_assets(project_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return owned_project(db, user, project_id).assets


@router.get("/assets/{asset_id}", response_model=AssetOut)
def get_asset(asset_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    return owned_asset(db, user, asset_id)


@router.get("/assets/{asset_id}/download")
def download_asset(asset_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = owned_asset(db, user, asset_id)
    storage = get_storage()
    if not storage.exists(a.storage_key):
        raise AppError(404, "NOT_FOUND", "File is no longer available")
    return FileResponse(
        storage.path(a.storage_key),
        media_type=a.mime_type,
        filename=a.original_filename,
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.delete("/assets/{asset_id}", status_code=204)
def delete_asset(asset_id: uuid.UUID, user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    a = owned_asset(db, user, asset_id)
    if any(j.status in ("queued", "running") and j.asset_id == a.id for j in a.project.jobs):
        raise AppError(409, "JOB_ACTIVE", "This file is being processed")
    key = a.storage_key
    db.delete(a)
    db.commit()
    get_storage().delete(key)
    return Response(status_code=204)
