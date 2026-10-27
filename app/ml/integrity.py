"""SHA-256 manifest for model artifacts and data tables.

``model.pkl`` is a joblib/pickle file: loading it runs arbitrary code, so a
tampered file is remote code execution. Every artifact is therefore checked
against ``manifest.json`` *before* it is opened::

    {"algorithm": "sha256",
     "files": {"dismissal_prob/2026-08-30.681ada0/model.pkl": "<hex>", ...}}

Paths are POSIX and relative to the directory that holds the manifest.

The manifest sits next to the files it describes, so on its own it only
catches corruption and partial tampering. For the strong guarantee, pin the
manifest itself: set ``CRICXAI_MANIFEST_SHA256`` to the manifest's digest
(CI prints it; the deploy sets it), and an attacker would have to change the
deployment config too.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
from pathlib import Path

MANIFEST_NAME = "manifest.json"
ALGORITHM = "sha256"
# Files covered when building a model-dir manifest.
MODEL_PATTERNS = ("*/*/model.pkl", "*/*/meta.json", "*/*/shap_background.parquet")
DATA_PATTERNS = ("*.parquet",)


class IntegrityError(RuntimeError):
    """An artifact is missing from the manifest or its digest does not match."""


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with Path(path).open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_manifest(root: Path, patterns: tuple[str, ...]) -> dict:
    root = Path(root)
    files = {}
    for pattern in patterns:
        for p in sorted(root.glob(pattern)):
            if p.is_file() and p.name != MANIFEST_NAME:
                files[p.relative_to(root).as_posix()] = sha256_file(p)
    return {"algorithm": ALGORITHM, "files": dict(sorted(files.items()))}


def write_manifest(root: Path, patterns: tuple[str, ...] = MODEL_PATTERNS) -> Path:
    manifest = build_manifest(root, patterns)
    out = Path(root) / MANIFEST_NAME
    tmp = out.with_suffix(".json.tmp")
    # newline="\n": byte-identical manifest (and digest) on Windows and Linux.
    tmp.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
    os.replace(tmp, out)
    return out


def load_manifest(root: Path, pinned_sha256: str | None = None) -> dict:
    """Read ``<root>/manifest.json``; if ``pinned_sha256`` is set, the manifest must match it."""
    path = Path(root) / MANIFEST_NAME
    if not path.exists():
        raise IntegrityError(f"No {MANIFEST_NAME} in {root}")
    if pinned_sha256:
        actual = sha256_file(path)
        if not hmac.compare_digest(actual, pinned_sha256.strip().lower()):
            raise IntegrityError(f"{path} does not match the pinned manifest digest")
    data = json.loads(path.read_text(encoding="utf-8"))
    if data.get("algorithm") != ALGORITHM or not isinstance(data.get("files"), dict):
        raise IntegrityError(f"{path} is not a {ALGORITHM} manifest")
    return data


def verify_file(root: Path, path: Path, manifest: dict) -> None:
    """Raise :class:`IntegrityError` unless ``path`` is listed and its digest matches."""
    rel = Path(path).resolve().relative_to(Path(root).resolve()).as_posix()
    expected = manifest["files"].get(rel)
    if expected is None:
        raise IntegrityError(f"{rel} is not listed in the manifest")
    actual = sha256_file(path)
    if not hmac.compare_digest(actual, expected):
        raise IntegrityError(f"SHA-256 mismatch for {rel}")


def verification_required() -> bool:
    """Verification is on unless explicitly disabled for local experiments."""
    return os.environ.get("CRICXAI_ALLOW_UNVERIFIED_MODELS", "").lower() not in ("1", "true")


def main(argv: list[str] | None = None) -> int:
    """``python -m app.ml.integrity models|data <dir>`` - (re)write a manifest, print its digest."""
    import argparse

    p = argparse.ArgumentParser(description="Write a SHA-256 manifest.")
    p.add_argument("kind", choices=["models", "data"])
    p.add_argument("root", type=Path)
    a = p.parse_args(argv)
    out = write_manifest(a.root, MODEL_PATTERNS if a.kind == "models" else DATA_PATTERNS)
    print(f"{out}  sha256={sha256_file(out)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
