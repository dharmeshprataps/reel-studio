"""Content-checked, independent artifact caching for local pipeline stages."""
from __future__ import annotations

import hashlib
import json
import time
import uuid
from pathlib import Path

from .pipeline import sha256_file


def cache_key(value):
    encoded = json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + f".{uuid.uuid4().hex}.tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False) + "\n", encoding="utf-8")
    temporary.replace(path)


class ArtifactCache:
    def __init__(self, root, enabled=True):
        self.root = Path(root).expanduser().resolve()
        self.enabled = enabled
        self.hits = 0
        self.misses = 0
        self.invalid = 0

    def get(self, stage, key):
        if not self.enabled:
            self.misses += 1
            return None
        path = self.root / "entries" / stage / f"{key}.json"
        if not path.exists():
            self.misses += 1
            return None
        try:
            item = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(item, dict) or item.get("schema_version") != 1 or item.get("key") != key:
                raise ValueError("Invalid cache entry")
            value = item["value"]
            if not isinstance(item.get("files"), list):
                raise ValueError("Invalid cached artifact list")
            for artifact in item["files"]:
                candidate = Path(artifact["path"])
                if not candidate.is_file() or sha256_file(candidate) != artifact["sha256"]:
                    raise ValueError("Cached artifact changed")
        except (OSError, ValueError, KeyError, TypeError):
            self.invalid += 1
            self.misses += 1
            return None
        self.hits += 1
        return value

    def put(self, stage, key, value, files):
        if not self.enabled:
            return
        artifacts = [{"path": str(Path(path).resolve()), "sha256": sha256_file(path)} for path in files]
        atomic_json(self.root / "entries" / stage / f"{key}.json", {
            "schema_version": 1, "key": key, "created_at_unix": time.time(), "value": value, "files": artifacts,
        })

    def allocate(self, stage, key):
        # Unique directories retain interrupted output and allow concurrent callers
        # to finish independently without replacing each other's media.
        path = self.root / "artifacts" / stage / f"{key[:20]}-{uuid.uuid4().hex[:8]}"
        path.parent.mkdir(parents=True, exist_ok=True)
        return path
