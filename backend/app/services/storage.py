"""Local file storage for uploaded originals.

Files are stored under ``UPLOAD_DIR/<owner_id>/<document_id>.<ext>``. The original
filename is never used as a path component, which rules out path traversal.
"""

from __future__ import annotations

import contextlib
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from app.core.errors import BadRequestError, PayloadTooLargeError
from app.rag.parsing import SUPPORTED_TYPES, detect_file_type

_CHUNK = 1024 * 1024


@dataclass(frozen=True)
class StoredFile:
    path: Path
    size_bytes: int
    sha256: str
    file_type: str
    content_type: str


def sanitize_filename(filename: str) -> str:
    name = unicodedata.normalize("NFKC", Path(filename or "").name)
    name = re.sub(r"[\x00-\x1f\x7f<>:\"/\\|?*]+", "_", name).strip(" .")
    if not name:
        raise BadRequestError("A filename is required")
    stem, dot, ext = name.rpartition(".")
    if dot and len(stem) > 200:
        name = f"{stem[:200]}.{ext}"
    return name[:255]


class FileStorage:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def save_upload(self, stream: BinaryIO, *, owner_id: str, document_id: str, filename: str,
                    max_bytes: int) -> StoredFile:
        head = stream.read(4096)
        file_type = detect_file_type(filename, head)
        target_dir = self.root / owner_id
        target_dir.mkdir(parents=True, exist_ok=True)
        target = target_dir / f"{document_id}.{file_type}"
        digest = hashlib.sha256()
        size = 0
        try:
            with target.open("wb") as out:
                data = head
                while data:
                    size += len(data)
                    if size > max_bytes:
                        raise PayloadTooLargeError(f"File exceeds the {max_bytes // (1024 * 1024)} MB upload limit")
                    digest.update(data)
                    out.write(data)
                    data = stream.read(_CHUNK)
        except Exception:
            target.unlink(missing_ok=True)
            raise
        if size == 0:
            target.unlink(missing_ok=True)
            raise BadRequestError("Uploaded file is empty")
        return StoredFile(target, size, digest.hexdigest(), file_type, SUPPORTED_TYPES[file_type])

    def resolve(self, storage_path: str) -> Path:
        path = Path(storage_path).resolve()
        if self.root.resolve() not in path.parents:
            raise BadRequestError("Invalid storage path")
        return path

    def delete(self, storage_path: str) -> None:
        with contextlib.suppress(BadRequestError):
            self.resolve(storage_path).unlink(missing_ok=True)
