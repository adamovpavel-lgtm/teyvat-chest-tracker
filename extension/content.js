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
  let markedHistory = []; // stack of { el, title }
  let isProcessingMark = false;
  let snapshotCooldown = 0;
  let panDebounceTimer = null;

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
        <button id="tct-btn-locate" class="tct-btn">🎯 Найти меня</button>
        <button id="tct-btn-anchor" class="tct-btn">📍 Вручную</button>
        <button id="tct-btn-undo" class="tct-btn">↩</button>
      </div>
      <div id="tct-hint">
        Позиция определяется автоматически по миникарте (сундуки + окулы). При желании можно указать вручную через Alt+клик.
      </div>
    `;
    document.body.appendChild(hudEl);

    dotEl = document.getElementById("tct-status-dot");
    statusTextEl = document.getElementById("tct-status-text");
    anchorBtnEl = document.getElementById("tct-btn-anchor");

    document.getElementById("tct-btn-locate").addEventListener("click", (e) => {
      e.stopPropagation();
      captureAndSendMapSnapshot(true);
      showToast("🎯 Определяю вашу позицию по миникарте...");
    });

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

    // Optional manual anchor via button or Alt+Click
    document.addEventListener(
      "click",
      (e) => {
        if (hudEl && hudEl.contains(e.target)) return;
        if (anchorMode || e.altKey) {
          e.preventDefault();
          e.stopPropagation();
          setPlayerPosition(e.clientX, e.clientY);
          if (anchorMode) toggleAnchorMode(false);
          showToast("📍 Позиция игрока привязана вручную!");
          sendWS({ type: "anchor_set", x: e.clientX, y: e.clientY });
        }
      },
      true
    );

    // Track map panning & zooming so marker moves with map and refreshes auto-localization
    let dragging = false;
    let dragMoved = false;
    let dragLastX = 0;
    let dragLastY = 0;

    document.addEventListener("mousedown", (e) => {
      if (hudEl && hudEl.contains(e.target)) return;
      if (e.button === 0 && !anchorMode && !e.altKey) {
        dragging = true;
        dragMoved = false;
        dragLastX = e.clientX;
        dragLastY = e.clientY;
      }
    });

    document.addEventListener("mousemove", (e) => {
      if (!dragging) return;
      const dx = e.clientX - dragLastX;
      const dy = e.clientY - dragLastY;
      if (Math.abs(dx) > 2 || Math.abs(dy) > 2) dragMoved = true;
      dragLastX = e.clientX;
      dragLastY = e.clientY;
      if (playerPos) {
        setPlayerPosition(playerPos.x + dx, playerPos.y + dy, false);
      }
    });

    document.addEventListener("mouseup", () => {
      if (dragging && dragMoved) {
        scheduleSnapshotAfterPan();
      }
      dragging = false;
    });

    document.addEventListener(
      "wheel",
      () => {
        scheduleSnapshotAfterPan();
      },
      { passive: true }
    );
  }

  function scheduleSnapshotAfterPan() {
    clearTimeout(panDebounceTimer);
    panDebounceTimer = setTimeout(() => {
      captureAndSendMapSnapshot(false);
    }, 650);
  }

  function toggleAnchorMode(force) {
    anchorMode = typeof force === "boolean" ? force : !anchorMode;
    document.body.classList.toggle("tct-anchor-mode", anchorMode);
    if (anchorBtnEl) {
      anchorBtnEl.classList.toggle("active", anchorMode);
      anchorBtnEl.textContent = anchorMode ? "Кликните..." : "📍 Вручную";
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
  // Map Viewport Snapshot for Auto-Localization
  // ---------------------------------------------------------------------------
  function captureAndSendMapSnapshot(force = false) {
    if (!ws || ws.readyState !== WebSocket.OPEN) return;
    if (document.hidden) return;
    const now = Date.now();
    if (!force && now - snapshotCooldown < 2000) return;
    snapshotCooldown = now;

    if (typeof chrome === "undefined" || !chrome.runtime || !chrome.runtime.sendMessage) {
      return;
    }

    // Briefly hide our own blue dot so template matching sees pure map terrain
    const prevDisplay = markerEl ? markerEl.style.visibility : "";
    if (markerEl) markerEl.style.visibility = "hidden";

    chrome.runtime.sendMessage({ type: "capture_map_tab" }, (resp) => {
      if (markerEl) markerEl.style.visibility = prevDisplay;
      if (resp && resp.ok && resp.dataUrl) {
        sendWS({
          type: "map_snapshot",
          image: resp.dataUrl,
          viewport_w: window.innerWidth,
          viewport_h: window.innerHeight
        });
      }
    });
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
      setTimeout(() => captureAndSendMapSnapshot(true), 500);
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
      if (data.watching) {
        captureAndSendMapSnapshot(false);
      }
      return;
    }

    if (data.type === "request_map_snapshot") {
      captureAndSendMapSnapshot(false);
      return;
    }

    if (data.type === "player_position") {
      const wasAnchored = Boolean(playerPos);
      setPlayerPosition(Number(data.x) || window.innerWidth / 2, Number(data.y) || window.innerHeight / 2, true);
      if (!wasAnchored) {
        const pct = Math.round((Number(data.confidence) || 0) * 100);
        showToast(`🎯 Позиция найдена автоматически (${pct}%)`);
      }
      return;
    }

    if (data.type === "player_move") {
      if (data.teleported) {
        if (markerEl && playerPos) {
          markerEl.classList.add("teleported");
        }
        showToast("🌀 Телепорт — ищу новую позицию на карте...");
        captureAndSendMapSnapshot(true);
        return;
      }
      if (playerPos) {
        setPlayerPosition(playerPos.x + (data.dx || 0), playerPos.y + (data.dy || 0));
      }
      return;
    }

    if (data.type === "chest_opened") {
      handleCollectibleFound(data);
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
    const markWords = ["отметить", "скрыть", "найдено", "mark", "hide", "found"];
    const unmarkWords = ["отмечено", "снять", "убрать", "показать", "marked", "unmark", "show"];

    const buttons = popupEl.querySelectorAll(
      "button, [role='button'], .btn, [class*='mark'], [class*='btn']"
    );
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

  const GENERIC_CHEST_WORDS = ["сундук", "chest"];
  const GENERIC_OCULUS_WORDS = [
    "окул",
    "oculus",
    "анемокул",
    "геокул",
    "электрокул",
    "дендрокул",
    "гидрокул",
    "пирокул",
    "криокул",
    "багровый агат",
    "crimson agate",
    "светоносный кристалл",
    "lumenspar",
    "духовный карп",
    "spirit carp"
  ];

  function popupMatchesTarget(popupText, keywords, chestType, category) {
    const lower = (popupText || "").toLowerCase();
    const isChest = GENERIC_CHEST_WORDS.some((w) => lower.includes(w));
    const isOculus = GENERIC_OCULUS_WORDS.some((w) => lower.includes(w));

    if (category === "oculus") {
      if (!isOculus) return false;
      if (chestType === "oculus_unknown" || !Array.isArray(keywords) || keywords.length === 0) {
        return true;
      }
      return keywords.some((kw) => lower.includes(kw.toLowerCase()));
    }

    if (chestType === "unknown") {
      return isChest || isOculus;
    }

    if (!isChest) return false;
    if (!Array.isArray(keywords) || keywords.length === 0) return true;
    return keywords.some((kw) => lower.includes(kw.toLowerCase()));
  }

  function simulateRealClick(x, y, targetEl) {
    const el = targetEl || document.elementFromPoint(x, y);
    if (!el) return;
    const opts = { bubbles: true, cancelable: true, view: window, clientX: x, clientY: y, button: 0 };
    el.dispatchEvent(new MouseEvent("mousedown", opts));
    el.dispatchEvent(new MouseEvent("mouseup", opts));
    el.dispatchEvent(new MouseEvent("click", opts));
  }

  async function tryCanvasSpiralClick(originX, originY, keywords, chestType, category) {
    // Fallback when HoYoLAB renders markers on a <canvas> instead of DOM nodes
    const offsets = [
      [0, 0], [18, 0], [-18, 0], [0, 18], [0, -18],
      [26, 26], [-26, 26], [26, -26], [-26, -26],
      [42, 0], [-42, 0], [0, 42], [0, -42]
    ];
    for (const [ox, oy] of offsets) {
      const px = Math.max(10, Math.min(window.innerWidth - 10, originX + ox));
      const py = Math.max(10, Math.min(window.innerHeight - 10, originY + oy));
      simulateRealClick(px, py, null);
      await sleep(240);
      const popup = findOpenPopup();
      if (!popup) continue;
      const popupText = (popup.innerText || popup.textContent || "").trim();
      const firstLine =
        popupText.split("\n").map((s) => s.trim()).filter(Boolean)[0] || "Сундук";
      if (popupMatchesTarget(popupText, keywords, chestType, category)) {
        return { popup, title: firstLine, x: px, y: py };
      }
      closeOpenPopup();
      await sleep(80);
    }
    return null;
  }

  async function handleCollectibleFound(data) {
    if (isProcessingMark) return;
    isProcessingMark = true;

    try {
      const originX = playerPos ? playerPos.x : window.innerWidth / 2;
      const originY = playerPos ? playerPos.y : window.innerHeight / 2;
      const autoMark = data.auto_mark !== false;
      const chestType = data.chest_type || "unknown";
      const category = data.category || "chest";
      const keywords = data.keywords || ["сундук", "chest", "окул", "oculus"];

      const candidates = findCandidatePins(originX, originY, searchRadiusPx);
      let matchedPin = null;
      let matchedPopup = null;
      let matchedTitle = data.chest_name_ru || "Сундук";

      if (candidates.length > 0) {
        const maxAttempts = Math.min(5, candidates.length);
        for (let i = 0; i < maxAttempts; i++) {
          const cand = candidates[i];
          simulateRealClick(cand.cx, cand.cy, cand.el);
          await sleep(280);

          const popup = findOpenPopup();
          if (!popup) continue;

          const popupText = (popup.innerText || popup.textContent || "").trim();
          const firstLine =
            popupText
              .split("\n")
              .map((s) => s.trim())
              .filter(Boolean)[0] || matchedTitle;

          if (popupMatchesTarget(popupText, keywords, chestType, category)) {
            matchedPin = cand.el;
            matchedPopup = popup;
            matchedTitle = firstLine;
            break;
          }

          if (
            !matchedPin &&
            popupMatchesTarget(
              popupText,
              category === "oculus" ? GENERIC_OCULUS_WORDS : GENERIC_CHEST_WORDS,
              category === "oculus" ? "oculus_unknown" : "unknown",
              category
            )
          ) {
            matchedPin = cand.el;
            matchedPopup = popup;
            matchedTitle = firstLine;
          } else {
            closeOpenPopup();
            await sleep(100);
          }
        }
      } else {
        // Canvas marker fallback
        const canvasHit = await tryCanvasSpiralClick(originX, originY, keywords, chestType, category);
        if (canvasHit) {
          matchedPin = { canvasPoint: { x: canvasHit.x, y: canvasHit.y } };
          matchedPopup = canvasHit.popup;
          matchedTitle = canvasHit.title;
        }
      }

      if (!matchedPin || !matchedPopup) {
        const reason =
          category === "oculus"
            ? "рядом не найдена метка окула (включите фильтр окулов на карте)"
            : "рядом не найдена метка сундука (включите фильтр сундуков на карте)";
        showToast(`⚠ ${reason}`);
        sendWS({ type: "mark_failed", reason });
        return;
      }

      if (!autoMark) {
        showToast(`🔍 Найдено: ${matchedTitle} (нажмите «Отметить» вручную)`);
        return;
      }

      const markInfo = findMarkButtonInPopup(matchedPopup);
      if (markInfo && !markInfo.alreadyMarked) {
        markInfo.btn.click();
        markedHistory.push({ el: matchedPin, title: matchedTitle });
        showToast(`✓ Сундук отмечен: ${matchedTitle}`);
        sendWS({ type: "chest_marked", title: matchedTitle, event_id: data.event_id });
        await sleep(180);
        closeOpenPopup();
        setTimeout(() => captureAndSendMapSnapshot(true), 350);
      } else if (markInfo && markInfo.alreadyMarked) {
        showToast(`ℹ Уже отмечено: ${matchedTitle}`);
        closeOpenPopup();
      } else {
        showToast(`🔍 Открыта метка: ${matchedTitle}`);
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
        if (settings && settings.searchRadiusPx) {
          searchRadiusPx = Number(settings.searchRadiusPx) || DEFAULT_RADIUS_PX;
        }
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
