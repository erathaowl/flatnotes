"""Restartable migration from one data directory to an administrator workspace."""

import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
from contextlib import contextmanager


@contextmanager
def migration_lock(root):
    # The supported server/container runtime is POSIX. The lock is released on crash.
    import fcntl

    with (root / ".flatnotes-migration.lock").open("a") as handle:
        fcntl.flock(handle, fcntl.LOCK_EX)
        yield


def checksum(path):
    if path.is_symlink():
        raise ValueError("Migration does not follow symbolic links")
    if path.is_file():
        with path.open("rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest()
    result = {}
    for item in sorted(path.rglob("*")):
        if item.is_symlink():
            raise ValueError("Migration does not follow symbolic links")
        if item.is_file():
            result[item.relative_to(path).as_posix()] = checksum(item)
    return result


def write_journal(path, state):
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8") as output:
        json.dump(state, output, indent=2)
        output.flush()
        os.fsync(output.fileno())
    os.replace(temporary, path)


def migrate_workspace(data_path, owner_id):
    """Back up legacy data before moving anything; safely resume after a restart."""
    root = Path(data_path).resolve()
    if (root / "users").is_symlink() or (root / ".flatnotes-backups").is_symlink():
        raise ValueError("Migration directories cannot be symbolic links")
    journal = root / ".flatnotes-migration.json"
    with migration_lock(root):
        if journal.exists():
            state = json.loads(journal.read_text(encoding="utf-8"))
            if state.get("owner_id") != owner_id:
                raise ValueError("Migration owner does not match the bootstrap administrator")
            if state.get("complete"):
                return state
        else:
            sources = sorted(root.glob("*.md")) + sorted(root.glob("*.md.enc"))
            if (root / "attachments").exists():
                sources.append(root / "attachments")
            backup = root / ".flatnotes-backups" / "before-multiuser"
            backup.mkdir(parents=True, exist_ok=True)
            entries = []
            for source in sources:
                digest = checksum(source)
                target = root / "users" / owner_id / source.name
                if target.exists():
                    raise FileExistsError(f"Migration destination exists: {target.name}")
                saved = backup / source.name
                if saved.exists():
                    if checksum(saved) != digest:
                        raise ValueError("Existing migration backup does not match the source")
                else:
                    pending = saved.with_name(saved.name + ".pending")
                    if pending.is_dir():
                        shutil.rmtree(pending)
                    elif pending.exists():
                        pending.unlink()
                    if source.is_dir():
                        shutil.copytree(source, pending)
                    else:
                        shutil.copy2(source, pending)
                    if checksum(pending) != digest:
                        raise ValueError("Migration backup failed verification")
                    os.replace(pending, saved)
                entries.append({"name": source.name, "checksum": digest})
            for name in (".flatnotes-publications.db", ".flatnotes-passkeys.db"):
                source = root / name
                destination = backup / name
                if source.exists() and not destination.exists():
                    pending = destination.with_name(destination.name + ".pending")
                    pending.unlink(missing_ok=True)
                    original, saved = sqlite3.connect(source), sqlite3.connect(pending)
                    try:
                        original.backup(saved)
                    finally:
                        saved.close()
                        original.close()
                    os.replace(pending, destination)
            state = {"version": 1, "owner_id": owner_id, "entries": entries, "complete": False}
            write_journal(journal, state)

        workspace = root / "users" / owner_id
        workspace.mkdir(parents=True, exist_ok=True)
        if workspace.is_symlink() or workspace.resolve().parent != (root / "users").resolve():
            raise ValueError("Invalid migration workspace")
        for entry in state["entries"]:
            source, target = root / entry["name"], workspace / entry["name"]
            if source.exists():
                if target.exists():
                    raise FileExistsError(f"Migration destination exists: {target.name}")
                if checksum(source) != entry["checksum"]:
                    raise ValueError("Source changed during migration; restore or inspect the backup")
                os.replace(source, target)
            if not target.exists() or checksum(target) != entry["checksum"]:
                raise ValueError("Migrated data failed verification")

        # Upgrade and assign ownership before any startup cleanup can run.
        from flatnotes.publications import PublicationStore
        from flatnotes.expiration import ExpirationStore

        publications = PublicationStore(root)
        ExpirationStore(publications)
        with publications.connection(write=True) as db:
            for table in ("publications", "encrypted_publications", "legacy_pending_deletions"):
                db.execute(f"UPDATE {table} SET owner_id=? WHERE owner_id=''", (owner_id,))
        state["complete"] = True
        write_journal(journal, state)
        return state
