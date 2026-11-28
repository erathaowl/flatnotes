"""Private and public encrypted-note endpoints."""

from pathlib import Path
import hashlib
from contextlib import nullcontext

from fastapi import APIRouter, Depends, HTTPException, Request, Response, Header

from flatnotes.global_config import AuthType
from flatnotes.helpers import is_valid_filename
from flatnotes.publications import SlugConflictError
from flatnotes.expiration import ExpirationError, ensure_active as ensure_public_active
from flatnotes.publication_models import PublicationSettings, PublicationInfo, SingleViewProof
from flatnotes.encrypted_storage import EncryptedPublicationStore
from flatnotes.context import (
    global_config, get_workspace, get_publication_store, public_workspace,
    publication_store, encrypted_publications, expiration_store, workspaces,
)

router = APIRouter()

# region Encrypted notes
def encrypted_response(note_id: str, ciphertext: bytes, permission: str = "", publication=None, catalog_id=None):
    result = Response(content=ciphertext, media_type="application/octet-stream")
    result.headers["Cache-Control"] = "no-store"
    result.headers["X-Content-Type-Options"] = "nosniff"
    result.headers["X-Revision"] = hashlib.sha256(ciphertext).hexdigest()
    result.headers["X-Note-Id"] = note_id
    if catalog_id:
        result.headers["X-Catalog-Id"] = catalog_id
    if publication:
        policy = publication["expiration"]
        result.headers["X-Expiration-Mode"] = (
            "once" if policy == "once" else "time" if policy != "none" else "none"
        )
        result.headers["X-Expiration-Policy"] = policy
        if publication["expires_at"] is not None:
            result.headers["X-Expires-At"] = str(publication["expires_at"])
    if permission:
        result.headers["X-Edit-Permission"] = permission
    return result


@router.get("/api/encrypted-notes")
def list_encrypted_notes(workspace=Depends(get_workspace)):
    notes = workspace.encrypted.list()
    if workspaces:
        workspaces.reconcile(workspace.owner_id)
        for note in notes:
            note["catalogId"] = workspaces.register(workspace.owner_id, "encrypted", note["id"])["id"]
    return notes


@router.get("/api/encrypted-notes/{note_id}")
def get_encrypted_note(note_id: str, workspace=Depends(get_workspace)):
    try:
        data = workspace.encrypted.read(note_id)
        catalog_id = workspaces.register(workspace.owner_id, "encrypted", note_id)["id"] if workspaces else None
        return encrypted_response(note_id, data, catalog_id=catalog_id)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Encrypted note not found")


@router.put("/api/encrypted-notes/{note_id}")
async def put_encrypted_note(
    note_id: str, request: Request, x_revision: str = Header(None),
    workspace=Depends(get_workspace), publications=Depends(get_publication_store),
):
    if not global_config.encryption_enabled or global_config.auth_type == AuthType.READ_ONLY:
        raise HTTPException(403, "Encrypted note writes are disabled")
    data = await request.body()
    try:
        with publications.connection(write=True):
            if workspaces and x_revision == "*":
                workspaces.reconcile(workspace.owner_id)
            revision = workspace.encrypted.save(note_id, data, x_revision)
            catalog_id = workspaces.register(workspace.owner_id, "encrypted", note_id)["id"] if workspaces else None
        return {"id": note_id, "revision": revision, "catalogId": catalog_id}
    except (FileExistsError, FileNotFoundError):
        raise HTTPException(409, "Encrypted note changed or exists")
    except ValueError as error:
        raise HTTPException(422, str(error))


@router.post("/api/encrypted-notes/protect/{title}/{note_id}")
async def protect_existing_note(
    title: str,
    note_id: str,
    request: Request,
    x_source_modified: str = Header(None),
    workspace=Depends(get_workspace), publications=Depends(get_publication_store),
):
    if not global_config.encryption_enabled or global_config.auth_type == AuthType.READ_ONLY:
        raise HTTPException(403, "Encryption is disabled")
    data = await request.body()
    try:
        is_valid_filename(title)
        with publications.connection(write=True) as db, (
            workspaces.users.connection(write=True) if workspaces else nullcontext()
        ) as catalog_db:
            # Check only the source file's existence. Do not read its content.
            original_path = Path(workspace.notes._path_from_title(title))
            if not original_path.is_file():
                raise HTTPException(404, "Note not found")
            if not x_source_modified or str(original_path.stat().st_mtime) != x_source_modified:
                raise HTTPException(409, "The source note changed before encryption")
            item = workspaces.register(workspace.owner_id, "plain", title, catalog_db) if workspaces else None
            revision = workspace.encrypted.save(note_id, data, "*")
            try:
                original_path.unlink()
            except OSError:
                workspace.encrypted.delete(note_id)
                raise
            publications.remove(title, db)
            if item:
                workspaces.replace_kind(item["id"], "encrypted", note_id, db=catalog_db)
        workspace.notes._sync_index_with_retry()
        return {"id": note_id, "revision": revision, "catalogId": item["id"] if item else None}
    except FileExistsError:
        raise HTTPException(409, "Encrypted note already exists")
    except ValueError as error:
        raise HTTPException(422, str(error))


