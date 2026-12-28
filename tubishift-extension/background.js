/**
 * background.js — TubiShift service worker
 * Acts as a proxy between content scripts (https) and the local http server.
 * Content scripts cannot fetch http://localhost directly from https pages.
 *
 * Tracks where the queue's Tubi tab goes. Tubi changes pages both in-page
 * (webNavigation.onHistoryStateUpdated) and with full page loads (PAGE_LOADED
 * from navigate.js).
 */

const API = "http://localhost:5000/api";

function setActive(active) {
  return fetch(`${API}/channel/extension/active`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ active }),
  }).catch(() => {});
}

// ─── TAB LIFECYCLE ────────────────────────────────────────────────────────────

let tubiTabId = null;
let currentQueueVideoId = null;
let advancing = false;   // the tab is about to load the next episode
let away = false;   // the tab left its queue episode, and the user hasn't chosen to resume

chrome.tabs.onRemoved.addListener((tabId) => {
  if (tabId === tubiTabId) {
    tubiTabId = null;
    currentQueueVideoId = null;
    setActive(false);
  }
});

// ─── NAVIGATION TRACKING ─────────────────────────────────────────────────────

function trackPage(tabId, url) {
  if (tabId !== tubiTabId) return;

  const videoId = url.match(/tubitv\.com\/tv-shows\/(\d+)/)?.[1];
  if (advancing && videoId && videoId !== currentQueueVideoId) {
    // The next episode arrived. Its id is taken from the page, because Tubi may redirect to another one
    currentQueueVideoId = videoId;
    advancing = false;
    away = false;
  } else if (videoId !== currentQueueVideoId) {
    away = true;
    setActive(false);
    chrome.tabs.sendMessage(tabId, { type: "INTERNAL_NAVIGATED_AWAY" }).catch(() => {});
    console.log("[TubiShift/bg] Navigated away →", url);
  } else if (away) {
    // Back on the queue episode — offer re-enable via content script
    chrome.tabs.sendMessage(tabId, { type: "INTERNAL_NAVIGATED_BACK" }).catch(() => {});
    console.log("[TubiShift/bg] Back on queue episode →", videoId);
  }
}

chrome.webNavigation.onHistoryStateUpdated.addListener(
  (details) => trackPage(details.tabId, details.url),
  { url: [{ hostContains: "tubitv.com" }] },
);

// ─── MESSAGE HANDLER ──────────────────────────────────────────────────────────

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {

  if (msg.type === "KEEPALIVE") {
    sendResponse({ ok: true });
    return;
  }

  if (msg.type === "START_TRACKING") {
    tubiTabId = sender.tab?.id ?? null;
    currentQueueVideoId = msg.current_video_id ?? null;
    advancing = false;
    away = false;
    setActive(true).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.type === "STOP_TRACKING") {
    tubiTabId = null;
    currentQueueVideoId = null;
    setActive(false).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg.type === "PAGE_LOADED") {
    trackPage(sender.tab?.id, msg.url);
    sendResponse({ ok: true });
    return;
  }

  if (msg.type === "ADVANCING") {
    tubiTabId ??= sender.tab?.id;   // auto-advance was turned on in the popup
    if (sender.tab?.id === tubiTabId) advancing = true;
    sendResponse({ ok: true });
    return;
  }

  if (msg.type === "ADVANCE") {
    fetch(`${API}/channel/advance`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_video_id: msg.current_video_id }),
    })
      .then(r => r.json())
      .then(data => sendResponse(data))
      .catch(err => sendResponse({ status: "error", error: err.message }));
    return true;
  }

  if (msg.type === "GET_CREDITS_SECS") {
    fetch(`${API}/channel/extension/get_credits_secs`, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ current_video_id: msg.current_video_id }),
    })
      .then(r => r.json())
      .then(data => sendResponse(data))
      .catch(() => sendResponse({ credits_secs: null }));
    return true;
  }

  if (msg.type === "CHECK_STATUS") {
    fetch(`${API}/channel/extension/status`)
      .then(r => r.json())
      .then(data => sendResponse({ ok: true, ...data }))
      .catch(() => sendResponse({ ok: false, error: "Server offline" }));
    return true;
  }

  if (msg.type === "SET_ACTIVE") {
    setActive(msg.active)
      .then(r => r.json())
      .then(data => sendResponse({ ok: true, ...data }))
      .catch(() => sendResponse({ ok: false }));
    return true;
  }

});