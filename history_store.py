from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

LOCK = threading.RLock()
MAX_ITEMS = 80


def history_path(base_dir: Path) -> Path:
    return base_dir / "history.json"


def load(base_dir: Path) -> list[dict]:
    path = history_path(base_dir)
    if not path.exists():
        return []
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def save(base_dir: Path, items: list[dict]) -> None:
    path = history_path(base_dir)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(items[-MAX_ITEMS:], ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


def add(base_dir: Path, result: dict) -> dict:
    if not isinstance(result, dict) or not result.get("prompt"):
        return {}

    with LOCK:
        items = load(base_dir)
        item = {
            "id": uuid.uuid4().hex[:12],
            "created_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "timestamp": time.time(),
            "task_type": str(result.get("task_type", "未分类")),
            "recommended_model": str(result.get("recommended_model", "")),
            "reason": str(result.get("reason", "")),
            "prompt": str(result.get("prompt", "")),
        }
        items.append(item)
        save(base_dir, items)
        return item


def clear(base_dir: Path) -> None:
    with LOCK:
        save(base_dir, [])


def delete(base_dir: Path, item_id: str) -> list[dict]:
    with LOCK:
        items = [item for item in load(base_dir) if item.get("id") != item_id]
        save(base_dir, items)
        return items
