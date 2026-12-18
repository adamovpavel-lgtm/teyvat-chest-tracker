document.addEventListener("DOMContentLoaded", () => {
  const wsInput = document.getElementById("wsUrl");
  const radiusInput = document.getElementById("radius");
  const saveBtn = document.getElementById("saveBtn");
  const openMapBtn = document.getElementById("openMapBtn");
  const savedEl = document.getElementById("saved");

  chrome.runtime.sendMessage({ type: "get_settings" }, (settings) => {
    if (settings) {
      wsInput.value = settings.wsUrl || "ws://127.0.0.1:17420";
      radiusInput.value = settings.searchRadiusPx || 240;
    }
  });

  saveBtn.addEventListener("click", () => {
    const wsUrl = wsInput.value.trim() || "ws://127.0.0.1:17420";
    const searchRadiusPx = Math.max(60, Math.min(600, parseInt(radiusInput.value, 10) || 240));
    chrome.runtime.sendMessage(
      { type: "save_settings", settings: { wsUrl, searchRadiusPx } },
      () => {
        savedEl.textContent = "Настройки сохранены! Обновите вкладку карты.";
        setTimeout(() => {
          savedEl.textContent = "";
        }, 2500);
      }
    );
  });

  openMapBtn.addEventListener("click", () => {
    chrome.tabs.create({ url: "https://act.hoyolab.com/ys/app/interactive-map/index.html" });
  });
});
