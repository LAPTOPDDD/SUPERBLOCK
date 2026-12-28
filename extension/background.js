const NET_TIMEOUT_MS = 55; // Никогда не тормозим загрузку страниц

let state = {
  mode: "highlight", // "observe" | "highlight" | "block"
  engineOnline: false,
};

// Кэш сетевых вердиктов: signature -> { action, prob, ts }
const netCache = new Map();
const MAX_CACHE = 4000;

// Статистика по вкладкам: tabId -> { netBlocked, netGray, domBlocked, domGray, items: [] }
const tabStats = new Map();

browser.menus.create({
  id: "train-ad",
  title: "Скрыть и добавить в обучение LightGBM",
  contexts: ["page", "frame", "image", "link", "selection", "video", "audio"],
  documentUrlPatterns: ["http://*/*", "https://*/*"],
});
browser.menus.onClicked.addListener(async (info, tab) => {
  if (info.menuItemId !== "train-ad" || !tab) return;
  try {
    await browser.tabs.sendMessage(tab.id, {
      type: "TRAIN_TARGET", targetId: info.targetElementId,
    }, { frameId: info.frameId ?? 0 });
  } catch (_) {
    browser.browserAction.setBadgeText({ tabId: tab.id, text: "!" });
    browser.browserAction.setTitle({ tabId: tab.id, title: "Не удалось выбрать элемент. Обновите страницу." });
  }
});

function getTabStat(tabId) {
  if (!tabStats.has(tabId)) {
    tabStats.set(tabId, {
      checked: 0,
      marked: 0,
      detected: 0,
      netBlocked: 0,
      netGray: 0,
      domBlocked: 0,
      domGray: 0,
      items: [],
    });
  }
  return tabStats.get(tabId);
}

function pushTabItem(tabId, item) {
  const st = getTabStat(tabId);
  st.items.unshift({ ts: Date.now(), ...item });
  if (st.items.length > 40) st.items.pop();
  updateBadge(tabId);
}

function updateBadge(tabId) {
  if (tabId < 0) return;
  const st = getTabStat(tabId);
  const total = st.netBlocked + st.domBlocked;
  const enabled = state.mode === "block";
  const text = enabled ? String(total) : "OFF";
  const color = enabled ? "#187552" : "#546e7a";
  try {
    browser.browserAction.setBadgeText({ tabId, text });
    browser.browserAction.setBadgeBackgroundColor({ tabId, color });
    browser.browserAction.setTitle({ tabId, title: `NeuroGuard-FF • Автоблокировка ${enabled ? 'включена' : 'выключена'} • За загрузку: ${total}` });
  } catch (_) {}
}

// Загрузка настроек
browser.storage.local.get(["mode"]).then((saved) => {
  if (saved.mode) state.mode = saved.mode;
  browser.tabs.query({}).then(tabs => tabs.forEach(t => updateBadge(t.id)));
});

function extractHost(url) {
  try {
    return new URL(url).hostname.toLowerCase();
  } catch (_) {
    return "";
  }
}

function etld1(host) {
  const parts = host.split(".").filter(Boolean);
  if (parts.length <= 2) return host;
  if (["co", "com", "org", "net", "gov", "edu"].includes(parts[parts.length - 2]) && parts.length >= 3) {
    return parts.slice(-3).join(".");
  }
  return parts.slice(-2).join(".");
}

// Сетевой перехватчик Firefox (поддерживает async Promise в MV2!)
browser.webRequest.onBeforeRequest.addListener(
  async (details) => {
    const url = details.url || "";
    if (!url.startsWith("http://") && !url.startsWith("https://")) return {};
    if (url.startsWith("http://127.0.0.1:") || url.startsWith("http://localhost:")) {
      return {};
    }

    const rtype = details.type || "other";
    // Не трогаем основной документ, стили и шрифты для максимальной стабильности
    if (rtype === "main_frame" || rtype === "font" || rtype === "stylesheet") {
      return {};
    }

    const pageUrl = details.documentUrl || details.originUrl || "";
    const reqHost = extractHost(url);
    const pageHost = extractHost(pageUrl);
    const isThirdParty = pageHost && reqHost && etld1(reqHost) !== etld1(pageHost);

    // Быстрый отсев: 1st-party картинки/медиа пропускаем сразу (0 мс),
    // а 3rd-party и подозрительные пути/скрипты/beacon/sub_frame прогоняем через LightGBM
    const looksSuspicious1p = /(ad|ads|adv|banner|track|pixel|rtb|erid|beacon|collect|metrika|prebid)/i.test(url);
    if (!isThirdParty && !looksSuspicious1p) {
      return {};
    }

    const tabId = details.tabId;
    const st = tabId >= 0 ? getTabStat(tabId) : null;

    const sig = JSON.stringify([url, pageHost, rtype]);
    let verdict = netCache.get(sig);

    if (!verdict) {
      try {
        verdict = await nativeCall("net", { url, page_url: pageUrl, resource_type: rtype }, NET_TIMEOUT_MS);
        state.engineOnline = true;
        if (netCache.size >= MAX_CACHE) {
          const firstKey = netCache.keys().next().value;
          netCache.delete(firstKey);
        }
        netCache.set(sig, verdict);
      } catch (_) {
        // Движок недоступен или не успел за 55мс — пропускаем без задержки
        return {};
      }
    }

    if (st && st !== tabStats.get(tabId)) return {};
    if (st) st.checked += 1;
    if (verdict.action === "block") {
      if (st) {
        st.detected += 1;
        if (state.mode === "block") st.netBlocked += 1;
        pushTabItem(tabId, {
          kind: "net",
          action: state.mode === "block" ? "block" : "detected",
          prob: verdict.prob,
          host: reqHost,
          url,
          pageUrl,
          resourceType: rtype,
        });
      }
      if (state.mode === "block") {
        return { cancel: true };
      }
    } else if (verdict.action === "gray") {
      if (st) {
        st.netGray += 1;
        pushTabItem(tabId, {
          kind: "net",
          action: "gray",
          prob: verdict.prob,
          host: reqHost,
          url,
          pageUrl,
          resourceType: rtype,
        });
      }
    }

    return {};
  },
  { urls: ["http://*/*", "https://*/*"] },
  ["blocking"]
);

