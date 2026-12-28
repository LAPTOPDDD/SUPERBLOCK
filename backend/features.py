"""Извлечение поведенческих и структурных признаков (v0.3 — анти-тарабарщина Дзена, авто-обобщение ID, жёсткая защита каркаса)."""
from __future__ import annotations

import math
import re
from collections import Counter
from typing import Any
from urllib.parse import parse_qs, urlparse

IAB_SIZES = [
    (728, 90), (300, 250), (336, 280), (300, 600), (160, 600),
    (970, 250), (970, 90), (320, 50), (320, 100), (468, 60),
    (240, 400), (250, 250), (200, 200), (120, 600), (1000, 90),
    (1000, 120), (300, 100),
]

TRACKING_PARAM_RE = re.compile(
    r"^(utm_|fbclid|gclid|yclid|ymclid|erid|bid|rtb|ssp|dsp|imp|impression|"
    r"clickid|adid|ad_id|slot|zone|banner|campaign|creative|referrer|ref_url|"
    r"screen|viewport|dpr|tz|fp|fingerprint|cb|cachebuster|ord|correlator)",
    re.IGNORECASE,
)

AD_PATH_TOKEN_RE = re.compile(
    r"(^|[/_\-.])(ad|ads|adv|advert|adfox|ads_light|spec-ads|ad-proxy|banner|banners|"
    r"pixel|beacon|telemetry|track|tracker|tracking|collect|metrics|rtb|prebid|bid|pbjs|"
    r"promo|promo2|sponsor|teaser|tizer|popunder|clickunder|vast|vpaid|ima3|pagead|"
    r"gampad|metrika|counter|an\.js|context\.js|mytarget)([/_\-.]|$)",
    re.IGNORECASE,
)

BENIGN_ASSET_RE = re.compile(
    r"(reaction_|emoji|sticker|avatar|favicon|sprite|icons?/|/fonts?/|/billing-info)",
    re.IGNORECASE,
)

SIZE_IN_URL_RE = re.compile(r"\b(300x250|728x90|300x600|160x600|970x250|320x50|240x400|1x1)\b", re.I)

# Защищённые элементы интерфейса и каркаса страницы
PROTECTED_LAYOUT_RE = re.compile(
    r"(page_header|page_layout|page_body|layoutwrapper|asidecolumn|toppanel|top-?bar|"
    r"top_main|maincontent|uppercontent|root_columns|navbar|nav-?bar|h-menu|main-?menu|"
    r"site-?header|layout-container|layout-aside|asideblock|search-?result|yurubf|"
    r"totop|to-?top|scroll-?top|ng-ff-|ng-btn-|avatar|footer|breadcrumbs|pagination|"
    r"comments?|video-?player|login|auth-?form|checkout|cart|uk-position-|uk-width-|"
    r"design\d+header|nf-inner|ease-spring)",
    re.IGNORECASE,
)

# Частые нормальные CSS-слова с 4 согласными подряд (чтобы не путать с тарабарщиной Дзена)
KNOWN_CSS_WORDS = {
    "html", "https", "script", "scroll", "strict", "strong", "spring", "width",
    "height", "right", "light", "night", "first", "match", "watch", "switch",
    "fetch", "block", "click", "track", "widget", "slider", "banner", "button",
    "bottom", "center", "header", "footer", "wrapper", "content", "article",
    "section", "profile", "studio", "market", "search", "player", "hidden",
    "sticky", "fixed", "system", "desktop", "mobile", "screen", "length",
    "bright", "flight", "weight", "thread", "stream", "string", "struct",
    "display", "control", "stretch", "scratch", "splash", "split", "month",
    "world", "chart", "short", "smart", "start", "sport", "stand", "store",
    "style", "state", "stack", "stage", "story", "strip", "front", "print",
    "point", "count", "mount", "round", "sound", "bound", "found", "brand",
    "grand", "trend", "field", "yield", "build", "child", "cards", "links",
    "posts", "items", "lists", "forms", "views", "texts", "icons", "fonts",
    "blogs", "feeds", "chats", "games", "shops", "tools", "stats", "promo",
    "adfox", "yandex", "rambler", "dzenpro", "crossposting", "onboarding",
    "claimable", "predictions", "viewport", "full", "story", "multi",
}

RESOURCE_TYPES = {
    "script": 1,
    "xmlhttprequest": 2,
    "fetch": 2,
    "image": 3,
    "imageset": 3,
    "sub_frame": 4,
    "beacon": 5,
    "ping": 5,
    "stylesheet": 6,
    "font": 7,
    "media": 8,
    "websocket": 9,
    "other": 10,
}

