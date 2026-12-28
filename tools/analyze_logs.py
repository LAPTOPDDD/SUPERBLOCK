"""Анализатор JSONL-логов NeuroGuard-FF для оптимизации моделей и порогов."""
from __future__ import annotations

import json
import statistics
import sys
from collections import Counter
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(BASE_DIR))

from backend.config import FEEDBACK_PATH, LOGS_DIR, RULES_CACHE_PATH
from backend.ml_engine import DualLGBMEngine


def p95(values: list[float]) -> float:
    if not values:
        return 0.0
    s = sorted(values)
    idx = min(len(s) - 1, int(len(s) * 0.95))
    return s[idx]


def main() -> None:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    log_files = sorted(LOGS_DIR.glob("events_*.jsonl"))
    if not log_files:
        print(f"Логи пока не найдены в {LOGS_DIR}")
        return

    events = []
    for lf in log_files:
        with lf.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    events.append(json.loads(line))
                except json.JSONDecodeError:
                    pass

    print("=" * 68)
    print(f"NeuroGuard-FF — АНАЛИЗ ЛОГОВ ({len(log_files)} файл(ов), {len(events)} событий)")
    print("=" * 68)

    by_type = Counter(e.get("type") for e in events)
    for k, v in by_type.most_common():
        print(f"  {k:<22}: {v}")

    # Сетевые решения
    net_evs = [e for e in events if e.get("type") == "net_decision"]
    if net_evs:
        net_lat = [float(e.get("elapsed_ms", 0)) for e in net_evs]
        net_act = Counter(e.get("action") for e in net_evs)
        top_blk_hosts = Counter(e.get("host") for e in net_evs if e.get("action") == "block")
        top_gray_hosts = Counter(e.get("host") for e in net_evs if e.get("action") == "gray")

        print("\n[1] СЕТЕВОЙ LightGBM:")
        print(f"  Решения : {dict(net_act)}")
        print(f"  Задержка: avg={statistics.mean(net_lat):.2f} мс | p95={p95(net_lat):.2f} мс")
        if top_blk_hosts:
            print("  Топ заблокированных хостов (по поведению, без базы):")
            for host, cnt in top_blk_hosts.most_common(10):
                print(f"    - {host:<38} ({cnt})")
        if top_gray_hosts:
            print("  Топ хостов в СЕРОЙ зоне (кандидаты на калибровку порога):")
            for host, cnt in top_gray_hosts.most_common(8):
                print(f"    - {host:<38} ({cnt})")

    # DOM-решения
    dom_evs = [e for e in events if e.get("type") == "dom_decision"]
    if dom_evs:
        dom_lat = [float(e.get("elapsed_ms", 0)) for e in dom_evs]
        dom_act = Counter(e.get("action") for e in dom_evs)
        dom_domains = Counter(e.get("domain") for e in dom_evs)
        print("\n[2] DOM LightGBM:")
        print(f"  Решения : {dict(dom_act)}")
        print(f"  Задержка: avg={statistics.mean(dom_lat):.2f} мс | p95={p95(dom_lat):.2f} мс")
        print("  Топ доменов по DOM-срабатываниям:")
        for d, cnt in dom_domains.most_common(8):
            print(f"    - {d:<38} ({cnt})")

    if oll_evs:
        oll_lat = [float(e.get("elapsed_ms", 0)) for e in oll_evs]
        ads = sum(1 for e in oll_evs if e.get("is_ad"))
        saved = sum(1 for e in oll_evs if e.get("rule_saved"))
        print("\n[3] AI (локальный AI-компилятор правил):")
        print(f"  Вызовов : {len(oll_evs)} | Найдено AD: {ads} | Сохранено правил: {saved}")
        print(f"  Задержка: avg={statistics.mean(oll_lat):.0f} мс | p95={p95(oll_lat):.0f} мс")

    # Фидбек и правила
    fb_lines = 0
    if FEEDBACK_PATH.exists():
        fb_lines = sum(1 for _ in FEEDBACK_PATH.open("r", encoding="utf-8") if _.strip())
    rules_count = 0
    if RULES_CACHE_PATH.exists():
        rc = json.loads(RULES_CACHE_PATH.read_text(encoding="utf-8"))
        rules_count = sum(len(v.get("css_selectors", [])) for v in rc.values())

    print(f"\n[4] ОБУЧЕНИЕ И КЭШ:")
    print(f"  Записей пользовательского фидбека: {fb_lines}")
    print(f"  Скомпилированных CSS-правил      : {rules_count}")

    # Feature importance
    ml = DualLGBMEngine()
    fi = ml.feature_importance()
    print("\n[5] ТОП ПРИЗНАКОВ LightGBM (Feature Importance):")
    print("  Network:", ", ".join(f"{k}({v})" for k, v in fi["net"][:6]))
    print("  DOM    :", ", ".join(f"{k}({v})" for k, v in fi["dom"][:6]))
    print("=" * 68)


if __name__ == "__main__":
    main()
