"""Локальный движок NeuroGuard-FF (LightGBM + JSONL логи)."""
from __future__ import annotations

import time
from typing import Any

from pydantic import BaseModel, Field

from .config import (
    DOM_BLOCK_THRESHOLD,
    DOM_GRAY_LOW,
    NET_BLOCK_THRESHOLD,
    NET_GRAY_LOW,
)
from .features import extract_dom_features, extract_net_features, is_protected_dom_candidate
from .logger import EventLogger
from .ml_engine import DualLGBMEngine
from .rules_store import RulesStore

ml = DualLGBMEngine()
logger = EventLogger()
rules_store = RulesStore()



class NetCheckRequest(BaseModel):
    url: str
    page_url: str = ""
    resource_type: str = "other"


class DomCandidate(BaseModel):
    uid: str
    tag: str = "div"
    id: str = ""
    className: str = ""
    selector: str = ""
    width: float = 0
    height: float = 0
    position: str = "static"
    zIndex: float = 0
    hasIframeChild: bool = False
    hasShadowRoot: bool = False
    hasCanvas: bool = False
    isDynamic: bool = False
    textLen: int = 0
    linkCount: int = 0
    externalLinkCount: int = 0
    hasAdLabel: bool = False
    markedBanner: bool = False
    hasCloseButton: bool = False
    hasAdAttr: bool = False
    depth: int = 0
    imgCount: int = 0
    isNearEdge: bool = False
    viewportRatio: float = 0.0
    hasJsClickTrap: bool = False
    sampleHref: str = ""
    textSnippet: str = ""
    htmlSnippet: str = ""


class DomBatchRequest(BaseModel):
    domain: str
    page_url: str = ""
    candidates: list[DomCandidate] = Field(default_factory=list)


class FeedbackRequest(BaseModel):
    kind: str  # "net" or "dom"
    label: int  # 1 = ad, 0 = not ad
    domain: str = ""
    selector: str = ""
    url: str = ""
    page_url: str = ""
    resource_type: str = "other"
    candidate: dict[str, Any] | None = None


async def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "engine": "NeuroGuard-FF",
        "counters": logger.counters,
        "rules": rules_store.summary(),
        "feedback_counts": ml.feedback_counts,
        "training": ml.training_status(),
        "thresholds": {
            "net_block": NET_BLOCK_THRESHOLD,
            "dom_block": DOM_BLOCK_THRESHOLD,
        },
    }


async def score_net(req: NetCheckRequest) -> dict[str, Any]:
    t0 = time.perf_counter()
    vec, meta = extract_net_features(req.url, req.page_url, req.resource_type)
    if meta.get("is_benign_asset"):
        prob = 0.01
    else:
        prob = ml.predict_net(vec)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)

    if prob >= NET_BLOCK_THRESHOLD:
        action = "block"
        logger.inc("net_blocked")
    elif prob >= NET_GRAY_LOW:
        action = "gray"
        logger.inc("net_gray")
    else:
        action = "allow"
    logger.inc("net_checked")

    # Логируем все заблокированные, серую зону и выборку разрешённых 3rd-party для анализа
    if action != "allow" or meta["is_third_party"]:
        logger.log(
            "net_decision",
            {
                "action": action,
                "prob": round(prob, 4),
                "elapsed_ms": elapsed_ms,
                "url": req.url[:260],
                "host": meta["host"],
                "page_host": meta["page_host"],
                "resource_type": meta["resource_type"],
                "is_third_party": meta["is_third_party"],
                "ad_tokens": meta["ad_token_count"],
                "tracking_params": meta["tracking_params"],
                "has_erid": meta["has_erid"],
            },
        )

    return {
        "action": action,
        "prob": round(prob, 4),
        "elapsed_ms": elapsed_ms,
    }


async def score_dom(req: DomBatchRequest) -> dict[str, Any]:
    t0 = time.perf_counter()
    raw_items = [c.model_dump() for c in req.candidates]
    vecs = [extract_dom_features(item) for item in raw_items]
    probs = ml.predict_dom_batch(vecs)
    elapsed_ms = round((time.perf_counter() - t0) * 1000, 3)

    domain_rules = rules_store.get_domain_rules(req.domain)
    whitelist = set(domain_rules["whitelist_selectors"])

    results = []
    gray_queued = 0

    for item, prob in zip(raw_items, probs):
        logger.inc("dom_checked")
        sel = item.get("selector", "")
        if (sel and sel in whitelist) or is_protected_dom_candidate({**item, "domain": req.domain}):
            action = "allow"
        elif item["markedBanner"] or prob >= DOM_BLOCK_THRESHOLD:
            action = "block"
            logger.inc("dom_blocked")
        elif prob >= DOM_GRAY_LOW:
            action = "gray"
            logger.inc("dom_gray")
        else:
            action = "allow"

        results.append({
            "uid": item["uid"],
            "source": "LABEL" if item["markedBanner"] else "LGBM",
            "action": action,
            "prob": round(prob, 4),
        })

        if action != "allow":
            logger.log(
                "dom_decision",
                {
                    "domain": req.domain,
                    "page_host": req.domain,
                    "action": action,
                    "prob": round(prob, 4),
                    "elapsed_ms": elapsed_ms,
                    "tag": item["tag"],
                    "selector": sel[:140],
                    "size": f"{int(item['width'])}x{int(item['height'])}",
                    "position": item["position"],
                    "has_ad_label": item["hasAdLabel"],
                    "has_iframe": item["hasIframeChild"] or item["tag"] == "iframe",
                    "ext_links": item["externalLinkCount"],
                    "text_snippet": item["textSnippet"][:80],
                },
            )

    return {
        "results": results,
        "rules": domain_rules["css_selectors"],
        "elapsed_ms": elapsed_ms,
        "gray_queued_for_ai": gray_queued,
    }


async def get_rules(domain: str) -> dict[str, Any]:
    return rules_store.get_domain_rules(domain)


async def submit_feedback(req: FeedbackRequest) -> dict[str, Any]:
    """Принимает поправку пользователя: False Positive (label=0) или False Negative (label=1)."""
    if req.kind == "net":
        vec, meta = extract_net_features(req.url, req.page_url, req.resource_type)
        ml.save_feedback("net", vec, req.label, {"url": req.url[:240], **meta})
    else:
        cand = req.candidate or {}
        vec = extract_dom_features(cand)
        ml.save_feedback("dom", vec, req.label, {"domain": req.domain, "selector": req.selector})
        if req.domain and req.selector:
            if req.label == 0:
                rules_store.whitelist_selector(req.domain, req.selector)
            else:
                rules_store.add_css_rule(
                    req.domain,
                    req.selector,
                    source="user_picker",
                    reason="Выбрано пользователем",
                    allow_obfuscated=False,
                )

    logger.inc("feedback_fp" if req.label == 0 else "feedback_fn")
    logger.log(
        "user_feedback",
        {
            "kind": req.kind,
            "label": req.label,
            "domain": req.domain,
            "selector": req.selector[:140],
            "url": req.url[:200],
        },
    )
    return {"status": "saved"}


async def retrain() -> dict[str, Any]:
    stats = ml.retrain()
    logger.log("model_retrained", stats)
    return stats


async def recent_logs(domain: str | None = None, limit: int = 40) -> dict[str, Any]:
    return {
        "counters": logger.counters,
        "events": logger.recent(domain=domain, limit=limit),
        "feature_importance": ml.feature_importance(),
    }