NET_FEATURE_NAMES = [
    "is_third_party", "resource_type_id", "is_script", "is_subframe", "is_beacon",
    "is_xhr", "is_image", "url_len", "path_len", "query_len", "num_query_params",
    "num_tracking_params", "tracking_param_ratio", "subdomain_count", "domain_len",
    "domain_entropy", "path_entropy", "query_entropy", "digit_ratio_host",
    "digit_ratio_path", "has_ad_path_token", "ad_token_count", "has_size_in_url",
    "has_1x1_hint", "has_erid_param", "has_json_or_jsonp", "has_redirect_url_in_query",
    "path_depth", "is_ip_host", "has_hyphen_in_host",
]

DOM_FEATURE_NAMES = [
    "width", "height", "area_log", "aspect_ratio", "is_iab_size", "is_fixed_or_sticky",
    "z_index_log", "is_iframe", "has_iframe_child", "has_shadow_root", "has_canvas",
    "is_dynamic_mutation", "text_len", "text_density", "link_count", "external_link_count",
    "external_link_ratio", "has_erid_or_ad_label", "has_close_button_hint",
    "has_ad_attr_hint", "obfuscated_class_score", "depth_in_dom", "img_count",
    "is_near_top_or_bottom", "covers_viewport_ratio", "has_js_click_trap",
]


def shannon_entropy(text: str) -> float:
    if not text:
        return 0.0
    counts = Counter(text)
    length = len(text)
    return -sum((c / length) * math.log2(c / length) for c in counts.values())


def extract_etld1(host: str) -> str:
    host = (host or "").lower().split(":")[0].strip(".")
    parts = [p for p in host.split(".") if p]
    if len(parts) <= 2:
        return host
    if parts[-2] in {"co", "com", "org", "net", "gov", "edu", "ac"} and len(parts) >= 3:
        return ".".join(parts[-3:])
    return ".".join(parts[-2:])


