"""Локальный кэш скомпилированных правил (v0.2: валидация селекторов на входе)."""
from __future__ import annotations

import json
import threading
import time
from typing import Any

from .config import RULES_CACHE_PATH
from .features import generalize_ad_selector, is_safe_css_selector


class RulesStore:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._data: dict[str, dict[str, Any]] = {}
        self._load()

    def _load(self) -> None:
        if RULES_CACHE_PATH.exists():
            try:
                self._data = json.loads(RULES_CACHE_PATH.read_text(encoding="utf-8"))
            except Exception:
                self._data = {}

    def _save(self) -> None:
        RULES_CACHE_PATH.write_text(
            json.dumps(self._data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def get_domain_rules(self, domain: str) -> dict[str, Any]:
        with self._lock:
            entry = self._data.get(domain, {})
            return {
                "css_selectors": list(entry.get("css_selectors", [])),
                "whitelist_selectors": list(entry.get("whitelist_selectors", [])),
            }

    def add_css_rule(
        self,
        domain: str,
        selector: str,
        source: str,
        reason: str = "",
        allow_obfuscated: bool = False,
    ) -> bool:
        selector = generalize_ad_selector((selector or "").strip())
        if not domain or not is_safe_css_selector(selector, domain=domain, allow_obfuscated=allow_obfuscated):
            return False
        with self._lock:
            entry = self._data.setdefault(domain, {"css_selectors": [], "whitelist_selectors": [], "meta": {}})
            if selector in entry["whitelist_selectors"]:
                return False
            if selector not in entry["css_selectors"]:
                entry["css_selectors"].append(selector)
                entry.setdefault("meta", {})[selector] = {
                    "source": source,
                    "reason": reason,
                    "created_at": round(time.time(), 1),
                }
                self._save()
                return True
        return False

    def whitelist_selector(self, domain: str, selector: str) -> None:
        selector = (selector or "").strip()
        if not domain or not selector:
            return
        with self._lock:
            entry = self._data.setdefault(domain, {"css_selectors": [], "whitelist_selectors": [], "meta": {}})
            if selector in entry["css_selectors"]:
                entry["css_selectors"].remove(selector)
            if selector not in entry["whitelist_selectors"]:
                entry["whitelist_selectors"].append(selector)
            self._save()

    def summary(self) -> dict[str, Any]:
        with self._lock:
            total_css = sum(len(v.get("css_selectors", [])) for v in self._data.values())
            total_wl = sum(len(v.get("whitelist_selectors", [])) for v in self._data.values())
            return {
                "domains": len(self._data),
                "css_rules": total_css,
                "whitelist_rules": total_wl,
            }
