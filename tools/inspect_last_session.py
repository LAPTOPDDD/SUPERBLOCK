"""Разбор последней сессии (v0.2) из логов NeuroGuard-FF."""
from __future__ import annotations

import json
import sys
from collections import Counter
from pathlib import Path

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

BASE = Path(__file__).resolve().parent.parent
logs = sorted((BASE / "logs").glob("events_*.jsonl"))

all_evs = []
for f in logs:
    for line in f.open(encoding="utf-8"):
        if line.strip():
            all_evs.append(json.loads(line))

# Разбиваем на сессии по паузе > 180 сек
sessions: list[list[dict]] = []
cur: list[dict] = []
prev_ts = None
for e in all_evs:
    ts = e.get("ts", 0)
    if prev_ts is not None and ts - prev_ts > 180:
        sessions.append(cur)
        cur = []
    cur.append(e)
    prev_ts = ts
if cur:
    sessions.append(cur)

print(f"TOTAL SESSIONS: {len(sessions)}")
for i, s in enumerate(sessions):
    t0 = s[0].get("iso", "")
    t1 = s[-1].get("iso", "")
    types = Counter(e["type"] for e in s)
    print(f"  Session {i+1}: {len(s)} events ({t0} .. {t1}) -> {dict(types)}")

last = sessions[-1] if sessions else []
print("\n=== LAST SESSION (v0.2) DETAILS ===")

net_blk = [e for e in last if e["type"] == "net_decision" and e["action"] == "block"]
net_gray = [e for e in last if e["type"] == "net_decision" and e["action"] == "gray"]
net_allow = [e for e in last if e["type"] == "net_decision" and e["action"] == "allow"]
print(f"NET: allow={len(net_allow)}, block={len(net_blk)}, gray={len(net_gray)}")
print("  Top NET blocked hosts:", Counter(e["host"] for e in net_blk).most_common(15))
if net_gray:
    print("  Top NET gray hosts:", Counter(e["host"] for e in net_gray).most_common(10))

# Проверим подозрительные 1st-party/CDN блокировки в последней сессии
print("\n  Sample NET blocked (non-obvious hosts):")
obvious = ("rs.mail.ru", "top-fwz1.mail.ru", "mc.yandex.ru", "ad.mail.ru", "rok.mail.ru", "ad.adriver.ru", "www.tns-counter.ru", "counter.yadro.ru", "stats.vk-portal.net")
seen_u = set()
for e in net_blk:
    h = e["host"]
    if h in obvious:
        continue
    k = (h, e["url"].split("?")[0][:70])
    if k in seen_u:
        continue
    seen_u.add(k)
    print(f"    [{e['prob']}] {e['resource_type']:<14} 3p={str(e['is_third_party']):<5} {e['url'][:105]}")
    if len(seen_u) >= 20:
        break

dom_evs = [e for e in last if e["type"] == "dom_decision"]
print(f"\nDOM: {len(dom_evs)} flagged ({dict(Counter(e['action'] for e in dom_evs))})")
print("  Top DOM domains:", Counter(e["domain"] for e in dom_evs).most_common(10))
for dom, _ in Counter(e["domain"] for e in dom_evs).most_common(6):
    sample = [e for e in dom_evs if e["domain"] == dom]
    print(f"  --- {dom} ({len(sample)} events) ---")
    seen_s = set()
    for d in sample:
        key = (d["selector"], d["size"])
        if key in seen_s:
            continue
        seen_s.add(key)
        print(f"    [{d['action']:<5} {d['prob']}] {d['size']:<10} {d['selector'][:45]:<45} | lbl={str(d['has_ad_label']):<5} | txt={d['text_snippet'][:40]}")
        if len(seen_s) >= 5:
            break

print(f"\nAI: {len(oll_evs)} calls (is_ad=True: {sum(1 for o in oll_evs if o.get('is_ad'))}, saved: {sum(1 for o in oll_evs if o.get('rule_saved'))})")
for o in oll_evs[:20]:
    print(f"  [{o['type']:<18}] {o['domain']:<22} ad={str(o['is_ad']):<5} ({o['confidence']}) saved={str(o.get('rule_saved')):<5} | sel={o['selector'][:38]:<38} | {o['reason'][:45]}")

fb_evs = [e for e in last if e["type"] == "user_feedback"]
print(f"\nUSER FEEDBACK IN LAST SESSION: {len(fb_evs)} (label=1: {sum(1 for f in fb_evs if f['label']==1)}, label=0: {sum(1 for f in fb_evs if f['label']==0)})")
for fb in fb_evs[:20]:
    print(f"  kind={fb['kind']} label={fb['label']} dom={fb['domain']:<20} sel={fb['selector'][:50]}")