def is_gibberish_css_token(token: str) -> bool:
    """
    Детектор случайной обфускации CSS-классов (включая буквенную тарабарщину Дзена без цифр):
    примеры: nwztvu-ksbxcl-ml, pjrsbtjyti-hmd-yswtdcd, f87e70c9d, r8rxiq7lbky, C8aBd2.
    """
    tok = (token or "").strip().lstrip(".")
    if not tok or len(tok) < 5:
        return False
    low = tok.lower()
    if any(w in low for w in ("banner", "adfox", "yandex_rtb", "promo", "teaser", "sponsor", "slider", "reward", "card")):
        return False

    # 1. Длинный hex-хвост CSS Modules (Avito/Webpack): foo-f2fb14ad556e74b2
    if re.search(r"[-_][0-9a-f]{8,}$", low):
        return True

    # 2. Чистый hex-хеш (Topwar/Rambler): f87e70c9d, e613cda09, aaf3d6193
    if re.fullmatch(r"[a-z]?[0-9a-f]{7,}", low) and any(c.isdigit() for c in low):
        return True

    # 3. Смешанные буквы+цифры высокой энтропии: r8rxiq7lbky, uu9qyoc2ee5, h0jeum86ds8
    if any(c.isdigit() for c in tok) and len(tok) >= 6 and shannon_entropy(tok) >= 2.35:
        # Не считаем обфускацией осмысленные слова с цифрой на конце вроде slider2 или v2
        if not re.fullmatch(r"[a-z_-]{4,}\d{1,2}", low):
            return True

    # 4. Короткие смешанные регистры (VK/Google): C8aBd2, rrJlLn, yuRUbf, b8lM7
    if 5 <= len(tok) <= 8 and any(c.isupper() for c in tok) and any(c.islower() for c in tok):
        if sum(1 for c in tok[1:] if c.isupper()) >= 2 or any(c.isdigit() for c in tok):
            return True

    # 5. Буквенная тарабарщина Дзена без цифр: nwztvu-ksbxcl-ml, atvuhjhrp-pf-qlxathjwjd-binzioddpw
    # Предварительно разбиваем camelCase, чтобы feedRightAppsBlock -> feed_Right_Apps_Block не считался тарабарщиной
    decamel = re.sub(r"([a-z])([A-Z])", r"\1_\2", tok).lower()
    parts = [p for p in re.split(r"[-_]+", decamel) if p]
    if parts:
        gib_parts = 0
        checked = 0
        for p in parts:
            if len(p) < 4 or not p.isalpha():
                continue
            if p in KNOWN_CSS_WORDS:
                continue
            checked += 1
            vowels = sum(1 for c in p if c in "aeiouy")
            vowel_ratio = vowels / len(p)
            has_5_cons = bool(re.search(r"[bcdfghjklmnpqrstvwxz]{5,}", p))
            has_4_cons = bool(re.search(r"[bcdfghjklmnpqrstvwxz]{4,}", p))
            # Кластер из 5 согласных (ksbxcl, pjrsbt, yswtdcd, qlxth) или почти нет гласных
            if has_5_cons or (len(p) >= 5 and vowel_ratio < 0.18) or (len(p) >= 6 and has_4_cons and vowel_ratio < 0.28):
                gib_parts += 1
        if checked >= 1 and gib_parts >= max(1, (checked + 1) // 2):
            return True

    return False


def is_protected_dom_candidate(item: dict[str, Any]) -> bool:
    """Жёсткая защита от ложных срабатываний на шапки, меню, поиск и каркас страниц."""
    tag = str(item.get("tag", "")).lower()
    if tag in {"header", "nav", "main", "footer", "form", "body", "html"}:
        return True

    elem_id = str(item.get("id", "")).strip().lower()
    if elem_id in {"page", "app", "root", "wrapper", "content", "main", "layout", "container"}:
        return True

    ident = f"{item.get('id', '')} {item.get('className', '')} {item.get('selector', '')}"
    if PROTECTED_LAYOUT_RE.search(ident):
        return True

    w = float(item.get("width", 0) or 0)
    h = float(item.get("height", 0) or 0)
    text_len = float(item.get("textLen", 0) or 0)
    has_ad_label = bool(item.get("hasAdLabel"))
    has_ad_attr = bool(item.get("hasAdAttr"))
    has_iframe = bool(item.get("hasIframeChild")) or tag == "iframe"

    # Ни один рекламный баннер не бывает выше 1050px (защита #page 1320x5427 и #page_layout 1108x22664)
    if h > 1050:
        return True

    # Контейнер с огромным объёмом текста — это статья или лента, а не рекламный блок
    if text_len > 1200:
        return True

    # Полноширинная тонкая верхняя/нижняя панель навигации (1879x48, 1879x64)
    if w >= 1100 and h <= 92 and not has_ad_label and not has_ad_attr and not has_iframe:
        return True

    # Гигантские контейнеры, закрывающие почти всю страницу
    if w >= 1000 and h >= 650 and not has_ad_label and not has_ad_attr:
        return True

    # Поисковая выдача Google/Bing/DuckDuckGo без явных рекламных меток
    domain = str(item.get("domain", "")).lower()
    if any(se in domain for se in ("google.", "bing.", "duckduckgo.")) and not has_ad_label and not has_ad_attr:
        return True

    return False


def is_obfuscated_selector(sel: str) -> bool:
    """Определяет, состоит ли селектор только из одноразовых случайных хеш/тарабарских классов."""
    sel = (sel or "").strip()
    if not sel or "#" in sel or "[" in sel:
        return False
    # Поддерживаем и `div.f87e70c9d`, и `.f87e70c9d` без имени тега
    if not re.fullmatch(r"[a-z]*(\.[a-zA-Z0-9_-]+)+", sel):
        return False
    classes = [c for c in sel.split(".")[1:] if c]
    if not classes:
        return False
    return all(is_gibberish_css_token(c) for c in classes)


def generalize_ad_selector(sel: str) -> str:
    """
    Умное авто-обобщение динамических рекламных ID и классов:
    - div#adfox-jqav-g-iorl-familyrambler-1  ->  div[id^="adfox-"]
    - div.yandex_rtb_R-A-128930-11           ->  div[class*="yandex_rtb_"]
    """
    sel = (sel or "").strip()
    if not sel:
        return sel
    # AdFox со случайной серединой: div#adfox-jqav-...
    if re.fullmatch(r"(div|section|aside)?#adfox-[a-z0-9_-]+", sel, re.I):
        tag = sel.split("#")[0] or "div"
        return f'{tag}[id^="adfox-"]'
    # Яндекс РСЯ: div.yandex_rtb_R-A-128930-11 или div.undefined.yandex_rtb_...
    if "yandex_rtb_" in sel.lower():
        return 'div[class*="yandex_rtb_"]'
    return sel


def is_safe_css_selector(sel: str, domain: str = "", allow_obfuscated: bool = False) -> bool:
    """Проверяет валидность и безопасность CSS-селектора перед сохранением в rules_cache.json."""
    sel = (sel or "").strip()
    if not sel or len(sel) > 160:
        return False
    if any(ch in sel for ch in ("{", "}", ";", "\n", "\r")):
        return False
    if " " in sel and not re.search(r"\s*[>+~]\s*", sel):
        return False
    if re.search(r"(?<!\\):[a-z-]+", sel) and not re.search(r":(nth-child|first-child|last-child|has|not)\b", sel):
        return False

    forbidden_exact = {
        "*", "html", "body", "div", "span", "a", "p", "img", "iframe",
        "section", "main", "header", "footer", "article", "aside", "nav", "button",
        "div#page", "#page", "div#app", "#app", "div#root", "#root", "div#main", "#main",
        "div#content", "#content", "div#wrapper", "#wrapper",
    }
    if sel.lower() in forbidden_exact:
        return False

    if PROTECTED_LAYOUT_RE.search(sel):
        return False

    # Запрет на 1st-party iframe с того же домена (например iframe[src*="technical.traders.com"] на technical.traders.com)
    m_ifr = re.match(r'^iframe\[src\*="([^"]+)"\]$', sel, re.I)
    if m_ifr and domain:
        src_part = m_ifr.group(1).lower()
        if extract_etld1(src_part) == extract_etld1(domain) and not re.search(r"(^|[.\-_/])(ad|ads|adfox|banner|rtb|promo)([.\-_/]|$)", src_part):
            return False

    # Не блокируем общие контейнеры и Tailwind-утилиты
    if re.fullmatch(
        r"(div|section|article)\.(feed|media-block|card|item|container|wrapper|row|col|sticky|fixed|relative|absolute|flex|grid|top-\d+|bottom-\d+|inset-\d+|w-full|h-full|bg-[a-z0-9-]+|z-\d+)(\.[a-z0-9_\\:-]+)?",
        sel,
        re.I,
    ):
        return False

    if not allow_obfuscated and is_obfuscated_selector(sel):
        return False

    return True


def extract_net_features(
    url: str,
    page_url: str = "",
    resource_type: str = "other",
) -> tuple[list[float], dict[str, Any]]:
    parsed = urlparse(url)
    page_parsed = urlparse(page_url) if page_url else None

    host = (parsed.hostname or "").lower()
    path = parsed.path or ""
    query = parsed.query or ""
    page_host = (page_parsed.hostname or "").lower() if page_parsed else ""

    req_etld = extract_etld1(host)
    page_etld = extract_etld1(page_host)
    is_third_party = 1.0 if (page_etld and req_etld and req_etld != page_etld) else 0.0

    rt = (resource_type or "other").lower()
    rt_id = float(RESOURCE_TYPES.get(rt, 10))

    params = parse_qs(query, keep_blank_values=True)
    num_params = len(params)
    tracking_params = sum(1 for k in params if TRACKING_PARAM_RE.search(k))
    tracking_ratio = tracking_params / max(num_params, 1)

    has_erid = 1.0 if any("erid" in k.lower() for k in params) or "erid=" in url.lower() else 0.0
    has_redirect_in_q = 1.0 if any(
        any("http" in v.lower() for v in vals) for vals in params.values()
    ) else 0.0

    host_parts = [p for p in host.split(".") if p]
    subdomain_count = max(0, len(host_parts) - 2)
    digit_ratio_host = sum(c.isdigit() for c in host) / max(len(host), 1)
    digit_ratio_path = sum(c.isdigit() for c in path) / max(len(path), 1)

    # Mail Liza loads mandatory JS chunks including promo, i18n and error-counter.
    # Only trust the mail client directories, not ad loaders on the same CDN.
    mail_module = (
        page_host == "mail.yandex.ru" and host == "yastatic.net"
        and rt in {"script", "xmlhttprequest"}
        and path.startswith(("/s3/liza/_/", "/s3/psf/mail-liza-react-client/"))
        and path.endswith(".js")
    )
    is_benign_asset = mail_module or bool(BENIGN_ASSET_RE.search(path))
    path_and_host = f"{host}{path}"
    ad_tokens = [] if is_benign_asset else AD_PATH_TOKEN_RE.findall(path_and_host)
    has_size = 1.0 if SIZE_IN_URL_RE.search(url) else 0.0
    has_1x1 = 1.0 if ("1x1" in url.lower() or "/pixel" in path.lower() or "blank.gif" in path.lower()) else 0.0
    has_jsonp = 1.0 if ("callback=" in query.lower() or "jsonp" in url.lower()) else 0.0
    is_ip = 1.0 if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host) else 0.0
    has_hyphen = 1.0 if "-" in host else 0.0
    path_depth = len([p for p in path.split("/") if p])

    vec = [
        is_third_party,
        rt_id,
        1.0 if rt == "script" else 0.0,
        1.0 if rt == "sub_frame" else 0.0,
        1.0 if rt in ("beacon", "ping") else 0.0,
        1.0 if rt in ("xmlhttprequest", "fetch") else 0.0,
        1.0 if rt in ("image", "imageset") else 0.0,
        float(min(len(url), 2000)),
        float(min(len(path), 500)),
        float(min(len(query), 1500)),
        float(min(num_params, 60)),
        float(min(tracking_params, 30)),
        float(tracking_ratio),
        float(min(subdomain_count, 8)),
        float(min(len(host), 100)),
        shannon_entropy(host),
        shannon_entropy(path),
        shannon_entropy(query[:250]),
        digit_ratio_host,
        digit_ratio_path,
        1.0 if ad_tokens else 0.0,
        float(min(len(ad_tokens), 10)),
        has_size,
        has_1x1,
        has_erid,
        has_jsonp,
        has_redirect_in_q,
        float(min(path_depth, 15)),
        is_ip,
        has_hyphen,
    ]

    meta = {
        "host": host,
        "page_host": page_host,
        "is_third_party": bool(is_third_party),
        "resource_type": rt,
        "ad_token_count": len(ad_tokens),
        "tracking_params": tracking_params,
        "has_erid": bool(has_erid),
        "is_benign_asset": is_benign_asset,
    }
    return vec, meta


