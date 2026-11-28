import os
import shutil
import urllib.parse
from datetime import datetime
from pathlib import Path

from fastapi import UploadFile
from fastapi.responses import FileResponse

from flatnotes.helpers import get_env, is_valid_filename

from ..models import AttachmentCreateResponse


class FileSystemAttachments:
    def __init__(self, base_path=None):
        self.base_path = str(base_path or get_env("FLATNOTES_PATH", mandatory=True))
        if not os.path.exists(self.base_path):
            raise NotADirectoryError(
                f"'{self.base_path}' is not a valid directory."
            )
        self.storage_path = os.path.join(self.base_path, "attachments")
        if os.path.islink(self.storage_path):
            raise ValueError("The attachment directory cannot be a symbolic link")
        os.makedirs(self.storage_path, exist_ok=True)

    def create(self, file: UploadFile) -> AttachmentCreateResponse:
        """Create a new attachment."""
        is_valid_filename(file.filename)
        try:
            self._save_file(file)
        except FileExistsError:
            file.filename = self._datetime_suffix_filename(file.filename)
            self._save_file(file)
        return AttachmentCreateResponse(
            filename=file.filename, url=self._url_for_filename(file.filename)
        )

    def get(self, filename: str) -> FileResponse:
        """Get a specific attachment."""
        is_valid_filename(filename)
        filepath = self.path(filename)
        if not os.path.isfile(filepath):
            raise FileNotFoundError(f"'{filename}' not found.")
        extension = os.path.splitext(filename)[1].lower()
        headers = {
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "sandbox",
            "Cache-Control": "private, no-store",
        }
        if extension not in {".png", ".jpg", ".jpeg", ".gif", ".webp"}:
            headers["Content-Disposition"] = "attachment"
        return FileResponse(filepath, headers=headers)

    def _save_file(self, file: UploadFile):
        filepath = self.path(file.filename)
        with open(filepath, "xb") as f:
            shutil.copyfileobj(file.file, f)

    def path(self, filename: str) -> str:
        is_valid_filename(filename)
        if not filename or filename in (".", "..") or "\x00" in filename:
            raise ValueError("Invalid attachment filename")
        path = Path(self.storage_path) / filename
        if path.is_symlink():
            raise ValueError("Symbolic links cannot be used as attachments")
        return str(path)

    def _datetime_suffix_filename(self, filename: str) -> str:
        """Add a timestamp suffix to the filename."""
        timestamp = datetime.utcnow().strftime("%Y-%m-%dT%H-%M-%SZ")
        name, ext = os.path.splitext(filename)
        return f"{name}_{timestamp}{ext}"

    def _url_for_filename(self, filename: str) -> str:
        """Return the URL for the given filename."""
        return f"attachments/{urllib.parse.quote(filename)}"
