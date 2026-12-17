// Service worker: the only part that takes screenshots and talks to the backend.
// The page script never gets the API address or makes network calls itself.

const API_URL = "http://localhost:8100";
const NO_TOKEN = "Add your access token first: right-click the Nookmark icon → Options.";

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

  if (message.type === "listItems") {
    request("GET", "/items").then(sendResponse);
    return true;
  }

  if (message.type === "attach") {
    const id = Number(message.itemId);
    if (!Number.isInteger(id) || id <= 0) {
      sendResponse({ ok: false, error: "Pick an item" });
      return false;
    }
    request("PATCH", `/items/${id}`, message.changes).then(sendResponse);
    return true;
  }

  if (message.type === "save") {
    // The page address comes from Chrome (sender.tab), not from the page itself.
    save(message.imageDataUrl, message.country, message.identification, sender.tab.url).then(sendResponse);
    return true;
  }
  return false;
});

async function save(imageDataUrl, country, identification, sourceUrl) {
  const form = new FormData();
  form.append("image", await (await fetch(imageDataUrl)).blob(), "screenshot.jpg");
  form.append("country", country);
  form.append("identification", JSON.stringify(identification));
  if (sourceUrl?.startsWith("http")) form.append("source_url", sourceUrl.slice(0, 2048));
  return post("/items/screenshot", form);
}

async function identify(imageDataUrl, country) {
  const form = new FormData();
  form.append("image", await (await fetch(imageDataUrl)).blob(), "screenshot.jpg");
  form.append("country", country);
  return post("/identify", form);
}

// POST a form to the backend.
function post(path, form) {
  return request("POST", path, form);
}

// Call the backend. A plain object body is sent as JSON, FormData as a form.
// Always resolves to { ok, result } or { ok: false, error }.
// The token is only ever read here, in the service worker, never by the page script.
async function request(method, path, body) {
  const { token } = await chrome.storage.local.get("token");
  if (!token) return { ok: false, error: NO_TOKEN };

  const options = { method, headers: { Authorization: `Bearer ${token}` } };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  try {
    const response = await fetch(`${API_URL}${path}`, options);
    if (response.status === 401) return { ok: false, error: `Token not accepted. ${NO_TOKEN}` };
    const data = await response.json().catch(() => ({}));
    if (response.ok) return { ok: true, result: data };

    const detail = typeof data.detail === "string" ? data.detail : `Error ${response.status}`;
    return { ok: false, error: detail };
  } catch {
    return { ok: false, error: "Can't reach Nookmark. Is the backend running?" };
  }
}
