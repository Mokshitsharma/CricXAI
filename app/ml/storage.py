"""Optional S3 source for model artifacts and Parquet tables.

Default (offline) path: read ``CRICXAI_MODEL_DIR`` / ``CRICXAI_PROCESSED_DIR``
from local disk, exactly as before. If ``CRICXAI_MODELS_S3_URI`` (and/or
``CRICXAI_DATA_S3_URI``) is set, e.g. ``s3://cricxai-artifacts-prod/models/``,
the API downloads that prefix into the local directory **once at start-up**:

1. download ``manifest.json`` first; if ``CRICXAI_MANIFEST_SHA256`` (models) /
   ``CRICXAI_DATA_MANIFEST_SHA256`` (data) is set, the manifest must match it;
2. download every file the manifest lists (plus ``active.json`` for models)
   and verify each SHA-256 before it is moved into place;
3. any mismatch aborts start-up - nothing unverified is ever unpickled.

Credentials come from the standard AWS chain (ECS task role in AWS); none are
read from the repo. ``boto3`` is imported lazily, so it is only needed when
S3 is actually configured. ``python -m app.ml.storage push <dir> <s3-uri>``
uploads a local directory with its manifest.
"""

from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from app.ml.integrity import (
    MANIFEST_NAME,
    IntegrityError,
    load_manifest,
    sha256_file,
)

TIMEOUT_SECONDS = 30
MAX_ATTEMPTS = 4  # botocore "standard" retry mode: exponential backoff + jitter


def _client():
    import boto3
    from botocore.config import Config

    return boto3.client("s3", config=Config(
        connect_timeout=TIMEOUT_SECONDS, read_timeout=TIMEOUT_SECONDS,
        retries={"max_attempts": MAX_ATTEMPTS, "mode": "standard"}))


def parse_s3_uri(uri: str) -> tuple[str, str]:
    u = urlparse(uri)
    if u.scheme != "s3" or not u.netloc:
        raise ValueError(f"not an s3:// URI: {uri!r}")
    prefix = u.path.lstrip("/")
    if prefix and not prefix.endswith("/"):
        prefix += "/"
    return u.netloc, prefix


def sync_from_s3(uri: str, dest: Path, pinned_sha256: str | None = None,
                 extra_files: tuple[str, ...] = (), client=None) -> list[str]:
    """Download a manifest-described prefix into ``dest``; verify every file."""
    client = client or _client()
    bucket, prefix = parse_s3_uri(uri)
    dest = Path(dest)
    dest.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="cricxai-s3-") as tmp:
        staging = Path(tmp)
        client.download_file(bucket, prefix + MANIFEST_NAME, str(staging / MANIFEST_NAME))
        manifest = load_manifest(staging, pinned_sha256)  # raises on pin mismatch
        names = list(manifest["files"]) + list(extra_files)
        for rel in names:
            if rel.startswith("/") or ".." in Path(rel).parts:
                raise IntegrityError(f"unsafe path in manifest: {rel}")
            target = staging / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            client.download_file(bucket, prefix + rel, str(target))
            expected = manifest["files"].get(rel)
            if expected is not None and sha256_file(target) != expected:
                raise IntegrityError(f"SHA-256 mismatch for s3://{bucket}/{prefix}{rel}")
        for rel in [MANIFEST_NAME, *names]:
            out = dest / rel
            out.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging / rel, out)
    return names


def push_to_s3(src: Path, uri: str, client=None) -> list[str]:
    """Upload ``src/manifest.json`` and every file it lists (plus active.json if present)."""
    client = client or _client()
    bucket, prefix = parse_s3_uri(uri)
    src = Path(src)
    manifest = json.loads((src / MANIFEST_NAME).read_text(encoding="utf-8"))
    names = list(manifest["files"])
    if (src / "active.json").exists():
        names.append("active.json")
    for rel in names + [MANIFEST_NAME]:
        client.upload_file(str(src / rel), bucket, prefix + rel,
                           ExtraArgs={"ServerSideEncryption": "AES256"})
    return names


def sync_configured(logger) -> None:
    """Called once from the API lifespan. No-op unless an S3 URI is configured."""
    models_uri = os.environ.get("CRICXAI_MODELS_S3_URI")
    if models_uri:
        dest = Path(os.environ.get("CRICXAI_MODEL_DIR", "data/models"))
        names = sync_from_s3(models_uri, dest, os.environ.get("CRICXAI_MANIFEST_SHA256"),
                             extra_files=("active.json",))
        logger.info("Synced %d model files from %s", len(names), models_uri)
    data_uri = os.environ.get("CRICXAI_DATA_S3_URI")
    if data_uri:
        dest = Path(os.environ.get("CRICXAI_PROCESSED_DIR", "data/processed"))
        names = sync_from_s3(data_uri, dest, os.environ.get("CRICXAI_DATA_MANIFEST_SHA256"))
        logger.info("Synced %d data files from %s", len(names), data_uri)


def main(argv: list[str] | None = None) -> int:
    import argparse

    p = argparse.ArgumentParser(description="Push/pull CricXAI artifacts to/from S3.")
    p.add_argument("action", choices=["push", "pull"])
    p.add_argument("local_dir", type=Path)
    p.add_argument("s3_uri")
    p.add_argument("--extra", nargs="*", default=[])
    a = p.parse_args(argv)
    if a.action == "push":
        names = push_to_s3(a.local_dir, a.s3_uri)
    else:
        names = sync_from_s3(a.s3_uri, a.local_dir, extra_files=tuple(a.extra))
    print(f"{a.action}: {len(names)} files")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
