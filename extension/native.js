// One persistent Firefox port; replies can arrive out of order during AI scans.
let enginePort = null;
let nextId = 0;
let retryAfter = 0;
const pending = new Map();

function connectEngine() {
  if (enginePort) return enginePort;
  if (Date.now() < retryAfter) throw new Error("Движок недоступен");
  const port = browser.runtime.connectNative("neuroguard.local");
  enginePort = port;
  port.onMessage.addListener(({ id, data, error }) => {
    const request = pending.get(id);
    if (!request) return;
    pending.delete(id);
    clearTimeout(request.timer);
    if (error) request.reject(new Error(error));
    else request.resolve(data);
  });
  port.onDisconnect.addListener(() => {
    if (enginePort !== port) return;
    enginePort = null;
    retryAfter = Date.now() + 3000;
    for (const request of pending.values()) {
      clearTimeout(request.timer);
      request.reject(port.error || new Error("Движок отключён"));
    }
    pending.clear();
  });
  return port;
}

function nativeCall(op, payload, timeout) {
  return new Promise((resolve, reject) => {
    const port = connectEngine();
    const id = ++nextId;
    const timer = setTimeout(() => {
      pending.delete(id);
      reject(new Error(`Таймаут: ${op}`));
    }, timeout);
    pending.set(id, { resolve, reject, timer });
    try {
      port.postMessage({ id, op, payload });
    } catch (err) {
      clearTimeout(timer);
      pending.delete(id);
      reject(err);
    }
  });
}

// Warm LightGBM before the first navigation. GGUF loads on demand.
nativeCall("health", {}, 15000).catch(() => {});
