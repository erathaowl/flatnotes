"""Application services and request-scoped account/workspace dependencies."""

from pathlib import Path

from fastapi import Depends, HTTPException, Request

from flatnotes.auth.local.local import oauth2_scheme
from flatnotes.global_config import GlobalConfig
from flatnotes.helpers import get_env
from flatnotes.publications import PublicationStore
from flatnotes.encrypted_storage import EncryptedNoteStore, EncryptedPublicationStore
from flatnotes.expiration import ExpirationStore
from flatnotes.workspaces import Workspace, WorkspaceManager


global_config = GlobalConfig()
data_path = Path(get_env("FLATNOTES_PATH", mandatory=True)).resolve()
if not data_path.is_dir():
    raise NotADirectoryError("FLATNOTES_PATH must point to an existing directory")
auth = global_config.load_auth()
workspaces = None
if auth:
    from flatnotes.migration import migrate_workspace

    migrate_workspace(data_path, auth.bootstrap_user_id)
    workspaces = WorkspaceManager(data_path, auth.users)
    workspaces.reconcile(auth.bootstrap_user_id)
    default_workspace = workspaces.get(auth.bootstrap_user_id)
else:
    if (data_path / ".flatnotes-users.db").exists():
        raise ValueError("A multiuser data directory requires password or totp authentication")
    default_workspace = Workspace(
        "", global_config.load_note_storage(), global_config.load_attachment_storage(),
        EncryptedNoteStore(data_path),
    )

# These aliases support anonymous mode and existing operational integrations.
note_storage = default_workspace.notes
attachment_storage = default_workspace.attachments
encrypted_store = default_workspace.encrypted
publication_store = PublicationStore(data_path, default_workspace.owner_id)
encrypted_publications = EncryptedPublicationStore(publication_store)
expiration_store = ExpirationStore(publication_store)
if workspaces:
    # Bind legacy publications once; later filename reuse cannot inherit a public URL.
    with publication_store.connection(write=True) as db:
        for table, kind, key in (("publications", "plain", "note_title"),
                                 ("encrypted_publications", "encrypted", "note_id")):
            for row in db.execute(f"SELECT * FROM {table} WHERE catalog_id IS NULL").fetchall():
                workspaces.reconcile(row["owner_id"])
                note = workspaces.by_key(row["owner_id"], kind, row[key])
                if note:
                    db.execute(f"UPDATE {table} SET catalog_id=? WHERE owner_id=? AND {key}=?",
                               (note["id"], row["owner_id"], row[key]))
                else:
                    db.execute(f"DELETE FROM {table} WHERE owner_id=? AND {key}=?", (row["owner_id"], row[key]))
        for row in db.execute("SELECT * FROM legacy_pending_deletions WHERE catalog_id IS NULL").fetchall():
            workspaces.reconcile(row["owner_id"])
            note = workspaces.by_key(row["owner_id"], row["note_type"], row["note_id"])
            if note:
                db.execute("UPDATE legacy_pending_deletions SET catalog_id=? WHERE owner_id=? AND note_type=? AND note_id=?",
                           (note["id"], row["owner_id"], row["note_type"], row["note_id"]))
            else:
                db.execute("DELETE FROM legacy_pending_deletions WHERE owner_id=? AND note_type=? AND note_id=?",
                           (row["owner_id"], row["note_type"], row["note_id"]))
auth_deps = [Depends(auth.authenticate)] if auth else []


def get_current_user(request: Request, token: str = Depends(oauth2_scheme)):
    return auth.authenticate(request, token) if auth else None


def get_setup_user(request: Request, token: str = Depends(oauth2_scheme)):
    return auth.authenticate_setup(request, token) if auth else None


def get_workspace(user=Depends(get_current_user)):
    return workspaces.get(user["id"]) if workspaces else default_workspace


def get_publication_store(user=Depends(get_current_user)):
    return publication_store.for_owner(user["id"]) if user else publication_store


def public_workspace(publication):
    if not workspaces:
        return default_workspace
    owner = auth.users.get(publication["owner_id"])
    if not owner or not owner["enabled"]:
        raise HTTPException(404, "Published note not found")
    note = workspaces.lookup(publication.get("catalog_id"))
    kind = "plain" if "note_title" in publication else "encrypted"
    key = publication["note_title"] if kind == "plain" else publication["note_id"]
    if not note or note["owner_id"] != owner["id"] or note["kind"] != kind or note["storage_key"] != key:
        raise HTTPException(404, "Published note not found")
    return workspaces.get(owner["id"])


def cleanup_expired():
    expiration_store.cleanup(note_storage, encrypted_store, workspaces=workspaces)


cleanup_expired()
passkey_store = None
if global_config.passkey_enabled:
    from flatnotes.auth.passkeys import PasskeyStore

    passkey_store = PasskeyStore(
        data_path, auth.username, global_config.passkey_rp_id,
        global_config.passkey_origin, global_config.site_title, users=auth.users,
    )
