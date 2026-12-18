(() => {
  "use strict";

  const DEFAULT_WS_URL = "ws://127.0.0.1:17420";
  const DEFAULT_RADIUS_PX = 240;

  let ws = null;
  let wsUrl = DEFAULT_WS_URL;
  let searchRadiusPx = DEFAULT_RADIUS_PX;
  let reconnectTimer = null;
  let anchorMode = false;
  let playerPos = null; // { x, y } in viewport coordinates
  let markedHistory = []; // stack of { element, title }
  let isProcessingMark = false;

  // UI elements
  let hudEl = null;
  let dotEl = null;
  let statusTextEl = null;
  let anchorBtnEl = null;
  let markerEl = null;
  let toastEl = null;
  let toastTimer = null;

  // ---------------------------------------------------------------------------
  // UI Construction
  // ---------------------------------------------------------------------------
  function initUI() {
    if (document.getElementById("tct-hud")) return;

    hudEl = document.createElement("div");
    hudEl.id = "tct-hud";
    hudEl.innerHTML = `
      <div id="tct-hud-header">
        <span id="tct-hud-title">Teyvat Chest Tracker</span>
        <span id="tct-status-dot" title="Статус связи с Windows-программой"></span>
      </div>
      <div id="tct-status-text">Ожидание Windows-программы...</div>
      <div class="tct-btn-row">
        <button id="tct-btn-anchor" class="tct-btn">📍 Моя позиция</button>
        <button id="tct-btn-undo" class="tct-btn">↩ Отмена</button>
      </div>
      <div id="tct-hint">
        Нажмите «Моя позиция» (или Alt+клик по карте), чтобы указать, где вы сейчас стоите.
      </div>
    `;
    document.body.appendChild(hudEl);

    dotEl = document.getElementById("tct-status-dot");
    statusTextEl = document.getElementById("tct-status-text");
    anchorBtnEl = document.getElementById("tct-btn-anchor");

    anchorBtnEl.addEventListener("click", (e) => {
      e.stopPropagation();
      toggleAnchorMode();
    });

    document.getElementById("tct-btn-undo").addEventListener("click", (e) => {
      e.stopPropagation();
      undoLastMarked();
    });

    markerEl = document.createElement("div");
    markerEl.id = "tct-player-marker";
    document.body.appendChild(markerEl);

    toastEl = document.createElement("div");
    toastEl.id = "tct-toast";
    document.body.appendChild(toastEl);

    // Allow anchoring via click in anchor mode OR Alt+Click anywhere on the map
    document.addEventListener(
      "click",
      (e) => {
        if (hudEl && hudEl.contains(e.target)) return;
        if (anchorMode || e.altKey) {
          e.preventDefault();
          e.stopPropagation();
          setPlayerPosition(e.clientX, e.clientY);
          if (anchorMode) toggleAnchorMode(false);
          showToast("📍 Позиция игрока привязана!");
          sendWS({ type: "anchor_set", x: e.clientX, y: e.clientY });
        }
      },
      true
    );

    // Track manual map panning by mouse drag so the player marker moves with the map
    let dragging = false;
    let dragLastX = 0;
    let dragLastY = 0;
    document.addEventListener("mousedown", (e) => {
      if (hudEl && hudEl.contains(e.target)) return;
      if (e.button === 0 && !anchorMode && !e.altKey) {
        dragging = true;
        dragLastX = e.clientX;
        dragLastY = e.clientY;
      }
    });
    document.addEventListener("mousemove", (e) => {
      if (!dragging || !playerPos) return;
      const dx = e.clientX - dragLastX;
      const dy = e.clientY - dragLastY;
      dragLastX = e.clientX;
      dragLastY = e.clientY;
      setPlayerPosition(playerPos.x + dx, playerPos.y + dy, false);
    });
    document.addEventListener("mouseup", () => {
      dragging = false;
    });
  }

  function toggleAnchorMode(force) {
    anchorMode = typeof force === "boolean" ? force : !anchorMode;
    document.body.classList.toggle("tct-anchor-mode", anchorMode);
    if (anchorBtnEl) {
      anchorBtnEl.classList.toggle("active", anchorMode);
      anchorBtnEl.textContent = anchorMode ? "Кликните по карте..." : "📍 Моя позиция";
    }
  }

  function setPlayerPosition(x, y, clearTeleport = true) {
    playerPos = {
      x: Math.max(20, Math.min(window.innerWidth - 20, x)),
      y: Math.max(20, Math.min(window.innerHeight - 20, y))
    };
    if (markerEl) {
      markerEl.style.left = `${playerPos.x}px`;
      markerEl.style.top = `${playerPos.y}px`;
      markerEl.classList.add("anchored");
      if (clearTeleport) markerEl.classList.remove("teleported");
    }
  }

  function showToast(text) {
    if (!toastEl) return;
    toastEl.textContent = text;
    toastEl.classList.add("show");
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => {
      toastEl.classList.remove("show");
    }, 3000);
  }

  function setConnectionStatus(connected, watching = null) {
    if (dotEl) dotEl.classList.toggle("connected", connected);
    if (!statusTextEl) return;
    if (!connected) {
      statusTextEl.textContent = "Ожидание Windows-программы...";
    } else if (watching === true) {
      statusTextEl.textContent = "Подключено • Слежение активно";
    } else if (watching === false) {
      statusTextEl.textContent = "Подключено • На паузе";
    } else {
      statusTextEl.textContent = "Подключено к Windows-программе";
    }
  }

  // ---------------------------------------------------------------------------
  // WebSocket Bridge
  // ---------------------------------------------------------------------------
  function sendWS(payload) {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify(payload));
    }
  }

  function connectWS() {
    clearTimeout(reconnectTimer);
    if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
      return;
    }

    try {
      ws = new WebSocket(wsUrl);
    } catch (_err) {
      scheduleReconnect();
      return;
    }

    ws.onopen = () => {
      setConnectionStatus(true);
    };

    ws.onmessage = (event) => {
      let data;
      try {
        data = JSON.parse(event.data);
      } catch (_e) {
        return;
      }
      handleDesktopMessage(data);
    };

    ws.onclose = () => {
      setConnectionStatus(false);
      scheduleReconnect();
    };

    ws.onerror = () => {
      try {
        ws.close();
      } catch (_e) {}
    };
  }

  function scheduleReconnect() {
    clearTimeout(reconnectTimer);
    reconnectTimer = setTimeout(connectWS, 2500);
  }

  function handleDesktopMessage(data) {
    if (!data || !data.type) return;

    if (data.type === "tracker_state") {
      setConnectionStatus(true, Boolean(data.watching));
      return;
    }

    if (data.type === "player_move") {
      if (data.teleported) {
        if (markerEl && playerPos) {
          markerEl.classList.add("teleported");
        }
        showToast("🌀 Обнаружен телепорт — обновите позицию (Alt+клик по карте)");
        return;
      }
      if (playerPos) {
        setPlayerPosition(playerPos.x + (data.dx || 0), playerPos.y + (data.dy || 0));
      }
      return;
    }

    if (data.type === "chest_opened") {
      handleChestOpened(data);
      return;
    }

    if (data.type === "undo_last") {
      undoLastMarked();
    }
  }

  // ---------------------------------------------------------------------------
  // HoYoLAB Map DOM Helpers
  // ---------------------------------------------------------------------------
  function sleep(ms) {
    return new Promise((resolve) => setTimeout(resolve, ms));
  }

  function isPinAlreadyMarked(el) {
    const cls = (el.className || "").toString().toLowerCase();
    if (
      cls.includes("marked") ||
      cls.includes("checked") ||
      cls.includes("found") ||
      cls.includes("hidden") ||
      cls.includes("completed")
    ) {
      return true;
    }
    const style = window.getComputedStyle(el);
    const opacity = parseFloat(style.opacity || "1");
    if (!Number.isNaN(opacity) && opacity < 0.72) {
      return true;
    }
    // Check child icon opacity as well
    const img = el.querySelector("img, .map-point__icon, .icon");
    if (img) {
      const imgOpacity = parseFloat(window.getComputedStyle(img).opacity || "1");
      if (!Number.isNaN(imgOpacity) && imgOpacity < 0.72) {
        return true;
      }
    }
    return false;
  }

  function findCandidatePins(originX, originY, maxRadius) {
    const selectors = [
      ".leaflet-marker-pane .leaflet-marker-icon",
      ".leaflet-marker-icon",
      '[class*="map-point"]',
      '[class*="marker-icon"]'
    ];
    const seen = new Set();
    const candidates = [];

    for (const sel of selectors) {
      const nodes = document.querySelectorAll(sel);
      for (const el of nodes) {
        if (seen.has(el)) continue;
        seen.add(el);
        if (el.id === "tct-player-marker") continue;
        const rect = el.getBoundingClientRect();
        if (rect.width < 8 || rect.height < 8 || rect.width > 120 || rect.height > 120) {
          continue;
        }
        // Must be inside visible viewport
        if (
          rect.right < 0 ||
          rect.bottom < 0 ||
          rect.left > window.innerWidth ||
          rect.top > window.innerHeight
        ) {
          continue;
        }
        if (isPinAlreadyMarked(el)) continue;

        const cx = rect.left + rect.width / 2;
        const cy = rect.top + rect.height / 2;
        const dist = Math.hypot(cx - originX, cy - originY);
        if (dist <= maxRadius) {
          candidates.push({ el, dist, cx, cy });
        }
      }
    }

    candidates.sort((a, b) => a.dist - b.dist);
    return candidates;
  }

  function findOpenPopup() {
    const selectors = [
      ".leaflet-popup-content",
      ".map-popup",
      '[class*="map-popup"]',
      '[class*="marker-popup"]',
      '[class*="point-detail"]'
    ];
    for (const sel of selectors) {
      const el = document.querySelector(sel);
      if (el && el.getBoundingClientRect().width > 50) {
        return el;
      }
    }
    return null;
  }

  function closeOpenPopup() {
    const closeSelectors = [
      ".leaflet-popup-close-button",
      '[class*="popup-close"]',
      '[class*="close-btn"]'
    ];
    for (const sel of closeSelectors) {
      const btn = document.querySelector(sel);
      if (btn) {
        btn.click();
        return;
      }
    }
  }

  function findMarkButtonInPopup(popupEl) {
    const markWords = [
      "отметить",
      "скрыть",
      "найдено",
      "mark",
      "hide",
      "found"
    ];
    const unmarkWords = [
      "отмечено",
      "снять",
      "убрать",
      "показать",
      "marked",
      "unmark",
      "show"
    ];

    const buttons = popupEl.querySelectorAll("button, [role='button'], .btn, [class*='mark'], [class*='btn']");
    for (const btn of buttons) {
      const text = (btn.innerText || btn.textContent || "").trim().toLowerCase();
      if (!text) continue;
      if (unmarkWords.some((w) => text.includes(w))) {
        return { btn, alreadyMarked: true };
      }
      if (markWords.some((w) => text.includes(w))) {
        return { btn, alreadyMarked: false };
      }
    }
    return null;
  }

  function popupMatchesChest(popupText, keywords, chestType) {
    const lower = (popupText || "").toLowerCase();
    const genericChestWords = ["сундук", "chest"];
    if (!genericChestWords.some((w) => lower.includes(w))) {
      return false;
    }
    if (!chestType || chestType === "unknown" || !Array.isArray(keywords) || keywords.length === 0) {
      return true;
    }
    return keywords.some((kw) => lower.includes(kw.toLowerCase()));
  }

  async function handleChestOpened(data) {
    if (isProcessingMark) return;
    isProcessingMark = true;

    try {
      const originX = playerPos ? playerPos.x : window.innerWidth / 2;
      const originY = playerPos ? playerPos.y : window.innerHeight / 2;
      const autoMark = data.auto_mark !== false;
      const chestType = data.chest_type || "unknown";
      const keywords = data.keywords || ["сундук", "chest"];

      const candidates = findCandidatePins(originX, originY, searchRadiusPx);
      if (candidates.length === 0) {
        const reason = playerPos
          ? "рядом с вашей позицией нет неотмеченных меток"
          : "в центре карты нет неотмеченных меток (укажите позицию через Alt+клик)";
        showToast(`⚠ ${reason}`);
        sendWS({ type: "mark_failed", reason });
        return;
      }

      const maxAttempts = Math.min(4, candidates.length);
      let matchedPin = null;
      let matchedPopup = null;
      let matchedTitle = data.chest_name_ru || "Сундук";

      // First pass: look for exact chest type match; second pass: any chest
      for (let i = 0; i < maxAttempts; i++) {
        const cand = candidates[i];
        cand.el.click();
        await sleep(280);

        const popup = findOpenPopup();
        if (!popup) continue;

        const popupText = (popup.innerText || popup.textContent || "").trim();
        const firstLine = popupText.split("\n").map((s) => s.trim()).filter(Boolean)[0] || matchedTitle;

        if (popupMatchesChest(popupText, keywords, chestType)) {
          matchedPin = cand.el;
          matchedPopup = popup;
          matchedTitle = firstLine;
          break;
        }
        // If OCR was specific but pin is another chest type, remember as fallback
        if (!matchedPin && popupMatchesChest(popupText, ["сундук", "chest"], "unknown")) {
          matchedPin = cand.el;
          matchedPopup = popup;
          matchedTitle = firstLine;
        } else {
          closeOpenPopup();
          await sleep(100);
        }
      }

      if (!matchedPin || !matchedPopup) {
        const reason = "рядом не найдена метка сундука (включите фильтр сундуков на карте)";
        showToast(`⚠ ${reason}`);
        sendWS({ type: "mark_failed", reason });
        return;
      }

      if (!autoMark) {
        showToast(`🔍 Найден: ${matchedTitle} (нажмите «Отметить» вручную)`);
        return;
      }

      const markInfo = findMarkButtonInPopup(matchedPopup);
      if (markInfo && !markInfo.alreadyMarked) {
        markInfo.btn.click();
        markedHistory.push({ el: matchedPin, title: matchedTitle });
        showToast(`✓ Отмечено: ${matchedTitle}`);
        sendWS({ type: "chest_marked", title: matchedTitle, event_id: data.event_id });
        await sleep(180);
        closeOpenPopup();
      } else if (markInfo && markInfo.alreadyMarked) {
        showToast(`ℹ Уже отмечено: ${matchedTitle}`);
        closeOpenPopup();
      } else {
        showToast(`🔍 Открыт сундук: ${matchedTitle}`);
      }
    } finally {
      isProcessingMark = false;
    }
  }

  async function undoLastMarked() {
    if (markedHistory.length === 0) {
      showToast("Нет отметок для отмены");
      return;
    }
    const last = markedHistory.pop();
    if (!last || !last.el || !document.body.contains(last.el)) {
      showToast("Метка вне области видимости карты");
      return;
    }
    last.el.click();
    await sleep(280);
    const popup = findOpenPopup();
    if (!popup) return;

    const markInfo = findMarkButtonInPopup(popup);
    if (markInfo && markInfo.alreadyMarked) {
      markInfo.btn.click();
      showToast(`↩ Отметка снята: ${last.title}`);
      sendWS({ type: "chest_unmarked", title: last.title });
      await sleep(180);
      closeOpenPopup();
    }
  }

  // ---------------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------------
  function boot() {
    initUI();
    if (typeof chrome !== "undefined" && chrome.runtime && chrome.runtime.sendMessage) {
      chrome.runtime.sendMessage({ type: "get_settings" }, (settings) => {
        if (settings && settings.wsUrl) wsUrl = settings.wsUrl;
        if (settings && settings.searchRadiusPx) searchRadiusPx = Number(settings.searchRadiusPx) || DEFAULT_RADIUS_PX;
        connectWS();
      });
    } else {
      connectWS();
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", boot);
  } else {
    boot();
  }
})();
