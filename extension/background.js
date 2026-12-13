// Service worker: the only part that takes screenshots and talks to the backend.
// The page script never gets the API address or makes network calls itself.

const API_URL = "http://localhost:8100";

// Clicking the toolbar icon grants activeTab for this tab, then we inject the selector.
chrome.action.onClicked.addListener(async (tab) => {
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["content.js"] });
  } catch (err) {
    // chrome:// pages and the Web Store can't be scripted.
    console.warn("Nookmark can't run on this page:", err);
  }
});

chrome.runtime.onMessage.addListener((message, sender, sendResponse) => {
  // Only accept messages from our own content script, in a real tab.
  if (sender.id !== chrome.runtime.id || !sender.tab) return false;

  if (message.type === "capture") {
    chrome.tabs
      .captureVisibleTab(sender.tab.windowId, { format: "png" })
      .then((dataUrl) => sendResponse({ ok: true, dataUrl }))
      .catch((err) => sendResponse({ ok: false, error: String(err.message || err) }));
    return true; // we answer asynchronously
  }

  if (message.type === "identify") {
    identify(message.imageDataUrl, message.country).then(sendResponse);
    return true;
  }
  return false;
});

async function identify(imageDataUrl, country) {
  try {
    const image = await (await fetch(imageDataUrl)).blob();
    const form = new FormData();
    form.append("image", image, "screenshot.jpg");
    form.append("country", country);

    const response = await fetch(`${API_URL}/identify`, { method: "POST", body: form });
    const body = await response.json().catch(() => ({}));
    if (response.ok) return { ok: true, result: body };

    const detail = typeof body.detail === "string" ? body.detail : `Error ${response.status}`;
    return { ok: false, error: detail };
  } catch {
    return { ok: false, error: "Can't reach Nookmark. Is the backend running?" };
  }
}
