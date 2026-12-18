// Background Service Worker for Teyvat Chest Tracker extension
const DEFAULT_SETTINGS = {
  wsUrl: "ws://127.0.0.1:17420",
  searchRadiusPx: 240,
  autoMark: true
};

chrome.runtime.onInstalled.addListener(() => {
  chrome.storage.local.get(Object.keys(DEFAULT_SETTINGS), (current) => {
    const merged = Object.assign({}, DEFAULT_SETTINGS, current || {});
    chrome.storage.local.set(merged);
  });
});

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  if (!msg || !msg.type) return false;

  if (msg.type === "get_settings") {
    chrome.storage.local.get(Object.keys(DEFAULT_SETTINGS), (data) => {
      sendResponse(Object.assign({}, DEFAULT_SETTINGS, data || {}));
    });
    return true;
  }

  if (msg.type === "save_settings") {
    chrome.storage.local.set(msg.settings || {}, () => {
      sendResponse({ ok: true });
    });
    return true;
  }

  if (msg.type === "capture_map_tab") {
    const windowId = sender && sender.tab ? sender.tab.windowId : null;
    try {
      chrome.tabs.captureVisibleTab(
        windowId,
        { format: "jpeg", quality: 70 },
        (dataUrl) => {
          if (chrome.runtime.lastError || !dataUrl) {
            sendResponse({ ok: false, error: chrome.runtime.lastError?.message || "capture_failed" });
          } else {
            sendResponse({ ok: true, dataUrl });
          }
        }
      );
    } catch (err) {
      sendResponse({ ok: false, error: String(err) });
    }
    return true;
  }

  return false;
});
