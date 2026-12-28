"""Два градиентно-бустинговых классификатора LightGBM (v0.2: балансировка весов + защита от перекоса)."""
from __future__ import annotations

import json
import pickle
import random
import time
from typing import Any

import lightgbm as lgb
import numpy as np

from .config import DOM_MODEL_PATH, FEEDBACK_PATH, NET_MODEL_PATH, TRAINING_META_PATH
from .features import (
    DOM_FEATURE_NAMES,
    NET_FEATURE_NAMES,
    extract_dom_features,
    extract_net_features,
)


def _generate_bootstrap_net_dataset(seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    """Стартовый поведенческий датасет для сетевого LightGBM (без списков доменов)."""
    rng = random.Random(seed)
    X_rows: list[list[float]] = []
    y_rows: list[int] = []

    ad_hosts = [
        "rtb-eu.dsp-net.example", "cdn-bids.adx-srv.org", "px.metrics-hub.net",
        "ssp-19.bidder-cloud.io", "t.track-edge.biz", "srv-42.teaser-feed.net",
        "static-promo.media-exchange.org", "collect.analytics-flow.io",
        "sync-88.cookie-match.net", "ad.media-net.example",
    ]
    ad_paths = [
        "/rtb/bid", "/api/v2/track/imp", "/pixel/1x1.gif", "/sdk/prebid/pbjs.min.js",
        "/banners/300x250/render.html", "/collect/beacon", "/vast/vpaid/adtag.xml",
        "/teaser/feed.json", "/gampad/ads", "/pagead/js/loader.js",
        "/promo/card", "/metrika/tag.js", "/ads/system/context.js",
    ]
    ad_rtypes = ["script", "xmlhttprequest", "beacon", "sub_frame", "image"]

    benign_hosts = [
        "news-portal.example", "cdn.news-portal.example", "static.docs-site.org",
        "api.shop-demo.net", "images.blog-platform.io", "st-cdn.social-assets.org",
        "video.media-portal.example", "auth.service-app.com", "files.repo-hub.org",
    ]
    benign_paths = [
        "/static/js/app.bundle.js", "/assets/css/main.css", "/images/article/photo-12.webp",
        "/api/v1/posts/list", "/api/v1/user/profile", "/fonts/inter-regular.woff2",
        "/content/2026/review.html", "/media/video/chunk-04.m4s", "/favicon.ico",
        "/static/icons/logo.svg", "/search/results", "/catalog/product/5421",
        "/res/assets/reaction_lol_widget_20_abc123.png",
        "/res/assets/emoji_smile_widget_24_xyz.png",
        "/api/external/donut/stats/billing-info",
    ]
    benign_rtypes = ["script", "stylesheet", "image", "font", "xmlhttprequest", "media"]

    for _ in range(350):
        host = rng.choice(ad_hosts)
        path = rng.choice(ad_paths)
        rtype = rng.choice(ad_rtypes)
        q_parts = []
        if rng.random() < 0.85:
            q_parts.append(f"utm_source=site{rng.randint(1,99)}")
        if rng.random() < 0.7:
            q_parts.append(f"bid={rng.randint(10000,99999)}")
        if rng.random() < 0.55:
            q_parts.append(f"erid=2Vtzq{rng.randint(100000,999999)}")
        if rng.random() < 0.6:
            q_parts.append(f"cb={rng.randint(1000000,9999999)}")
        if rng.random() < 0.5:
            q_parts.append(f"size={rng.choice(['300x250','728x90','300x600','1x1'])}")
        if rng.random() < 0.45:
            q_parts.append("ref_url=https%3A%2F%2Fnews-portal.example%2Farticle")
        if rng.random() < 0.4:
            q_parts.append(f"fp={rng.getrandbits(48):x}")
        url = f"https://{host}{path}" + (("?" + "&".join(q_parts)) if q_parts else "")
        vec, _ = extract_net_features(url, "https://news-portal.example/post/123", rtype)
        X_rows.append(vec)
        y_rows.append(1)

    for _ in range(440):
        same_origin = rng.random() < 0.65
        host = "news-portal.example" if same_origin else rng.choice(benign_hosts)
        path = rng.choice(benign_paths)
        rtype = "image" if path.endswith((".png", ".webp", ".svg", ".ico")) else rng.choice(benign_rtypes)
        q_parts = []
        if rng.random() < 0.35:
            q_parts.append(f"v={rng.randint(1,20)}")
        if rng.random() < 0.25:
            q_parts.append(f"page={rng.randint(1,10)}")
        if rng.random() < 0.2:
            q_parts.append(f"lang={rng.choice(['ru','en'])}")
        url = f"https://{host}{path}" + (("?" + "&".join(q_parts)) if q_parts else "")
        vec, _ = extract_net_features(url, "https://news-portal.example/post/123", rtype)
        X_rows.append(vec)
        y_rows.append(0)

    return np.array(X_rows, dtype=np.float32), np.array(y_rows, dtype=np.int32)


def _generate_bootstrap_dom_dataset(seed: int = 42) -> tuple[np.ndarray, np.ndarray]:
    """Стартовый поведенческий датасет для DOM LightGBM (v0.2: добавлены шапки, поиск, кнопки)."""
    rng = random.Random(seed)
    X_rows: list[list[float]] = []
    y_rows: list[int] = []

    iab_pairs = [(728, 90), (300, 250), (300, 600), (970, 250), (320, 100), (240, 400)]

    # 350 рекламных DOM-блоков
    for _ in range(350):
        archetype = rng.choice(["iab_iframe", "sticky_overlay", "native_erid", "obf_teaser"])
        if archetype == "iab_iframe":
            w, h = rng.choice(iab_pairs)
            item = {
                "width": w + rng.randint(-6, 6), "height": h + rng.randint(-6, 6),
                "position": rng.choice(["static", "relative", "sticky"]),
                "zIndex": rng.choice([0, 10, 100]), "tag": rng.choice(["iframe", "div"]),
                "hasIframeChild": True, "hasShadowRoot": rng.random() < 0.3,
                "hasCanvas": rng.random() < 0.2, "isDynamic": rng.random() < 0.85,
                "textLen": rng.randint(0, 40), "linkCount": rng.randint(0, 2),
                "externalLinkCount": rng.randint(0, 2), "hasAdLabel": rng.random() < 0.65,
                "hasCloseButton": rng.random() < 0.4, "hasAdAttr": rng.random() < 0.7,
                "className": rng.choice(["_x8f2a9c b91k4m", "ya_rtb_1938", "c-9a8f1e"]),
                "depth": rng.randint(4, 15), "imgCount": rng.randint(0, 2),
                "isNearEdge": rng.random() < 0.5, "viewportRatio": (w * h) / (1920 * 1080),
                "hasJsClickTrap": rng.random() < 0.5,
            }
        elif archetype == "sticky_overlay":
            w = rng.randint(280, 900)
            h = rng.randint(95, 280)
            item = {
                "width": w, "height": h, "position": "fixed",
                "zIndex": rng.randint(999, 999999), "tag": "div",
                "hasIframeChild": rng.random() < 0.5, "hasShadowRoot": rng.random() < 0.3,
                "hasCanvas": False, "isDynamic": True,
                "textLen": rng.randint(10, 120), "linkCount": rng.randint(1, 3),
                "externalLinkCount": rng.randint(1, 3), "hasAdLabel": rng.random() < 0.75,
                "hasCloseButton": True, "hasAdAttr": rng.random() < 0.7,
                "className": "f9a2c8d1 promo-banner-99x", "depth": rng.randint(2, 8),
                "imgCount": rng.randint(1, 2), "isNearEdge": True,
                "viewportRatio": (w * h) / (1920 * 1080), "hasJsClickTrap": rng.random() < 0.6,
            }
        elif archetype == "native_erid":
            w = rng.randint(260, 760)
            h = rng.randint(120, 420)
            item = {
                "width": w, "height": h, "position": "relative",
                "zIndex": rng.randint(0, 5), "tag": "div",
                "hasIframeChild": False, "hasShadowRoot": rng.random() < 0.4,
                "hasCanvas": False, "isDynamic": rng.random() < 0.7,
                "textLen": rng.randint(35, 220), "linkCount": rng.randint(1, 4),
                "externalLinkCount": rng.randint(1, 4), "hasAdLabel": True,
                "hasCloseButton": rng.random() < 0.5, "hasAdAttr": rng.random() < 0.5,
                "className": "card-feed _k8d2m9a", "depth": rng.randint(5, 16),
                "imgCount": rng.randint(1, 3), "isNearEdge": False,
                "viewportRatio": (w * h) / (1920 * 1080), "hasJsClickTrap": rng.random() < 0.4,
            }
        else:  # obf_teaser
            w = rng.randint(200, 360)
            h = rng.randint(180, 360)
            item = {
                "width": w, "height": h, "position": "relative", "zIndex": 1,
                "tag": "div", "hasIframeChild": rng.random() < 0.4,
                "hasShadowRoot": rng.random() < 0.5, "hasCanvas": rng.random() < 0.35,
                "isDynamic": True, "textLen": rng.randint(15, 90),
                "linkCount": rng.randint(1, 3), "externalLinkCount": rng.randint(1, 3),
                "hasAdLabel": rng.random() < 0.6, "hasCloseButton": rng.random() < 0.3,
                "hasAdAttr": rng.random() < 0.4, "className": "z8x1c9v2 q4w7e2r5",
                "depth": rng.randint(6, 18), "imgCount": rng.randint(1, 2),
                "isNearEdge": rng.random() < 0.3, "viewportRatio": (w * h) / (1920 * 1080),
                "hasJsClickTrap": True,
            }
        X_rows.append(extract_dom_features(item))
        y_rows.append(1)

    # 520 нормальных DOM-блоков (добавили поисковую выдачу и фиксированные шапки с обфусцированными классами!)
    for _ in range(520):
        archetype = rng.choice([
            "article", "navbar", "fixed_div_header", "search_result",
            "content_card", "sidebar_menu", "video", "floating_totop",
        ])
        if archetype == "article":
            w, h = rng.randint(620, 1000), rng.randint(500, 2200)
            item = {
                "width": w, "height": h, "position": "static", "zIndex": 0, "tag": "article",
                "hasIframeChild": False, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": False, "textLen": rng.randint(600, 4500),
                "linkCount": rng.randint(2, 18), "externalLinkCount": rng.randint(0, 2),
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": "article-body main-content", "depth": rng.randint(3, 9),
                "imgCount": rng.randint(1, 5), "isNearEdge": False,
                "viewportRatio": min(1.5, (w * h) / (1920 * 1080)), "hasJsClickTrap": False,
            }
        elif archetype in ("navbar", "fixed_div_header"):
            w, h = rng.randint(1200, 1920), rng.randint(44, 76)
            item = {
                "width": w, "height": h, "position": "fixed",
                "zIndex": rng.randint(50, 1000),
                "tag": "div" if archetype == "fixed_div_header" else "header",
                "hasIframeChild": False, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": rng.random() < 0.3, "textLen": rng.randint(10, 180),
                "linkCount": rng.randint(3, 18), "externalLinkCount": 0,
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": rng.choice(["top-header nav-bar", "a7f9k2m1", ""]),
                "depth": rng.randint(1, 5), "imgCount": rng.randint(0, 2),
                "isNearEdge": True, "viewportRatio": (w * h) / (1920 * 1080),
                "hasJsClickTrap": False,
            }
        elif archetype == "search_result":
            # Поисковая выдача (как Google div.yuRUbf: 700x74, внешняя ссылка, обфусцированный класс, БЕЗ рекламы)
            w, h = rng.randint(580, 760), rng.randint(60, 130)
            item = {
                "width": w, "height": h, "position": "static", "zIndex": 0, "tag": "div",
                "hasIframeChild": False, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": False, "textLen": rng.randint(45, 220),
                "linkCount": rng.randint(1, 3), "externalLinkCount": rng.randint(1, 2),
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": rng.choice(["yuRUbf", "b8lM7", "kb0PBd A9Y9g"]),
                "depth": rng.randint(8, 18), "imgCount": rng.randint(0, 1),
                "isNearEdge": False, "viewportRatio": (w * h) / (1920 * 1080),
                "hasJsClickTrap": False,
            }
        elif archetype == "floating_totop":
            w, h = rng.randint(44, 72), rng.randint(44, 72)
            item = {
                "width": w, "height": h, "position": "fixed", "zIndex": 999, "tag": "div",
                "hasIframeChild": False, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": False, "textLen": rng.randint(0, 10),
                "linkCount": rng.randint(0, 1), "externalLinkCount": 0,
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": "totop-wrapper scroll-up", "depth": rng.randint(2, 6),
                "imgCount": 0, "isNearEdge": True, "viewportRatio": (w * h) / (1920 * 1080),
                "hasJsClickTrap": False,
            }
        elif archetype == "content_card":
            w, h = rng.randint(260, 520), rng.randint(200, 440)
            item = {
                "width": w, "height": h, "position": "relative", "zIndex": 0, "tag": "div",
                "hasIframeChild": False, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": rng.random() < 0.25, "textLen": rng.randint(80, 320),
                "linkCount": rng.randint(1, 4), "externalLinkCount": 0,
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": "post-card news-item", "depth": rng.randint(4, 12),
                "imgCount": 1, "isNearEdge": False,
                "viewportRatio": (w * h) / (1920 * 1080), "hasJsClickTrap": False,
            }
        elif archetype == "sidebar_menu":
            w, h = rng.randint(200, 320), rng.randint(350, 800)
            item = {
                "width": w, "height": h, "position": "sticky", "zIndex": 5, "tag": "aside",
                "hasIframeChild": False, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": False, "textLen": rng.randint(150, 700),
                "linkCount": rng.randint(8, 30), "externalLinkCount": rng.randint(0, 2),
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": "sidebar navigation-menu", "depth": rng.randint(2, 7),
                "imgCount": rng.randint(0, 2), "isNearEdge": False,
                "viewportRatio": (w * h) / (1920 * 1080), "hasJsClickTrap": False,
            }
        else:  # video
            w, h = rng.randint(640, 1280), rng.randint(360, 720)
            item = {
                "width": w, "height": h, "position": "relative", "zIndex": 1, "tag": "div",
                "hasIframeChild": rng.random() < 0.35, "hasShadowRoot": False, "hasCanvas": False,
                "isDynamic": False, "textLen": rng.randint(10, 100),
                "linkCount": rng.randint(0, 3), "externalLinkCount": 0,
                "hasAdLabel": False, "hasCloseButton": False, "hasAdAttr": False,
                "className": "video-player-container", "depth": rng.randint(3, 10),
                "imgCount": rng.randint(0, 1), "isNearEdge": False,
                "viewportRatio": (w * h) / (1920 * 1080), "hasJsClickTrap": False,
            }
        X_rows.append(extract_dom_features(item))
        y_rows.append(0)

    return np.array(X_rows, dtype=np.float32), np.array(y_rows, dtype=np.int32)


def _load_feedback(kind: str, *, through: float | None = None) -> tuple[list[list[float]], list[int], list[float]]:
    """Загружает фидбек с аккуратными весами (защита от перекоса, если много label=1 и мало label=0)."""
    if not FEEDBACK_PATH.exists():
        return [], [], []
    X_fb: list[list[float]] = []
    y_fb: list[int] = []
    w_fb: list[float] = []
    with FEEDBACK_PATH.open("r", encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line:
                continue
            try:
                rec = json.loads(line)
            except json.JSONDecodeError:
                continue
            if rec.get("kind") != kind:
                continue
            if through is not None and rec.get("ts", 0) > through:
                continue
            meta = rec.get("meta") or {}
            # Пропускаем мусорный фидбек от нашего же UI (ng-btn-hide из v0.1)
            sel = str(meta.get("selector", ""))
            if "ng-btn-" in sel or "ng-ff-" in sel:
                continue
            feats = rec.get("features")
            label = rec.get("label")
            if isinstance(feats, list) and label in (0, 1):
                X_fb.append([float(v) for v in feats])
                y_fb.append(int(label))
                # False Positive ("не реклама") важнее защитить (вес 3.0), пропущенная реклама — 1.8
                w_fb.append(3.0 if label == 0 else 1.8)
    return X_fb, y_fb, w_fb


class DualLGBMEngine:
    """Управляет двумя моделями LightGBM (сетевой и DOM) с быстрым инференсом."""

    def __init__(self) -> None:
        self.net_model: lgb.LGBMClassifier | None = None
        self.dom_model: lgb.LGBMClassifier | None = None
        self.last_trained_at: float = 0.0
        self.feedback_counts: dict[str, int] = {"net": 0, "dom": 0}
        self.training_runs = 0
        self._load_or_train()

    def _fit_model(self, X: np.ndarray, y: np.ndarray, sample_weight: np.ndarray) -> lgb.LGBMClassifier:
        clf = lgb.LGBMClassifier(
            n_estimators=95,
            max_depth=5,
            num_leaves=20,
            learning_rate=0.07,
            subsample=0.85,
            colsample_bytree=0.85,
            min_child_samples=10,
            class_weight="balanced",
            random_state=42,
            n_jobs=2,
            verbose=-1,
        )
        clf.fit(X, y, sample_weight=sample_weight)
        return clf

    def _load_or_train(self) -> None:
        if TRAINING_META_PATH.exists():
            try:
                meta = json.loads(TRAINING_META_PATH.read_text(encoding="utf-8"))
                self.training_runs = int(meta.get("training_runs", 0))
            except Exception:
                self.training_runs = 0
        if NET_MODEL_PATH.exists() and DOM_MODEL_PATH.exists():
            try:
                with NET_MODEL_PATH.open("rb") as f:
                    self.net_model = pickle.load(f)
                with DOM_MODEL_PATH.open("rb") as f:
                    self.dom_model = pickle.load(f)
                self.last_trained_at = NET_MODEL_PATH.stat().st_mtime
                for kind, model, path in (("net", self.net_model, NET_MODEL_PATH),
                                          ("dom", self.dom_model, DOM_MODEL_PATH)):
                    count = getattr(model, "ng_feedback_count_", None)
                    if count is None:  # Older models predate the saved training counts.
                        count = len(_load_feedback(kind, through=path.stat().st_mtime)[1])
                    self.feedback_counts[kind] = count
                return
            except Exception:
                pass
        self.retrain()

    def training_status(self) -> dict[str, Any]:
        return {
            "trained_at": self.last_trained_at,
            "runs": self.training_runs,
            "used": sum(self.feedback_counts.values()),
            "pending": sum(max(0, len(_load_feedback(k)[1]) - n)
                           for k, n in self.feedback_counts.items()),
        }

    def retrain(self) -> dict[str, Any]:
        t0 = time.perf_counter()

        # 1. Network model
        X_net, y_net = _generate_bootstrap_net_dataset()
        w_net = np.ones(len(y_net), dtype=np.float32)
        fb_net_x, fb_net_y, fb_net_w = _load_feedback("net")
        if fb_net_x:
            X_net = np.vstack([X_net, np.array(fb_net_x, dtype=np.float32)])
            y_net = np.concatenate([y_net, np.array(fb_net_y, dtype=np.int32)])
            w_net = np.concatenate([w_net, np.array(fb_net_w, dtype=np.float32)])
        self.net_model = self._fit_model(X_net, y_net, w_net)
        self.net_model.ng_feedback_count_ = len(fb_net_y)
        with NET_MODEL_PATH.open("wb") as f:
            pickle.dump(self.net_model, f)

        # 2. DOM model
        X_dom, y_dom = _generate_bootstrap_dom_dataset()
        w_dom = np.ones(len(y_dom), dtype=np.float32)
        fb_dom_x, fb_dom_y, fb_dom_w = _load_feedback("dom")
        if fb_dom_x:
            X_dom = np.vstack([X_dom, np.array(fb_dom_x, dtype=np.float32)])
            y_dom = np.concatenate([y_dom, np.array(fb_dom_y, dtype=np.int32)])
            w_dom = np.concatenate([w_dom, np.array(fb_dom_w, dtype=np.float32)])
        self.dom_model = self._fit_model(X_dom, y_dom, w_dom)
        self.dom_model.ng_feedback_count_ = len(fb_dom_y)
        with DOM_MODEL_PATH.open("wb") as f:
            pickle.dump(self.dom_model, f)

        self.last_trained_at = time.time()
        self.training_runs += 1
        TRAINING_META_PATH.write_text(
            json.dumps({"training_runs": self.training_runs, "trained_at": self.last_trained_at}, ensure_ascii=False),
            encoding="utf-8",
        )
        self.feedback_counts = {
            "net": len(fb_net_y),
            "dom": len(fb_dom_y),
        }
        elapsed_ms = round((time.perf_counter() - t0) * 1000, 1)
        return {
            "status": "ok",
            "elapsed_ms": elapsed_ms,
            "net_samples": int(len(y_net)),
            "dom_samples": int(len(y_dom)),
            "feedback_counts": self.feedback_counts,
        }

    def predict_net(self, vec: list[float]) -> float:
        assert self.net_model is not None
        arr = np.array([vec], dtype=np.float32)
        return float(self.net_model.booster_.predict(arr)[0])

    def predict_dom_batch(self, vecs: list[list[float]]) -> list[float]:
        assert self.dom_model is not None
        if not vecs:
            return []
        arr = np.array(vecs, dtype=np.float32)
        probs = self.dom_model.booster_.predict(arr)
        return [float(p) for p in probs]

    def feature_importance(self) -> dict[str, list[tuple[str, int]]]:
        res: dict[str, list[tuple[str, int]]] = {"net": [], "dom": []}
        if self.net_model is not None:
            pairs = list(zip(NET_FEATURE_NAMES, self.net_model.feature_importances_.tolist()))
            res["net"] = sorted(pairs, key=lambda x: x[1], reverse=True)[:10]
        if self.dom_model is not None:
            pairs = list(zip(DOM_FEATURE_NAMES, self.dom_model.feature_importances_.tolist()))
            res["dom"] = sorted(pairs, key=lambda x: x[1], reverse=True)[:10]
        return res

    @staticmethod
    def save_feedback(kind: str, features: list[float], label: int, meta: dict[str, Any]) -> None:
        record = {
            "ts": time.time(),
            "kind": kind,
            "label": int(label),
            "features": features,
            "meta": meta,
        }
        with FEEDBACK_PATH.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
