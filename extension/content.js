/* NeuroGuard-FF Content Script v0.2: Anti-obfuscation + Layout Guard + Smart Picker */

(() => {
  if (window.__NEUROGUARD_LOADED__) return;
  window.__NEUROGUARD_LOADED__ = true;

  const DOMAIN = location.hostname.toLowerCase();
  const AD_LABEL_RE = /(^|[\s•·|.,:;()\[\]])(реклама|erid\s*[:=]?|спонсор|партн[её]рский материал|промо|sponsored|advertisement|promoted|adchoices|яндекс\.?директ)([\s•·|.,:;()\[\]]|$)/i;
  const AD_ATTR_RE = /(adslot|ad-unit|ad_unit|yandex_rtb|ya_rtb|gpt-ad|adfox|doubleclick|advert|banner|teaser|tizer|sponsor|promo-banner|erid|caesar-banner)/i;
  const PROTECTED_IDENT_RE = /(page_header|page_layout|page_body|layoutwrapper|asidecolumn|toppanel|top-?bar|navbar|nav-?bar|h-menu|main-?menu|site-?header|layout-container|layout-aside|asideblock|yurubf|totop|scroll-?top|ng-ff-|ng-btn-|avatar|footer|comments?|video-?player|nf-inner|ease-spring)/i;
  const PROTECTED_EXACT_IDS = new Set(["page", "app", "root", "wrapper", "content", "main", "layout", "container"]);
  const CLOSE_HINT_RE = /(закрыть|скрыть рекламу|close|dismiss|×|✕)/i;

  const HOMOGLYPHS = {
    a: "а", c: "с", e: "е", k: "к", m: "м", o: "о", p: "р", t: "т", x: "х", y: "у",
    A: "А", B: "В", C: "С", E: "Е", H: "Н", K: "К", M: "М", O: "О", P: "Р", T: "Т", X: "Х",
  };

  const IAB_SIZES = [
    [728, 90], [300, 250], [336, 280], [300, 600], [160, 600],
    [970, 250], [970, 90], [320, 50], [320, 100], [468, 60],
    [240, 400], [250, 250], [1000, 90], [1000, 120],
  ];

  let currentMode = "highlight"; // "observe" | "highlight" | "block"
  let uidCounter = 1;
  const evaluatedNodes = new WeakSet();
  const manuallyHidden = new WeakSet();
  const saving = new WeakSet();
  const uidToElement = new Map();
  const uidToCandidate = new Map();
  const flaggedElements = new Map(); // uid -> { el, action, prob, source }
  let appliedCssSelectors = [];
  let pickerActive = false;
  let pickerHoverEl = null;

  const styleEl = document.createElement("style");
  styleEl.id = "ng-ff-styles";
  styleEl.textContent = `
    .ng-ff-hidden {
      display: none !important;
    }
    .ng-ff-highlight-block {
      outline: 3px dashed #ff3b30 !important;
      outline-offset: -2px !important;
      position: relative !important;
    }
    .ng-ff-highlight-gray {
      outline: 2px dotted #ff9500 !important;
      outline-offset: -2px !important;
      position: relative !important;
    }
    .ng-ff-badge {
      position: absolute !important;
      top: 2px !important;
      left: 2px !important;
      z-index: 2147483646 !important;
      background: rgba(20, 20, 24, 0.92) !important;
      color: #fff !important;
      font: 11px/1.3 -apple-system, BlinkMacSystemFont, "Segoe UI", sans-serif !important;
      padding: 3px 6px !important;
      border-radius: 4px !important;
      border: 1px solid #ff3b30 !important;
      display: inline-flex !important;
      gap: 6px !important;
      align-items: center !important;
      pointer-events: auto !important;
      box-shadow: 0 2px 6px rgba(0,0,0,0.4) !important;
    }
    .ng-ff-badge.gray {
      border-color: #ff9500 !important;
    }
    .ng-ff-badge button {
      background: #2e7d32 !important;
      color: #fff !important;
      border: none !important;
      border-radius: 3px !important;
      padding: 1px 5px !important;
      font-size: 10px !important;
      cursor: pointer !important;
    }
    .ng-ff-badge button.ng-btn-hide {
      background: #c62828 !important;
    }
    .ng-ff-picker-hover {
      outline: 3px solid #ff9800 !important;
      background: rgba(255, 152, 0, 0.16) !important;
      cursor: crosshair !important;
    }
    #ng-ff-picker-banner {
      position: fixed !important;
      top: 10px !important;
      left: 50% !important;
      transform: translateX(-50%) !important;
      z-index: 2147483647 !important;
      background: #1a1a24 !important;
      color: #fff !important;
      border: 2px solid #ff9800 !important;
      padding: 8px 14px !important;
      border-radius: 8px !important;
      font: 12px/1.4 sans-serif !important;
      box-shadow: 0 4px 18px rgba(0,0,0,0.5) !important;
      pointer-events: none !important;
    }
  `;
  (document.head || document.documentElement).appendChild(styleEl);

  function normalizeTextForAdCheck(raw) {
    // Снимаем невидимые символы (\u200b, \u200c, \u200d, \u00ad, \ufeff) и гомоглифы латиницы
    const noZw = (raw || "").replace(/[\u200B-\u200D\uFEFF\u00AD]/g, "");
    const cyr = noZw.replace(/[a-zA-Z]/g, (ch) => HOMOGLYPHS[ch] || ch);
    return `${noZw} ${cyr}`;
  }

  function isOwnUiElement(el) {
    if (!el || el.nodeType !== 1) return true;
    if (el.id && el.id.startsWith("ng-ff-")) return true;
    if (el.closest && (el.closest(".ng-ff-badge") || el.closest("#ng-ff-picker-banner"))) return true;
    return false;
  }

  function getCleanClassName(el) {
    if (!el || typeof el.className !== "string") return "";
    return el.className
      .split(/\s+/)
      .filter((c) => c && !c.startsWith("ng-ff-") && !c.startsWith("ng-btn-"))
      .join(" ");
  }

  function getCleanTextAndHtml(el) {
    // v0.3: вырезаем бейджи, <script>, <style>, <noscript>, <svg> ДО чтения textContent!
    try {
      const clone = el.cloneNode(true);
      clone.querySelectorAll(".ng-ff-badge, script, style, noscript, template").forEach((n) => n.remove());
      clone.classList?.remove("ng-ff-hidden", "ng-ff-highlight-block", "ng-ff-highlight-gray", "ng-ff-picker-hover");
      const text = (clone.textContent || "").replace(/\s+/g, " ").trim();
      const html = (clone.outerHTML || "")
        .replace(/<input[^>]*>/gi, "<input/>")
        .slice(0, 460);
      return { text, html };
    } catch (_) {
      return { text: (el.innerText || "").trim(), html: "" };
    }
  }

  function isIabApprox(w, h) {
    return IAB_SIZES.some(([iw, ih]) => Math.abs(w - iw) <= 22 && Math.abs(h - ih) <= 22);
  }

  function getDepth(el) {
    let d = 0;
    let cur = el;
    while (cur && cur.parentElement && d < 40) {
      cur = cur.parentElement;
      d += 1;
    }
    return d;
  }

  function buildSafeSelector(el) {
    if (!el || el.nodeType !== 1 || isOwnUiElement(el)) return "";
    const tag = el.tagName.toLowerCase();
    if (el.id && /^[a-zA-Z][\w-]{2,60}$/.test(el.id) && !/\d{5,}/.test(el.id) && !el.id.startsWith("ng-ff-")) {
      if (/^adfox-/i.test(el.id)) {
        return `${tag}[id^="adfox-"]`;
      }
      return `${tag}#${CSS.escape(el.id)}`;
    }
    if (typeof el.className === "string" && /yandex_rtb_/i.test(el.className)) {
      return `${tag}[class*="yandex_rtb_"]`;
    }
    for (const attr of Array.from(el.attributes || [])) {
      if (attr.name.startsWith("data-") && attr.value && attr.value.length <= 50) {
        if (/ad|rtb|slot|banner|promo|widget|testid|block|module/i.test(attr.name + attr.value)) {
          return `${tag}[${attr.name}="${attr.value.replace(/"/g, '\\"')}"]`;
        }
      }
    }
    const classes = Array.from(el.classList || [])
      .filter((c) => c && !c.startsWith("ng-ff-") && !c.startsWith("ng-btn-") && c.length <= 45)
      .slice(0, 2);
    if (classes.length > 0) {
      return `${tag}.${classes.map((c) => CSS.escape(c)).join(".")}`;
    }
    if (tag === "iframe" && el.src) {
      try {
        const host = new URL(el.src).hostname;
        if (host) return `iframe[src*="${host}"]`;
      } catch (_) {}
    }
    return "";
  }

  function isExternalHref(href) {
    if (!href || !href.startsWith("http")) return false;
    try {
      const h = new URL(href).hostname.toLowerCase();
      return h !== DOMAIN && !h.endsWith("." + DOMAIN);
    } catch (_) {
      return false;
    }
  }

  function extractCandidate(el, isDynamic) {
    if (isOwnUiElement(el)) return null;
    const rect = el.getBoundingClientRect();
    const w = rect.width;
    const h = rect.height;
    if (w < 40 || h < 25) return null;

    const cs = window.getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden" || parseFloat(cs.opacity) === 0) {
      return null;
    }

    const { text, html } = getCleanTextAndHtml(el);
    const cleanClass = getCleanClassName(el);

    const links = Array.from(el.querySelectorAll("a[href]"));
    if (el.tagName === "A" && el.href) links.push(el);
    let extLinks = 0;
    let sampleHref = "";
    for (const a of links.slice(0, 30)) {
      const href = a.href || "";
      if (isExternalHref(href)) {
        extLinks += 1;
        if (!sampleHref) sampleHref = href;
      }
    }

    const attrsJoined = `${el.id || ""} ${cleanClass} ${Array.from(el.attributes || [])
      .map((a) => `${a.name}=${a.value}`)
      .join(" ")}`.slice(0, 500);

    const normText = normalizeTextForAdCheck(text.slice(0, 450));
    const markedBanner = hasBannerDisclosure(el, rect);
    const hasAdLabel = AD_LABEL_RE.test(normText) || markedBanner || /erid=/i.test(sampleHref);
    const hasAdAttr = AD_ATTR_RE.test(attrsJoined);
    const hasIframeChild = Boolean(el.querySelector("iframe"));
    const hasCanvas = Boolean(el.querySelector("canvas"));
    const hasShadowRoot = Boolean(el.shadowRoot);
    const hasCloseButton = Boolean(
      Array.from(el.querySelectorAll("button, [role='button'], span, div")).some((b) =>
        !isOwnUiElement(b) &&
        CLOSE_HINT_RE.test((b.getAttribute("aria-label") || b.title || b.textContent || "").trim().slice(0, 40))
      )
    );
    const hasJsClickTrap = Boolean(
      el.getAttribute("onclick") ||
        (cs.cursor === "pointer" && links.length === 0 && (el.querySelector("img") || hasCanvas))
    );

    const zIndex = Number.isFinite(parseInt(cs.zIndex, 10)) ? parseInt(cs.zIndex, 10) : 0;
    const vpArea = Math.max(window.innerWidth * window.innerHeight, 1);
    const isNearEdge =
      rect.top <= 40 ||
      window.innerHeight - rect.bottom <= 40 ||
      rect.left <= 20 ||
      window.innerWidth - rect.right <= 20;

    const uid = el.dataset.ngUid || `ng_${uidCounter++}`;
    el.dataset.ngUid = uid;
    uidToElement.set(uid, el);

    const candidate = {
      uid,
      tag: el.tagName.toLowerCase(),
      id: el.id || "",
      className: cleanClass,
      selector: buildSafeSelector(el),
      width: Math.round(w),
      height: Math.round(h),
      position: cs.position || "static",
      zIndex,
      hasIframeChild,
      hasShadowRoot,
      hasCanvas,
      isDynamic: Boolean(isDynamic),
      textLen: text.length,
      linkCount: links.length,
      externalLinkCount: extLinks,
      hasAdLabel,
      markedBanner,
      hasCloseButton,
      hasAdAttr,
      depth: getDepth(el),
      imgCount: el.querySelectorAll("img").length,
      isNearEdge,
      viewportRatio: Math.min(2, (w * h) / vpArea),
      hasJsClickTrap,
      sampleHref: sampleHref.slice(0, 180),
      textSnippet: text.slice(0, 220),
      htmlSnippet: html,
    };

    uidToCandidate.set(uid, candidate);
    return candidate;
  }

  function hasBannerDisclosure(el, rect) {
    // В соседних span текст может склеиться: «example.comРеклама12+».
    const strip = rect.width >= 460 && rect.height >= 50 && rect.height <= 160 && rect.width >= 4 * rect.height;
    const side = rect.width >= 150 && rect.width <= 360 && rect.height >= 180 && rect.height <= 650;
    if (!(strip || side) || (el.innerText || "").length > 450) return false;
    // Yandex Mail also uses a standalone «реклама» label on a linked image strip.
    const plainLabel = DOMAIN === "mail.yandex.ru" && strip && rect.height <= 125 &&
      el.querySelector("img") && el.querySelector("a[href]") && !el.querySelector("[role=toolbar]");
    const label = plainLabel ? /^реклама(?:\s*(?:0|6|12|16|18)\s*\+)?$/i : /^реклама\s*(?:0|6|12|16|18)\s*\+$/i;
    const matches = text => label.test((text || "").replace(/[\u200B-\u200D\uFEFF\u00AD]/g, "").trim());
    if (!/реклама/i.test(normalizeTextForAdCheck(`${el.innerText} ${el.getAttribute('aria-label') || ''}`))) return false;
    if (el.closest('form,[contenteditable=true],[role=row],[role=listitem]') ||
        el.querySelector('input,textarea,nav,main,[role=row],[role=checkbox],.ng-ff-badge')) return false;
    if (matches(el.getAttribute("aria-label"))) return true;
    for (const node of el.querySelectorAll('span,small,div,b,label,[aria-label]')) {
      if (node.getClientRects().length && (matches(node.innerText) || matches(node.getAttribute('aria-label')))) return true;
    }
    return false;
  }

  function isAppFrame(el) {
    if (el.localName !== "iframe") return false;
    const r = el.getBoundingClientRect();
    return (r.width >= innerWidth * 0.65 && r.height >= innerHeight * 0.6) ||
      (r.width >= 1000 && r.height >= 650);
  }

  // Быстрый предфильтр v0.3: жёсткий лимит высоты <= 1050px + защита каркаса и 1st-party iframe
  function isCandidateWorthChecking(el) {
    if (isOwnUiElement(el)) return false;
    const tag = el.tagName.toLowerCase();
    if (["html", "body", "head", "script", "style", "meta", "link", "svg", "path", "nav", "main", "header", "footer", "form"].includes(tag)) {
      return false;
    }

    if (el.closest('[role=row],[contenteditable=true]')) return false;
    if (el.id && PROTECTED_EXACT_IDS.has(el.id.trim().toLowerCase())) return false;
    const cleanClass = getCleanClassName(el);
    const ident = `${el.id || ""} ${cleanClass}`;
    if (PROTECTED_IDENT_RE.test(ident)) return false;

    const rect = el.getBoundingClientRect();
    if (rect.width < 60 || rect.height < 35) return false;
    // Ни один баннер не бывает выше 1050px — отсекаем #page, #page_layout и длинные колонки
    if (rect.height > 1050 || isAppFrame(el)) return false;
    if (tag === "a" && !hasBannerDisclosure(el, rect)) return false;
    if (rect.width > window.innerWidth * 0.94 && rect.height > window.innerHeight * 0.78) return false;

    const cs = window.getComputedStyle(el);
    if (cs.display === "none" || cs.visibility === "hidden") return false;

    const isFixed = cs.position === "fixed" || cs.position === "sticky";
    const iab = isIabApprox(rect.width, rect.height);
    const hasAdAttr = AD_ATTR_RE.test(ident);

    // Если блок уже содержит слишком много текста — это статья/лента, а не баннер
    const rawText = (el.innerText || "").trim();
    if (rawText.length > 1200) return false;
    const normText = normalizeTextForAdCheck(rawText.slice(0, 350));
    const hasLabel = rawText.length <= 850 && (AD_LABEL_RE.test(normText) || hasBannerDisclosure(el, rect));

    // Защита верхних шапок (широкая тонкая фиксированная полоса вверху без явной рекламы)
    if (rect.top <= 16 && rect.width >= window.innerWidth * 0.72 && rect.height <= 92 && !hasLabel && !hasAdAttr) {
      return false;
    }
    // Защита результатов поиска Google/Bing без явной рекламной метки
    if (/(^|\.)(google|bing|duckduckgo)\./i.test(DOMAIN) && !hasLabel && !hasAdAttr) {
      return false;
    }

    if (tag === "iframe") {
      // Игнорируем 1st-party iframe с того же домена без рекламных атрибутов
      if (el.src && !isExternalHref(el.src) && !hasAdAttr) return false;
      return true;
    }
    if (tag === "ins") return true;
    if (hasAdAttr || hasLabel) return true;
    if (iab && (el.querySelector("iframe, img, canvas") || el.shadowRoot)) return true;
    if (isFixed && rect.height >= 75 && rect.height <= 320 && rect.width <= 1050 && parseInt(cs.zIndex, 10) >= 80) {
      return true;
    }
    return false;
  }

  // Count each hidden node once, even when rules and model verdicts overlap.
  const countedHidden = new WeakSet();
  const pendingHidden = new Set();
  function checkHidden(el) {
    if (countedHidden.has(el) || pendingHidden.has(el)) return;
    pendingHidden.add(el);
    if (pendingHidden.size !== 1) return;
    queueMicrotask(() => {
      let count = 0;
      for (const node of pendingHidden) {
        if (node.isConnected && getComputedStyle(node).display === "none") {
          countedHidden.add(node);
          count++;
        }
      }
      pendingHidden.clear();
      if (count) browser.runtime.sendMessage({ type: "DOM_HIDDEN", count }).catch(() => {});
    });
  }

  function clearVisualsOnElement(el) {
    el.classList.remove("ng-ff-hidden", "ng-ff-highlight-block", "ng-ff-highlight-gray");
    const oldBadge = el.querySelector(":scope > .ng-ff-badge");
    if (oldBadge) oldBadge.remove();
  }

  function applyVisualForElement(uid, el, action, prob, source = "LGBM") {
    if (manuallyHidden.has(el)) return;
    if (!el || !el.isConnected || isOwnUiElement(el) || isAppFrame(el)) return;
    clearVisualsOnElement(el);
    flaggedElements.set(uid, { el, action, prob, source });

    if (currentMode === "observe") return;

    if (currentMode === "block") {
      if (action === "block") {
        el.classList.add("ng-ff-hidden");
        checkHidden(el);
      }
      return;
    }

    if (action === "block" || action === "gray") {
      el.classList.add(action === "block" ? "ng-ff-highlight-block" : "ng-ff-highlight-gray");
      if (el.tagName.toLowerCase() !== "iframe") {
        const badge = document.createElement("div");
        badge.className = `ng-ff-badge ${action === "gray" ? "gray" : ""}`;
        const pct = Math.round((prob || 0) * 100);
        badge.innerHTML = source === "LABEL" ? "<span>NG · Маркировка рекламы</span>" : `<span>NG ${source} ${action === "block" ? "AD" : "?"} ${pct}%</span>`;

        const btnFp = document.createElement("button");
        btnFp.textContent = "Не реклама";
        btnFp.title = "Убрать подсветку и обучить LightGBM (False Positive)";
        btnFp.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          ev.preventDefault();
          clearVisualsOnElement(el);
          flaggedElements.delete(uid);
          const cand = uidToCandidate.get(uid);
          await browser.runtime.sendMessage({
            type: "SEND_FEEDBACK",
            payload: {
              kind: "dom",
              label: 0,
              domain: DOMAIN,
              selector: cand?.selector || buildSafeSelector(el),
              candidate: cand || extractCandidate(el, false),
            },
          });
        });

        const btnHide = document.createElement("button");
        btnHide.className = "ng-btn-hide";
        btnHide.textContent = "Скрыть";
        btnHide.title = "Подтвердить рекламу и скрыть (True Positive)";
        btnHide.addEventListener("click", async (ev) => {
          ev.stopPropagation();
          ev.preventDefault();
          clearVisualsOnElement(el);
          manuallyHidden.add(el);
          el.classList.add("ng-ff-hidden");
          checkHidden(el);
          const cand = uidToCandidate.get(uid);
          await browser.runtime.sendMessage({
            type: "SEND_FEEDBACK",
            payload: {
              kind: "dom",
              label: 1,
              domain: DOMAIN,
              selector: cand?.selector || buildSafeSelector(el),
              candidate: cand || extractCandidate(el, false),
            },
          });
        });

        badge.appendChild(btnFp);
        badge.appendChild(btnHide);
        el.appendChild(badge);
      }
    }
  }

  const rulesStyleEl = document.createElement("style");
  rulesStyleEl.id = "ng-ff-cached-rules";
  (document.head || document.documentElement).appendChild(rulesStyleEl);

  let hiddenSelector = "";
  function checkCssMatches(root) {
    if (!hiddenSelector) return;
    if (root.matches?.(hiddenSelector)) checkHidden(root);
    root.querySelectorAll(hiddenSelector).forEach(checkHidden);
  }

  function applyCachedRules(selectors) {
    const css = [];
    if (currentMode === "block" && document.getElementById("ng-ff-mail-slots")) {
      css.push('[data-promo-id="right-column-noads"]', '.advert-column.advert-column_native-scroll');
    }
    appliedCssSelectors = (selectors || []).filter((s) => s && !PROTECTED_IDENT_RE.test(s));
    // В боевом режиме впрыскиваем единый CSS-лист — мгновенно скрывает даже подгружаемые при скролле ленты блоки без мелькания!
    if (currentMode === "block" && appliedCssSelectors.length > 0) {
      const validSels = [];
      for (const sel of appliedCssSelectors) {
        try {
          document.querySelector(sel);
          // Размер iframe проверяем перед скрытием, а не безусловным CSS.
          validSels.push(`:is(${sel}):not(iframe)`);
        } catch (_) {}
      }
      rulesStyleEl.textContent = validSels.length ? `${validSels.join(",\n")} { display: none !important; }` : "";
      css.push(...validSels);
    } else {
      rulesStyleEl.textContent = "";
    }

    hiddenSelector = css.join(",");
    checkCssMatches(document);
    for (const sel of appliedCssSelectors) {
      try {
        document.querySelectorAll(sel).forEach((el) => {
          if (isOwnUiElement(el)) return;
          const uid = el.dataset.ngUid || `ng_${uidCounter++}`;
          el.dataset.ngUid = uid;
          uidToElement.set(uid, el);
          applyVisualForElement(uid, el, "block", 0.99, "RULE");
        });
      } catch (_) {}
    }
  }

  function reapplyAllModes() {
    for (const [uid, info] of flaggedElements.entries()) {
      applyVisualForElement(uid, info.el, info.action, info.prob, info.source);
    }
    applyCachedRules(appliedCssSelectors);
  }

  async function scanNodes(rootNodes, isDynamic = false, parents = [], rescan = false) {
    const candidates = [];
    const seen = new Set();

    const roots = [...parents, ...rootNodes];
    for (const [index, root] of roots.entries()) {
      if (candidates.length >= 35) break;
      if (!root || root.nodeType !== 1 || isOwnUiElement(root)) continue;
      const list = [root];
      if (index >= parents.length) list.push(...root.querySelectorAll("iframe, ins, aside, div, section, article, a[href]"));
      for (const el of list) {
        if (candidates.length >= 35) {
          if (!rescan) break;
          if (!await scoreBatch(candidates.splice(0))) return false;
        }
        if ((!rescan && evaluatedNodes.has(el)) || seen.has(el) || manuallyHidden.has(el)) continue;
        if (!isCandidateWorthChecking(el)) continue;
        seen.add(el);
        evaluatedNodes.add(el);
        const cand = extractCandidate(el, isDynamic);
        if (cand) candidates.push(cand);
      }
    }

    return !candidates.length || scoreBatch(candidates);
  }

  async function scoreBatch(candidates) {
    const resp = await browser.runtime.sendMessage({
      type: "SCORE_DOM",
      domain: DOMAIN,
      page_url: location.href,
      candidates,
    });

    if (!resp || !resp.ok) return false;
    currentMode = resp.mode || currentMode;

    if (resp.data?.rules) {
      applyCachedRules(resp.data.rules);
    }

    for (const r of resp.data?.results || []) {
      if (r.action === "block" || r.action === "gray") {
        const el = uidToElement.get(r.uid);
        if (el) {
          applyVisualForElement(r.uid, el, r.action, r.prob, r.source || "LGBM");
        }
      }
    }
    return true;
  }

  // Умный Element Picker v0.2: автоподъём от <img>/<span> + колёсико мыши (вверх = родитель, вниз = ребёнок)
  let pickerHistory = [];

  function updatePickerBanner(el) {
    if (window !== window.top) {
      const text = el ? `Внутри фрейма: ${buildSafeSelector(el) || el.localName} (${el.clientWidth}×${el.clientHeight}) | Клик: скрыть | Esc: отмена` : "";
      browser.runtime.sendMessage({ type: "PICKER_LABEL", text }).catch(() => {});
      return;
    }
    const banner = document.getElementById("ng-ff-picker-banner");
    if (!banner) return;
    if (!el) {
      banner.textContent = "NeuroGuard Picker: наведите на рекламу (Колёсико — шире/уже, Клик — скрыть, ESC — отмена)";
      return;
    }
    const r = el.getBoundingClientRect();
    const sel = buildSafeSelector(el) || el.tagName.toLowerCase();
    banner.textContent = `Picker: ${sel} (${Math.round(r.width)}x${Math.round(r.height)}) | Колёсико: родитель/ребёнок | Клик: скрыть | ESC: отмена`;
  }

  function highlightPickerTarget(el) {
    if (el === pickerHoverEl) return;
    if (pickerHoverEl && pickerHoverEl !== el) {
      pickerHoverEl.classList.remove("ng-ff-picker-hover");
    }
    pickerHoverEl = el;
    if (pickerHoverEl) {
      pickerHoverEl.classList.add("ng-ff-picker-hover");
    }
    updatePickerBanner(pickerHoverEl);
  }

  function climbToCardContainer(el) {
    let cur = el;
    for (let i = 0; i < 4; i++) {
      if (!cur || !cur.parentElement || cur.parentElement === document.body) break;
      const tag = cur.tagName.toLowerCase();
      // Если кликнули по голой картинке/тексту/ссылке, поднимаемся к контейнеру карточки
      if (["img", "span", "p", "a", "svg", "path", "picture", "source", "b", "strong"].includes(tag)) {
        const pr = cur.parentElement.getBoundingClientRect();
        if (pr.width < window.innerWidth * 0.85 && pr.height < window.innerHeight * 0.8) {
          cur = cur.parentElement;
          continue;
        }
      }
      break;
    }
    return cur;
  }

  function stopPicker(notify = true) {
    if (!pickerActive) return;
    pickerActive = false;
    if (notify) browser.runtime.sendMessage({ type: "PICKER_DONE" }).catch(() => {});
    pickerHistory = [];
    if (pickerHoverEl) {
      pickerHoverEl.classList.remove("ng-ff-picker-hover");
      pickerHoverEl = null;
    }
    const banner = document.getElementById("ng-ff-picker-banner");
    if (banner) banner.remove();
    document.removeEventListener("mousemove", onPickerMove, true);
    document.removeEventListener("wheel", onPickerWheel, { capture: true });
    document.removeEventListener("click", onPickerClick, true);
    document.removeEventListener("keydown", onPickerKey, true);
  }

  function canPick(el) {
    if (isOwnUiElement(el) || el.matches("html,body,main,nav,header,footer,form") ||
        PROTECTED_EXACT_IDS.has(el.id.toLowerCase()) || isAppFrame(el)) return false;
    const r = el.getBoundingClientRect();
    return !(r.width >= innerWidth * 0.8 && r.height >= innerHeight * 0.7);
  }

  function onPickerMove(ev) {
    if (!pickerActive) return;
    const target = ev.target;
    if (!target || isOwnUiElement(target)) return;
    if (pickerHistory.length && pickerHoverEl?.contains(target)) return;
    pickerHistory = [];
    const card = climbToCardContainer(target);
    highlightPickerTarget(canPick(card) ? card : null);
  }

  function onPickerWheel(ev) {
    if (!pickerActive || !pickerHoverEl) return;
    ev.preventDefault();
    ev.stopPropagation();
    if (ev.deltaY < 0) {
      // Вверх — расширить до родителя
      const p = pickerHoverEl.parentElement;
      if (p && canPick(p)) {
        pickerHistory.push(pickerHoverEl);
        highlightPickerTarget(p);
      }
    } else if (ev.deltaY > 0 && pickerHistory.length > 0) {
      // Вниз — сузить обратно
      highlightPickerTarget(pickerHistory.pop());
    }
  }

  async function onPickerClick(ev) {
    if (!pickerActive) return;
    ev.preventDefault();
    ev.stopPropagation();
    const target = pickerHoverEl?.contains(ev.target) ? pickerHoverEl : climbToCardContainer(ev.target);
    if (!canPick(target)) return;
    stopPicker();
    await saveAd(target);
  }

  function notify(text) {
    document.getElementById("ng-ff-notice")?.remove();
    const box = document.createElement("div");
    box.id = "ng-ff-notice";
    box.setAttribute("role", "status");
    box.style.cssText = "all:initial;position:fixed;right:12px;bottom:14px;z-index:2147483647;max-width:min(340px,80vw);padding:10px 14px;border-radius:9px;background:#172332;color:white;font:14px/1.4 system-ui;pointer-events:none;box-shadow:0 3px 16px #0005";
    box.textContent = text;
    document.documentElement.appendChild(box);
    setTimeout(() => box.remove(), 3000);
  }

  async function saveAd(target) {
    if (!target?.isConnected || !canPick(target)) {
      notify("Не удалось выбрать блок. Попробуйте «Выбрать пропущенную рекламу».");
      return;
    }
    if (saving.has(target) || manuallyHidden.has(target)) return;

    const cand = extractCandidate(target, false) || {
      uid: `pick_${Date.now()}`,
      tag: target.tagName.toLowerCase(),
      selector: buildSafeSelector(target),
      width: target.getBoundingClientRect().width,
      height: target.getBoundingClientRect().height,
    };

    // A generic selector shared by unrelated cards must not hide the entire feed.
    let selector = cand.selector;
    try {
      if (selector && document.querySelectorAll(selector).length > 1 && !AD_ATTR_RE.test(selector)) selector = "";
    } catch (_) { selector = ""; }
    saving.add(target);
    const result = await browser.runtime.sendMessage({
      type: "SEND_FEEDBACK",
      payload: {
        kind: "dom",
        label: 1,
        domain: DOMAIN,
        selector,
        candidate: cand,
      },
    }).catch(() => null);
    saving.delete(target);
    if (!result?.ok) {
      notify("Пример не сохранён. Проверьте подключение к движку.");
      return;
    }
    manuallyHidden.add(target);
    flaggedElements.delete(cand.uid);
    clearVisualsOnElement(target);
    target.classList.add("ng-ff-hidden");
    checkHidden(target);
    notify(`Скрыто и добавлено в обучение · На странице: ${result.data.marked}`);
  }

  function onPickerKey(ev) {
    if (ev.key === "Escape") stopPicker();
  }

  function startPicker() {
    if (pickerActive) return;
    pickerActive = true;
    pickerHistory = [];
    if (window === window.top) {
      const banner = document.createElement("div");
      banner.id = "ng-ff-picker-banner";
      document.body.appendChild(banner);
      updatePickerBanner(null);
    }
    document.addEventListener("mousemove", onPickerMove, true);
    document.addEventListener("wheel", onPickerWheel, { capture: true, passive: false });
    document.addEventListener("click", onPickerClick, true);
    document.addEventListener("keydown", onPickerKey, true);
  }

  browser.runtime.onMessage.addListener(async (msg) => {
    if (msg.type === "STOP_PICKER") {
      stopPicker(false);
      return { ok: true };
    }
    if (msg.type === "PICKER_LABEL" && pickerActive) {
      const banner = document.getElementById("ng-ff-picker-banner");
      if (banner && msg.text) banner.textContent = msg.text;
      else updatePickerBanner(null);
      return { ok: true };
    }
    if (msg.type === "TRAIN_TARGET") {
      const target = browser.menus.getTargetElement(msg.targetId);
      const card = target && climbToCardContainer(target);
      await saveAd(card && canPick(card) ? card : target);
      return { ok: true };
    }
    if (msg.type === "RESCAN_MODEL") {
      const rules = await browser.runtime.sendMessage({ type: "GET_RULES", domain: DOMAIN });
      if (rules?.ok) applyCachedRules(rules.data.css_selectors);
      const ok = await scanNodes([document.body], false, [], true);
      return { ok: Boolean(ok && rules?.ok) };
    }
    if (msg.type === "MODE_CHANGED") {
      currentMode = msg.mode;
      reapplyAllModes();
      return { ok: true };
    }
    if (msg.type === "START_PICKER") {
      startPicker();
      return { ok: true };
    }
    return null;
  });

  async function init() {
    const st = await browser.runtime.sendMessage({ type: "GET_STATE" });
    if (st?.mode) currentMode = st.mode;

    const rulesResp = await browser.runtime.sendMessage({ type: "GET_RULES", domain: DOMAIN });
    applyCachedRules(rulesResp?.data?.css_selectors || []);

    const pendingRoots = new Set();
    const pendingParents = new Set();
    let timer = null;
    const observer = new MutationObserver((mutations) => {
      for (const m of mutations) {
        if (isOwnUiElement(m.target)) continue;
        for (const node of m.addedNodes) {
          if (node.nodeType === 3 || (node.nodeType === 1 && !isOwnUiElement(node))) {
            const card = m.target.closest("div,aside,section,article,ins,a");
            if (card && !evaluatedNodes.has(card)) pendingParents.add(card);
          }
          if (node.nodeType === 1 && !isOwnUiElement(node)) {
            pendingRoots.add(node);
          }
        }
      }
      if ((pendingRoots.size || pendingParents.size) && !timer) {
        timer = setTimeout(() => {
          const roots = Array.from(pendingRoots);
          const parents = Array.from(pendingParents).filter(el => !pendingRoots.has(el));
          pendingParents.clear();
          pendingRoots.clear();
          timer = null;
          roots.forEach(checkCssMatches);
          scanNodes(roots, true, parents);
        }, /(^|\.)mail\.ru$/.test(DOMAIN) || DOMAIN === "mail.yandex.ru" ? 40 : 350);
      }
    });

    if (document.body) {
      observer.observe(document.body, { childList: true, subtree: true });
      await scanNodes([document.body], false);
    }
  }

  init();
})();
