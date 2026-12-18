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

chrome.runtime.onMessage.addListener((msg, _sender, sendResponse) => {
  if (msg && msg.type === "get_settings") {
    chrome.storage.local.get(Object.keys(DEFAULT_SETTINGS), (data) => {
      sendResponse(Object.assign({}, DEFAULT_SETTINGS, data || {}));
    });
    return true;
  }
  if (msg && msg.type === "save_settings") {
    chrome.storage.local.set(msg.settings || {}, () => {
      sendResponse({ ok: true });
    });
    return true;
  }
  return false;
});
