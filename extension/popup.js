/* NeuroGuard-FF Popup Controller */

let activeTab = null;
let currentState = null;
let healthData = null;
let statusMessage = "Готов к работе";
let eventsCount = 0;

const $ = (id) => document.getElementById(id);

function updateFooter() {
  const suffix = eventsCount > 0
    ? `Срабатываний на вкладке: ${eventsCount}`
    : "Нет срабатываний на вкладке";
  $("status-line").textContent = `${statusMessage} · ${suffix}`;
}

function setStatus(text) {
  statusMessage = text;
  updateFooter();
}

function setModeUI(mode, engineOnline) {
  const online = engineOnline !== false;
  const orb = $("orb");
  const isBlock = mode === "block";
  const orbActive = isBlock && online;

  orb.classList.toggle("active", orbActive);
  orb.setAttribute("aria-pressed", String(isBlock));
  orb.querySelector(".orb-name").textContent = "Боевой";
  orb.querySelector(".orb-state").textContent = isBlock
    ? (online ? "АКТИВЕН" : "НЕТ СВЯЗИ")
    : "ВЫКЛЮЧЕН";

  document.querySelectorAll(".mode-pill").forEach((pill) => {
    pill.classList.toggle("active", pill.dataset.mode === mode);
  });
}

function renderEvents(items) {
  const box = $("events-list");
  box.innerHTML = "";
  eventsCount = items ? items.length : 0;
  if (!items || items.length === 0) {
    box.innerHTML = '<div class="empty">На этой вкладке пока нет срабатываний</div>';
    updateFooter();
    return;
  }

  for (const item of items.slice(0, 15)) {
    const row = document.createElement("div");
    row.className = `ev ${item.action === "gray" ? "gray" : ""}`;

    const info = document.createElement("div");
    info.className = "ev-info";
    const pct = Math.round((item.prob || 0) * 100);
    const title = item.kind === "net"
      ? `[NET ${pct}%] ${item.host || ""}`
      : `[DOM ${item.candidate?.markedBanner ? "маркировка" : `${pct}%`}] ${item.size || ""} ${item.selector || ""}`;
    const sub = item.kind === "net"
      ? `${item.resourceType} • ${item.url || ""}`
      : `domain: ${item.domain || ""}`;

    info.innerHTML = `<div class="ev-title"></div><div class="ev-sub"></div>`;
    info.querySelector(".ev-title").textContent = title;
    info.querySelector(".ev-sub").textContent = sub;

    const btn = document.createElement("button");
    btn.className = "ev-fp";
    btn.textContent = "Не AD";
    btn.title = "Сохранить для следующего обучения";
    btn.addEventListener("click", async () => {
      btn.disabled = true;
      const result = await browser.runtime.sendMessage({
        type: "SEND_FEEDBACK",
        payload: {
          kind: item.kind,
          label: 0,
          domain: item.domain || "",
          selector: item.selector || "",
          url: item.url || "",
          page_url: item.pageUrl || "",
          resource_type: item.resourceType || "other",
          candidate: item.candidate || null,
        },
      });
      if (!result?.ok) {
        btn.disabled = false;
        return setStatus("Не удалось сохранить исправление");
      }
      btn.textContent = "OK";
      refreshHealth();
      setStatus("Фидбек сохранён — нажмите «Переобучить LightGBM»");
    });

    row.appendChild(info);
    row.appendChild(btn);
    box.appendChild(row);
  }
  updateFooter();
}

function showCounters(st) {
  const ts = st.tabStat || {};
  const hidden = (ts.netBlocked || 0) + (ts.domBlocked || 0);
  const gray = (ts.netGray || 0) + (ts.domGray || 0);
  const blockMode = st.mode === "block";
  const online = st.engineOnline !== false;

  $("st-checked").textContent = ts.checked || 0;
  $("st-hidden").textContent = hidden;
  $("st-gray").textContent = gray;
  $("total").textContent = hidden;

  const line = $("autoblock");
  if (!blockMode) {
    line.className = "autoblock off";
    line.innerHTML = `Автоблокировка выключена · Блокировок: <b id="total">${hidden}</b>`;
  } else if (!online) {
    line.className = "autoblock off";
    line.innerHTML = `Боевой режим · нет связи с движком · Блокировок: <b id="total">${hidden}</b>`;
  } else {
    line.className = "autoblock on";
    line.innerHTML = `Автоблокировка включена · Блокировок: <b id="total">${hidden}</b>`;
  }
}

async function updateCounters() {
  if (!activeTab) return;
  const st = await browser.runtime.sendMessage({ type: "GET_STATE", tabId: activeTab.id, countersOnly: true });
  if (st) {
    currentState = { ...(currentState || {}), ...st };
    showCounters(currentState);
    setModeUI(currentState.mode, currentState.engineOnline);
  }
}