@router.delete("/api/encrypted-notes/{note_id}", status_code=204)
def delete_encrypted_note(note_id: str, workspace=Depends(get_workspace), publications=Depends(get_publication_store)):
    if global_config.auth_type == AuthType.READ_ONLY:
        raise HTTPException(403, "Read-only mode")
    try:
        with publications.connection(write=True) as db:
            if workspaces:
                item = workspaces.register(workspace.owner_id, "encrypted", note_id)
                workspaces.remove(item["id"], delete_file=True)
            else:
                workspace.encrypted.delete(note_id)
            EncryptedPublicationStore(publications).delete(note_id, db)
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Encrypted note not found")


@router.get("/api/encrypted-notes/{note_id}/publication", response_model=PublicationInfo | None)
def get_encrypted_publication(note_id: str, workspace=Depends(get_workspace), publications=Depends(get_publication_store)):
    if not global_config.sharing_enabled:
        raise HTTPException(404, "Sharing is disabled")
    try:
        workspace.encrypted.path(note_id).stat()
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Encrypted note not found")
    publication = EncryptedPublicationStore(publications).get(note_id=note_id)
    if publication and workspaces:
        note = workspaces.register(workspace.owner_id, "encrypted", note_id)
        if publication["catalog_id"] != note["id"]:
            return None
    return publication


@router.put("/api/encrypted-notes/{note_id}/publication", response_model=PublicationInfo)
def set_encrypted_publication(note_id: str, settings: PublicationSettings, workspace=Depends(get_workspace),
                              publications=Depends(get_publication_store)):
    if not global_config.sharing_enabled or global_config.auth_type == AuthType.READ_ONLY:
        raise HTTPException(404, "Sharing is disabled")
    try:
        workspace.encrypted.path(note_id).stat()
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Encrypted note not found")
    try:
        catalog_id = workspaces.register(workspace.owner_id, "encrypted", note_id)["id"] if workspaces else None
        return EncryptedPublicationStore(publications).save(
            note_id, settings.slug_mode, settings.permission, settings.slug,
            settings.expiration, settings.auto_delete_note, settings.view_verifier,
            catalog_id=catalog_id,
        )
    except SlugConflictError as error:
        raise HTTPException(409, str(error))
    except ValueError as error:
        raise HTTPException(422, str(error))


@router.delete("/api/encrypted-notes/{note_id}/publication", status_code=204)
def delete_encrypted_publication(note_id: str, publications=Depends(get_publication_store)):
    if not global_config.sharing_enabled or global_config.auth_type == AuthType.READ_ONLY:
        raise HTTPException(404, "Sharing is disabled")
    EncryptedPublicationStore(publications).delete(note_id)


@router.get("/api/public/encrypted-notes/{slug}")
def read_public_encrypted_note(slug: str):
    if not global_config.sharing_enabled:
        raise HTTPException(404, "Sharing is disabled")
    publication = encrypted_publications.get(slug=slug)
    if not publication:
        raise HTTPException(404, "Published note not found")
    workspace = public_workspace(publication)
    try:
        try:
            ensure_public_active(publication)
        except ExpirationError:
            raise HTTPException(410, "Public link expired")
        data = workspace.encrypted.read(publication["note_id"])
        return encrypted_response(
            publication["note_id"], data, "read", publication,
        )
    except (ValueError, FileNotFoundError):
        raise HTTPException(404, "Published note not found")


# endregion



# region Public single-view claims

@router.post("/api/public/encrypted-notes/{slug}/view")
def consume_public_encrypted_view(slug: str, data: SingleViewProof):
    if not global_config.sharing_enabled:
        raise HTTPException(404, "Sharing is disabled")
    with publication_store.connection(write=True) as db:
        publication = encrypted_publications.get(slug=slug, db=db)
        if not publication:
            raise HTTPException(404, "Published note not found")
        workspace = public_workspace(publication)
        try:
            ensure_public_active(publication)
            workspace.encrypted.path(publication["note_id"]).stat()
            expiration_store.consume(publication, proof=data.proof, db=db)
        except ExpirationError:
            raise HTTPException(410, "Public link expired or viewed")
        except PermissionError:
            raise HTTPException(403, "Invalid browser unlock proof")
        except (ValueError, FileNotFoundError):
            raise HTTPException(404, "Published note not found")
    return {"consumed": True}


# endregion