def _is_iab_size(w: float, h: float) -> float:
    for iw, ih in IAB_SIZES:
        if abs(w - iw) <= 18 and abs(h - ih) <= 18:
            return 1.0
    return 0.0


def _obfuscated_class_score(class_str: str) -> float:
    """Оценивает долю обфусцированных/тарабарских классов элемента (включая Дзен без цифр)."""
    tokens = [
        t for t in re.split(r"\s+", (class_str or "").strip())
        if t and not t.startswith("ng-ff-") and not t.startswith("ng-btn-")
    ]
    if not tokens:
        return 0.0
    suspicious = sum(1 for tok in tokens[:10] if is_gibberish_css_token(tok))
    return min(1.0, suspicious / max(len(tokens[:10]), 1))


def extract_dom_features(item: dict[str, Any]) -> list[float]:
    w = max(0.0, float(item.get("width", 0)))
    h = max(0.0, float(item.get("height", 0)))
    area = w * h
    area_log = math.log1p(area)
    aspect = min(w / max(h, 1.0), 25.0)
    is_iab = _is_iab_size(w, h)

    pos = str(item.get("position", "")).lower()
    is_fixed = 1.0 if pos in ("fixed", "sticky") else 0.0
    z_raw = max(0.0, float(item.get("zIndex", 0) or 0))
    z_log = math.log1p(min(z_raw, 2_147_483_647))

    tag = str(item.get("tag", "")).lower()
    is_iframe = 1.0 if tag == "iframe" else 0.0
    has_iframe_child = 1.0 if item.get("hasIframeChild") else 0.0
    has_shadow = 1.0 if item.get("hasShadowRoot") else 0.0
    has_canvas = 1.0 if item.get("hasCanvas") else 0.0
    is_dynamic = 1.0 if item.get("isDynamic") else 0.0

    text_len = max(0.0, float(item.get("textLen", 0)))
    text_density = min(text_len / max(area / 1000.0, 1.0), 50.0)

    link_count = max(0.0, float(item.get("linkCount", 0)))
    ext_links = max(0.0, float(item.get("externalLinkCount", 0)))
    ext_ratio = ext_links / max(link_count, 1.0)

    has_ad_label = 1.0 if item.get("hasAdLabel") else 0.0
    has_close_btn = 1.0 if item.get("hasCloseButton") else 0.0
    has_ad_attr = 1.0 if item.get("hasAdAttr") else 0.0
    obf_score = _obfuscated_class_score(str(item.get("className", "")))

    depth = min(max(0.0, float(item.get("depth", 0))), 40.0)
    img_count = min(max(0.0, float(item.get("imgCount", 0))), 20.0)
    near_edge = 1.0 if item.get("isNearEdge") else 0.0
    vp_ratio = min(max(0.0, float(item.get("viewportRatio", 0.0))), 2.0)
    js_click_trap = 1.0 if item.get("hasJsClickTrap") else 0.0

    return [
        min(w, 2500.0), min(h, 2500.0), area_log, aspect, is_iab, is_fixed, z_log,
        is_iframe, has_iframe_child, has_shadow, has_canvas, is_dynamic,
        min(text_len, 5000.0), text_density, min(link_count, 50.0), min(ext_links, 50.0),
        ext_ratio, has_ad_label, has_close_btn, has_ad_attr, obf_score,
        depth, img_count, near_edge, vp_ratio, js_click_trap,
    ]