async function refresh() {
  const tabs = await browser.tabs.query({ active: true, currentWindow: true });
  activeTab = tabs[0] || null;

  const st = await browser.runtime.sendMessage({
    type: "GET_STATE",
    tabId: activeTab ? activeTab.id : -1,
  });

  if (st) {
    currentState = st;
    setModeUI(st.mode, st.engineOnline);
    const ts = st.tabStat || { netBlocked: 0, domBlocked: 0, netGray: 0, domGray: 0, items: [] };
    showCounters(st);
    renderEvents(ts.items);
  }

  await refreshHealth();
}

async function refreshHealth() {
  const health = await browser.runtime.sendMessage({ type: "HEALTH" });
  healthData = health?.ok && health.data ? health.data : null;
  const training = healthData?.training;

  const model = $("model");
  const bar = $("bar-fill");
  const usedExamples = training ? (training.used || 0) : 0;
  const totalExamples = usedExamples + (training ? (training.pending || 0) : 0);

  model.className = training && !training.pending ? "ready" : "attention";
  model.textContent = !training
    ? "LightGBM · нет данных"
    : `LightGBM · ${usedExamples} ${pluralExamples(usedExamples)}`;

  bar.classList.remove("pulse");
  if (totalExamples > 0) {
    bar.style.width = `${Math.round((usedExamples / totalExamples) * 100)}%`;
  } else {
    bar.style.width = "0%";
  }

  $("trained").textContent = training
    ? `Обучений: ${training.runs} · ${new Date(training.trained_at * 1000).toLocaleString("ru-RU")}`
      + (training.pending ? ` · ждут обучения: ${training.pending}` : "")
    : "Движок не отвечает";

  const pSrv = $("pill-server");
  if (healthData) {
    pSrv.className = "pill on";
    pSrv.innerHTML = '<span class="dot"></span>Движок OK';
    $("st-rules").textContent = healthData.rules?.css_rules ?? 0;
    if (statusMessage.startsWith("Запустите")) {
      statusMessage = "Готов к работе";
      updateFooter();
    }
  } else {
    pSrv.className = "pill off";
    pSrv.innerHTML = '<span class="dot"></span>Движок OFF';
    $("st-rules").textContent = "0";
    setStatus("Запустите python install_native.py и перезагрузите расширение");
  }

  await updateCounters();
}

function pluralExamples(n) {
  const mod10 = n % 10;
  const mod100 = n % 100;
  if (mod10 === 1 && mod100 !== 11) return "пример";
  if (mod10 >= 2 && mod10 <= 4 && (mod100 < 12 || mod100 > 14)) return "примера";
  return "примеров";
}

async function switchMode(mode) {
  await browser.runtime.sendMessage({ type: "SET_MODE", mode });
  if (currentState) currentState.mode = mode;
  setModeUI(mode, currentState?.engineOnline);
  await updateCounters();
  setStatus(mode === "block"
    ? "Боевой режим включён — обновите страницу для повторной проверки"
    : "Режим изменён — обновите страницу для повторной проверки");
}

$("orb").addEventListener("click", () => switchMode("block"));

document.querySelectorAll(".mode-pill").forEach((pill) => {
  pill.addEventListener("click", () => switchMode(pill.dataset.mode));
});

$("btn-refresh").addEventListener("click", async (event) => {
  const btn = event.currentTarget;
  btn.classList.add("spin");
  btn.disabled = true;
  await refreshHealth();
  btn.classList.remove("spin");
  btn.disabled = false;
  setStatus("Статус движка обновлён");
});

$("btn-picker").addEventListener("click", async () => {
  if (!activeTab) return;
  try {
    await browser.tabs.sendMessage(activeTab.id, { type: "START_PICKER" });
    window.close();
  } catch (_) {
    setStatus("Обновите вкладку (F5), чтобы использовать выбор элемента");
  }
});

$("btn-retrain").addEventListener("click", async (event) => {
  const button = event.currentTarget;
  button.disabled = true;
  $("model").textContent = "LightGBM · идёт обучение…";
  $("bar-fill").classList.add("pulse");
  setStatus("Переобучаю LightGBM на стартовых данных + вашем фидбеке...");
  const res = await browser.runtime.sendMessage({ type: "RETRAIN_MODEL", tabId: activeTab?.id }).catch(() => null);
  button.disabled = false;
  $("bar-fill").classList.remove("pulse");
  await refreshHealth();
  if (res?.ok) {
    const d = res.data;
    setStatus(`Обучено за ${d.elapsed_ms} мс. ${res.rescanned ? "Страница проверена повторно" : "Для проверки обновите страницу"}`);
  } else {
    setStatus("Движок не отвечает");
  }
});

$("btn-cache").addEventListener("click", async () => {
  await browser.runtime.sendMessage({ type: "CLEAR_CACHE" });
  setStatus("Сетевой кэш расширения очищен");
});

$("status-line").addEventListener("click", () => {
  $("events-panel").classList.toggle("open");
});

updateFooter();
refresh();
setInterval(updateCounters, 750);