// Сброс статистики вкладки при навигации
browser.tabs.onUpdated.addListener((tabId, changeInfo) => {
  if (changeInfo.status === "loading") {
    tabStats.delete(tabId);
    updateBadge(tabId);
  }
});

browser.tabs.onRemoved.addListener((tabId) => {
  tabStats.delete(tabId);
});

// Мост сообщений от content.js и popup.js к локальному движку
browser.runtime.onMessage.addListener(async (msg, sender) => {
  const tabId = sender.tab ? sender.tab.id : msg.tabId;

  if (msg.type === "PICKER_DONE" && sender.tab) {
    return browser.tabs.sendMessage(tabId, { type: "STOP_PICKER" });
  }
  if (msg.type === "PICKER_LABEL" && sender.tab) {
    return browser.tabs.sendMessage(tabId, msg, { frameId: 0 });
  }

  if (msg.type === "GET_STATE") {
    const stats = tabId >= 0 ? getTabStat(tabId) : null;
    return {
      ...state,
      tabStat: msg.countersOnly && stats ? { ...stats, items: undefined } : stats,
    };
  }

  if (msg.type === "SET_MODE") {
    state.mode = msg.mode;
    await browser.storage.local.set({ mode: state.mode });
    const tabs = await browser.tabs.query({});
    for (const t of tabs) {
      updateBadge(t.id);
      browser.tabs.sendMessage(t.id, { type: "MODE_CHANGED", mode: state.mode }).catch(() => {});
    }
    return { ok: true, mode: state.mode };
  }

  if (msg.type === "CLEAR_CACHE") {
    netCache.clear();
    return { ok: true };
  }

  if (msg.type === "HEALTH") {
    try {
      const data = await nativeCall("health", {}, 10000);
      state.engineOnline = true;
      return { ok: true, data };
    } catch (err) {
      state.engineOnline = false;
      return { ok: false, error: String(err) };
    }
  }

  if (msg.type === "DOM_HIDDEN" && sender.tab && Number.isSafeInteger(msg.count) && msg.count > 0) {
    getTabStat(tabId).domBlocked += msg.count;
    updateBadge(tabId);
    return { ok: true };
  }

  if (msg.type === "SCORE_DOM") {
    const st = tabId >= 0 ? getTabStat(tabId) : null;
    try {
      const data = await nativeCall("dom", { domain: msg.domain, page_url: msg.page_url, candidates: msg.candidates }, 10000);
      state.engineOnline = true;

      if (st && st === tabStats.get(tabId) && Array.isArray(data.results)) {
        st.checked += data.results.length;
        const candMap = new Map(msg.candidates.map((c) => [c.uid, c]));
        for (const r of data.results) {
          const c = candMap.get(r.uid);
          if (r.action === "block") {
            st.detected += 1;
            pushTabItem(tabId, {
              kind: "dom",
              action: "detected",
              prob: r.prob,
              domain: msg.domain,
              selector: c?.selector || "",
              size: c ? `${Math.round(c.width)}x${Math.round(c.height)}` : "",
              candidate: c,
            });
          } else if (r.action === "gray") {
            st.domGray += 1;
            pushTabItem(tabId, {
              kind: "dom",
              action: "gray",
              prob: r.prob,
              domain: msg.domain,
              selector: c?.selector || "",
              size: c ? `${Math.round(c.width)}x${Math.round(c.height)}` : "",
              candidate: c,
            });
          }
        }
      }
      return { ok: true, data, mode: state.mode };
    } catch (err) {
      state.engineOnline = false;
      return { ok: false, error: String(err), mode: state.mode };
    }
  }

  if (msg.type === "GET_RULES") {
    try {
      const data = await nativeCall("rules", { domain: msg.domain }, 10000);
      return { ok: true, data, mode: state.mode };
    } catch (_) {
      return { ok: false, data: { css_selectors: [], whitelist_selectors: [] }, mode: state.mode };
    }
  }

  if (msg.type === "SEND_FEEDBACK") {
    const st = sender.tab && getTabStat(tabId);
    try {
      const data = await nativeCall("feedback", msg.payload, 10000);
      netCache.clear();
      if (st && msg.payload.label === 1) data.marked = ++st.marked;
      return { ok: true, data };
    } catch (err) {
      return { ok: false, error: String(err) };
    }
  }

  if (msg.type === "RETRAIN_MODEL") {
    try {
      const data = await nativeCall("retrain", {}, 60000);
      netCache.clear();
      const frames = tabId >= 0 ? await browser.webNavigation.getAllFrames({ tabId }).catch(() => []) : [];
      const checks = await Promise.all((frames || []).map(({ frameId }) =>
        browser.tabs.sendMessage(tabId, { type: "RESCAN_MODEL" }, { frameId })
          .then(reply => frameId === 0 && reply?.ok).catch(() => false)));
      const rescanned = checks.some(Boolean);
      return { ok: true, data, rescanned };
    } catch (err) {
      return { ok: false, error: String(err) };
    }
  }

  return null;
});
