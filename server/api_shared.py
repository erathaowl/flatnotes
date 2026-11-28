"""Authenticated sharing between existing accounts."""

import hashlib
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Response, UploadFile
from pydantic import Field

from flatnotes import context
from flatnotes.helpers import CustomBaseModel
from flatnotes.workspaces import RevisionConflict


router = APIRouter()


class Recipient(CustomBaseModel):
    user_id: str
    permission: Literal["read", "edit"] = "read"


class SharingSettings(CustomBaseModel):
    recipients: list[Recipient] = Field(default_factory=list, max_length=1000)


class SharedUpdate(CustomBaseModel):
    new_content: str
    revision: str


def manager():
    if context.workspaces is None:
        raise HTTPException(404, "Internal sharing requires authenticated accounts")
    return context.workspaces


def failure(error):
    if isinstance(error, RevisionConflict):
        raise HTTPException(409, str(error)) from error
    if isinstance(error, PermissionError):
        raise HTTPException(403, str(error)) from error
    if isinstance(error, FileNotFoundError):
        raise HTTPException(404, "Note or attachment not found") from error
    if isinstance(error, FileExistsError):
        raise HTTPException(409, str(error)) from error
    raise HTTPException(400, str(error)) from error


@router.get("/api/note-shares/{note_id}")
def get_shares(note_id: str, response: Response, user=Depends(context.get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return manager().list_shares(user, note_id)
    except (ValueError, PermissionError, FileNotFoundError) as error:
        failure(error)


@router.put("/api/note-shares/{note_id}")
def set_shares(note_id: str, data: SharingSettings, response: Response, user=Depends(context.get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return manager().set_shares(
            user, note_id, [item.model_dump(by_alias=True) for item in data.recipients],
        )
    except (ValueError, PermissionError, FileNotFoundError) as error:
        failure(error)


@router.get("/api/shared-notes")
def shared_notes(response: Response, user=Depends(context.get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    return manager().shared_with(user)


@router.get("/api/shared-notes/{note_id}")
def read_shared_note(note_id: str, response: Response, user=Depends(context.get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return manager().describe(note_id, user)
    except (ValueError, PermissionError, FileNotFoundError) as error:
        failure(error)


@router.patch("/api/shared-notes/{note_id}")
def edit_shared_note(note_id: str, data: SharedUpdate, response: Response, user=Depends(context.get_current_user)):
    response.headers["Cache-Control"] = "private, no-store"
    try:
        return manager().update_note(note_id, data.new_content, data.revision, actor=user)
    except (ValueError, PermissionError, FileNotFoundError, FileExistsError) as error:
        failure(error)


@router.get("/api/shared-notes/{note_id}/encrypted")
def read_shared_encrypted(note_id: str, user=Depends(context.get_current_user)):
    try:
        store = manager()
        note = store.access(user, note_id)
        if note["kind"] != "encrypted":
            raise FileNotFoundError("Encrypted note not found")
        encrypted = store.get(note["owner_id"]).encrypted
        data = encrypted.read(note["storage_key"])
        return Response(data, media_type="application/octet-stream", headers={
            "Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff",
            "X-Note-Id": note["storage_key"], "X-Catalog-Id": note["id"],
            "X-Revision": hashlib.sha256(data).hexdigest(),
        })
    except (ValueError, PermissionError, FileNotFoundError) as error:
        failure(error)


@router.get("/api/note-files/{note_id}/{filename}")
def note_attachment(note_id: str, filename: str, viewer: str, user=Depends(context.get_current_user)):
    try:
        return manager().attachment(user, note_id, filename, viewer)
    except (ValueError, PermissionError, FileNotFoundError) as error:
        failure(error)


@router.post("/api/shared-notes/{note_id}/attachments")
def upload_shared_attachment(note_id: str, file: UploadFile, user=Depends(context.get_current_user)):
    try:
        return manager().upload_attachment(user, note_id, file)
    except (ValueError, PermissionError, FileNotFoundError, FileExistsError) as error:
        failure(error)
