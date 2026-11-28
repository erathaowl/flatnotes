"""SQLite-backed publication settings for selectively shared notes."""

import hashlib
import re
import secrets
import sqlite3
import unicodedata
from contextlib import contextmanager
from pathlib import Path
from urllib.parse import unquote

from flatnotes.helpers import is_valid_filename
from flatnotes.expiration import configure, ensure_columns, is_expired, public_info

SLUG_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,78}[a-z0-9])?$")
ATTACHMENT_PATTERN = re.compile(
    r"(?<![\w/])/?attachments/([^\s<>\)\]\[\"'?#]+)"
)


class SlugConflictError(ValueError):
    pass


def content_revision(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def note_slug(title: str) -> str:
    normalized = unicodedata.normalize("NFKD", title)
    ascii_title = normalized.encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", ascii_title.lower()).strip("-")[:80]
    return slug.rstrip("-")


def referenced_attachments(content: str) -> set[str]:
    names = set()
    for match in ATTACHMENT_PATTERN.finditer(content):
        filename = unquote(match.group(1))
        try:
            is_valid_filename(filename)
        except ValueError:
            continue
        if filename not in (".", ".."):
            names.add(filename)
    return names


class PublicationStore:
    def __init__(self, data_path: str, owner_id: str = ""):
        self.path = Path(data_path) / ".flatnotes-publications.db"
        self.owner_id = owner_id
        with self.connection() as db:
            db.execute("PRAGMA journal_mode=WAL")
            db.executescript(
                """
                CREATE TABLE IF NOT EXISTS publications (
                    id INTEGER PRIMARY KEY,
                    note_title TEXT NOT NULL UNIQUE,
                    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    slug_mode TEXT NOT NULL CHECK(slug_mode IN ('random','title','custom')),
                    permission TEXT NOT NULL CHECK(permission IN ('read','edit')),
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                    updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                );
                CREATE TABLE IF NOT EXISTS public_attachments (
                    publication_id INTEGER NOT NULL
                        REFERENCES publications(id) ON DELETE CASCADE,
                    filename TEXT NOT NULL,
                    PRIMARY KEY (publication_id, filename)
                );
                CREATE TABLE IF NOT EXISTS encrypted_publications (
                    note_id TEXT PRIMARY KEY,
                    slug TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    slug_mode TEXT NOT NULL CHECK(slug_mode IN ('random','title','custom')),
                    permission TEXT NOT NULL CHECK(permission IN ('read','edit'))
                );
                PRAGMA user_version=1;
                """
            )
        with self.connection(write=True) as db:
            ensure_columns(db)
        self._upgrade_ownership()

    def _upgrade_ownership(self):
        """Preserve legacy rows while allowing equal titles in different workspaces."""
        with self.connection() as db:
            db.execute("PRAGMA foreign_keys=OFF")
            db.execute("BEGIN IMMEDIATE")
            try:
                for table, key in (("publications", "note_title"), ("encrypted_publications", "note_id")):
                    columns = [row["name"] for row in db.execute(f"PRAGMA table_info({table})")]
                    if "owner_id" in columns:
                        continue
                    definitions = []
                    for row in db.execute(f"PRAGMA table_info({table})"):
                        name = row["name"]
                        definition = f'"{name}" {row["type"]}'
                        if name == "id":
                            definition += " PRIMARY KEY"
                        if row["notnull"] or name == key:
                            definition += " NOT NULL"
                        if row["dflt_value"] is not None:
                            definition += " DEFAULT " + str(row["dflt_value"])
                        if name == "slug":
                            definition += " UNIQUE COLLATE NOCASE"
                        if name == "permission":
                            definition += " CHECK(permission IN ('read','edit'))"
                        if name == "slug_mode":
                            definition += " CHECK(slug_mode IN ('random','title','custom'))"
                        definitions.append(definition)
                    definitions.extend(["owner_id TEXT NOT NULL DEFAULT ''", f"UNIQUE(owner_id, {key})"])
                    db.execute(f"CREATE TABLE {table}_owned ({', '.join(definitions)})")
                    names = ", ".join(columns)
                    db.execute(f"INSERT INTO {table}_owned ({names}) SELECT {names} FROM {table}")
                    db.execute(f"DROP TABLE {table}")
                    db.execute(f"ALTER TABLE {table}_owned RENAME TO {table}")
                for table in ("publications", "encrypted_publications"):
                    columns = {row["name"] for row in db.execute(f"PRAGMA table_info({table})")}
                    if "catalog_id" not in columns:
                        db.execute(f"ALTER TABLE {table} ADD COLUMN catalog_id TEXT")
                db.execute("CREATE TABLE IF NOT EXISTS reserved_slugs (slug TEXT PRIMARY KEY COLLATE NOCASE)")
                db.execute("UPDATE encrypted_publications SET permission='read' WHERE permission='edit'")
                for table in ("publications", "encrypted_publications"):
                    db.execute(f"INSERT OR IGNORE INTO reserved_slugs SELECT slug FROM {table}")
                db.execute("PRAGMA user_version=2")
                db.commit()
            except Exception:
                db.rollback()
                raise

    def for_owner(self, owner_id):
        scoped = object.__new__(PublicationStore)
        scoped.path = self.path
        scoped.owner_id = owner_id
        return scoped

    @staticmethod
    def reserve_slug(db, slug, current):
        if current and current["slug"] == slug:
            return
        try:
            db.execute("INSERT INTO reserved_slugs (slug) VALUES (?)", (slug,))
        except sqlite3.IntegrityError as error:
            raise SlugConflictError("Public URL is already used or retired.") from error

    @contextmanager
    def connection(self, write=False):
        db = sqlite3.connect(self.path, timeout=10)
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            yield db
            if write:
                db.commit()
        except Exception:
            if write:
                db.rollback()
            raise
        finally:
            db.close()

    def get_by_title(self, title, db=None):
        if db is None:
            with self.connection() as connection:
                return self.get_by_title(title, connection)
        row = db.execute(
            "SELECT * FROM publications WHERE note_title = ? AND owner_id=?", (title, self.owner_id)
        ).fetchone()
        return public_info(row) if row else None

    def get_by_slug(self, slug, db=None):
        if db is None:
            with self.connection() as connection:
                return self.get_by_slug(slug, connection)
        row = db.execute(
            "SELECT * FROM publications WHERE slug = ?", (slug,)
        ).fetchone()
        return public_info(row) if row else None

    def set(self, title, slug_mode, permission, requested_slug, content,
            expiration="none", auto_delete_note=False, view_verifier=None, catalog_id=None):
        with self.connection(write=True) as db:
            current = self.get_by_title(title, db)
            if current and catalog_id and current["catalog_id"] != catalog_id:
                self.remove(title, db)
                current = None
            expired = is_expired(current)
            if slug_mode == "random":
                slug = (
                    current["slug"]
                    if current and current["slug_mode"] == slug_mode and not expired
                    else secrets.token_hex(16)
                )
            elif slug_mode == "title":
                slug = (
                    current["slug"]
                    if current and current["slug_mode"] == slug_mode
                    else note_slug(title)
                )
            else:
                slug = (requested_slug or "").strip().lower()

            if expired and slug == current["slug"]:
                raise ValueError("Expired links require a new URL; choose a different suffix")
            if not SLUG_PATTERN.fullmatch(slug):
                raise ValueError(
                    "Invalid slug. Use 1-80 lowercase letters, digits or hyphens."
                )

            self.reserve_slug(db, slug, current)

            if db.execute(
                "SELECT 1 FROM encrypted_publications WHERE slug = ? COLLATE NOCASE",
                (slug,),
            ).fetchone():
                raise SlugConflictError("Public URL is already in use.")
            try:
                if current:
                    db.execute(
                        """UPDATE publications
                           SET slug=?, slug_mode=?, permission=?,
                               updated_at=CURRENT_TIMESTAMP WHERE id=?""",
                        (slug, slug_mode, permission, current["id"]),
                    )
                    publication_id = current["id"]
                else:
                    publication_id = db.execute(
                        """INSERT INTO publications
                           (note_title, slug, slug_mode, permission, owner_id, catalog_id)
                           VALUES (?, ?, ?, ?, ?, ?)""",
                        (title, slug, slug_mode, permission, self.owner_id, catalog_id),
                    ).lastrowid
            except sqlite3.IntegrityError as error:
                raise SlugConflictError("Public URL is already in use.") from error

            configure(
                db, "plain", title, expiration, auto_delete_note,
                view_verifier, current if current and slug == current["slug"] else None,
                owner_id=self.owner_id,
            )
            # Only owner-controlled operations may expand the attachment allowlist.
            if not current:
                self.sync_attachments(publication_id, content, db)
            return self.get_by_title(title, db)

    def sync_attachments(self, publication_id, content, db):
        db.execute(
            "DELETE FROM public_attachments WHERE publication_id = ?",
            (publication_id,),
        )
        for filename in referenced_attachments(content):
            db.execute(
                """INSERT INTO public_attachments
                   (publication_id, filename) VALUES (?, ?)""",
                (publication_id, filename),
            )

    def has_attachment(self, publication_id, filename):
        with self.connection() as db:
            return db.execute(
                """SELECT 1 FROM public_attachments
                   WHERE publication_id=? AND filename=?""",
                (publication_id, filename),
            ).fetchone() is not None

    def rename(self, old_title, new_title, db):
        db.execute(
            """UPDATE publications
               SET note_title=?, updated_at=CURRENT_TIMESTAMP
               WHERE note_title=? AND owner_id=?""",
            (new_title, old_title, self.owner_id),
        )

    def remove(self, title, db):
        db.execute("DELETE FROM publications WHERE note_title=? AND owner_id=?", (title, self.owner_id))
