/**
 * navigate.js — TubiShift navigation observer
 * Runs on all tubitv.com pages at document_idle.
 *
 * Responsibilities:
 *   - Detect launch via ?tubishift=1 and notify background
 *   - Report every other page load to background
 *   - Relay INTERNAL_NAVIGATED_AWAY / INTERNAL_NAVIGATED_BACK messages
 *     from background.js to player.js via CustomEvents
 *
 * In-page URL changes are tracked in background.js via
 * chrome.webNavigation.onHistoryStateUpdated — no pushState patching needed.
 */

function sendMsg(type, payload = {}) {
  return new Promise((resolve) => {
    chrome.runtime.sendMessage({ type, ...payload }, (response) => {
      if (chrome.runtime.lastError) resolve(null);
      else resolve(response);
    });
  });
}

// ─── PAGE LOADS ───────────────────────────────────────────────────────────────

function onPageLoad() {
  // Reloading or going back to the launch URL is not a new launch, so it must not undo "No" or the switch
  const launched = new URLSearchParams(location.search).has("tubishift")
    && performance.getEntriesByType("navigation")[0]?.type === "navigate";
  if (launched) {
    const videoId = location.pathname.match(/^\/tv-shows\/(\d+)/)?.[1];
    sendMsg("START_TRACKING", { current_video_id: videoId });
    console.log("[TubiShift/nav] Launched from app, queue video id:", videoId);
  } else {
    sendMsg("PAGE_LOADED", { url: location.href });
  }
}

// Chrome can bring a page back from memory without loading it again
window.addEventListener("pageshow", (e) => {
  if (e.persisted) sendMsg("PAGE_LOADED", { url: location.href });
});

// ─── RELAY MESSAGES FROM BACKGROUND → PLAYER ─────────────────────────────────
// background.js sends INTERNAL_* messages directly to the tab via
// chrome.tabs.sendMessage. We receive them here and re-dispatch as
// CustomEvents so player.js (same page) can react without needing its
// own chrome.runtime.onMessage listener.

chrome.runtime.onMessage.addListener((msg) => {
  if (msg.type === "INTERNAL_NAVIGATED_AWAY") {
    console.log("[TubiShift/nav] Relaying: navigated away");
    window.dispatchEvent(new CustomEvent("tubishift:away"));
  }
  if (msg.type === "INTERNAL_NAVIGATED_BACK") {
    console.log("[TubiShift/nav] Relaying: back on queue episode");
    window.dispatchEvent(new CustomEvent("tubishift:back"));
  }
});

// Expose so player.js can turn tracking off
window.__tubiShiftNav = {
  disableTracking() {
    sendMsg("STOP_TRACKING");
  },
};

// ─── INIT ─────────────────────────────────────────────────────────────────────

onPageLoad();

// ─── KEEPALIVE ────────────────────────────────────────────────────────────────
// Service workers go inactive after ~30s of no activity. Pinging background.js
// every 20s from the content script wakes it immediately if dormant, keeping
// tab close and navigation tracking reliable while any Tubi tab is open.

setInterval(() => {
  chrome.runtime.sendMessage({ type: "KEEPALIVE" }).catch(() => {});
}, 20000);