from __future__ import annotations

import gzip
import hashlib
import os
import re
import uuid
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

SAFE_SOURCE = re.compile(r"^[a-z0-9_-]+$")


@dataclass(frozen=True, slots=True)
class StoredArtifact:
    storage_backend: str
    storage_key: str
    content_sha256: str
    uncompressed_size: int
    compressed_size: int
    created: bool


class ArtifactIntegrityError(RuntimeError):
    pass


class LocalGzipArtifactStore:
    """Filesystem-backed object store with content-addressed, compressed objects."""

    backend_name = "local_gzip"

    def __init__(self, root: Path) -> None:
        self.root = root.expanduser().resolve()

    def store(
        self,
        *,
        source: str,
        response_url: str,
        fetched_at: datetime,
        body: bytes,
        content_type: str,
    ) -> StoredArtifact:
        if not SAFE_SOURCE.fullmatch(source):
            raise ValueError("artifact source must contain only lowercase letters, digits, _ or -")

        url_sha256 = hashlib.sha256(response_url.encode()).hexdigest()
        content_sha256 = hashlib.sha256(body).hexdigest()
        extension = "html" if "html" in content_type.casefold() else "bin"
        storage_key = (
            f"{source}/{fetched_at:%Y/%m/%d}/{url_sha256[:2]}/{url_sha256}/"
            f"{content_sha256}.{extension}.gz"
        )
        destination = self.root / storage_key
        compressed = gzip.compress(body, compresslevel=9, mtime=0)
        destination.parent.mkdir(parents=True, exist_ok=True)

        created = False
        if not destination.exists():
            temporary = destination.with_name(f".{destination.name}.{uuid.uuid4().hex}.tmp")
            try:
                with temporary.open("xb") as handle:
                    handle.write(compressed)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, destination)
                created = True
            finally:
                temporary.unlink(missing_ok=True)
        elif destination.read_bytes() != compressed:
            raise ArtifactIntegrityError(
                f"existing artifact does not match its content-addressed key: {storage_key}"
            )

        return StoredArtifact(
            storage_backend=self.backend_name,
            storage_key=storage_key,
            content_sha256=content_sha256,
            uncompressed_size=len(body),
            compressed_size=destination.stat().st_size,
            created=created,
        )
