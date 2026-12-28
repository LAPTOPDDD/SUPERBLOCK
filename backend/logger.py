"""Структурированный JSONL-логгер событий для последующего анализа и оптимизации."""
from __future__ import annotations

import json
import threading
import time
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import LOGS_DIR


class EventLogger:
    def __init__(self, ring_size: int = 300) -> None:
        self._lock = threading.Lock()
        self._recent: deque[dict[str, Any]] = deque(maxlen=ring_size)
        self.counters: dict[str, int] = {
            "net_checked": 0,
            "net_blocked": 0,
            "net_gray": 0,
            "dom_checked": 0,
            "dom_blocked": 0,
            "dom_gray": 0,
            "feedback_fp": 0,
            "feedback_fn": 0,
        }

    def _today_log_file(self) -> Path:
        day = datetime.now().strftime("%Y-%m-%d")
        return LOGS_DIR / f"events_{day}.jsonl"

    def log(self, event_type: str, data: dict[str, Any]) -> None:
        rec = {
            "ts": round(time.time(), 3),
            "iso": datetime.now().isoformat(timespec="milliseconds"),
            "type": event_type,
            **data,
        }
        line = json.dumps(rec, ensure_ascii=False)
        with self._lock:
            self._recent.appendleft(rec)
            with self._today_log_file().open("a", encoding="utf-8") as f:
                f.write(line + "\n")

    def inc(self, key: str, delta: int = 1) -> None:
        with self._lock:
            self.counters[key] = self.counters.get(key, 0) + delta

    def recent(self, domain: str | None = None, limit: int = 40) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._recent)
        if domain:
            items = [x for x in items if x.get("page_host") == domain or x.get("domain") == domain]
        return items[:limit]
