// Service worker: the only part that takes screenshots and talks to the backend.
// The page script never gets the API address or makes network calls itself.

const API_URL = "http://localhost:8100";
const NO_TOKEN = "Log in first: right-click the Nookmark icon → Options.";
const OPTIONS_PAGE = chrome.runtime.getURL("options.html");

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
  if (sender.id !== chrome.runtime.id) return false;

  // Log-in and log-out come only from our own Options page.
  if (sender.url?.startsWith(OPTIONS_PAGE)) {
    if (message.type === "login") {
      logIn(String(message.email ?? ""), String(message.password ?? "")).then(sendResponse);
      return true;
    }
    if (message.type === "logout") {
      logOut().then(sendResponse);
      return true;
    }
    return false;
  }

  // Everything else only from our own content script, in a real tab.
  if (!sender.tab) return false;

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

  if (message.type === "listBoards") {
    request("GET", "/boards").then(sendResponse);
    return true;
  }

  if (message.type === "createBoard") {
    const name = String(message.name ?? "").trim().slice(0, 80);
    if (!name) {
      sendResponse({ ok: false, error: "Give the board a name" });
      return false;
    }
    request("POST", "/boards", { name }).then(sendResponse);
    return true;
  }

  if (message.type === "attachPhoto") {
    // The backend downloads it, and only from the shops' own image servers.
    const id = Number(message.itemId);
    const url = String(message.url ?? "");
    if (!Number.isInteger(id) || id <= 0 || !url.startsWith("https://")) {
      sendResponse({ ok: false, error: "No usable photo link" });
      return false;
    }
    request("POST", `/items/${id}/photo`, { url: url.slice(0, 2048) }).then(sendResponse);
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
    save(message.imageDataUrl, message.country, message.identification, sender.tab.url, message.boardId)
      .then(sendResponse);
    return true;
  }
  return false;
});

// The API returns a session token for the extension. It's kept in chrome.storage.local,
// which the pages you visit can't read.
async function logIn(email, password) {
  try {
    const response = await fetch(`${API_URL}/auth/login`, {
      method: "POST",
      credentials: "omit",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password, client: "extension" }),
    });
    const data = await response.json().catch(() => ({}));
    if (!response.ok || typeof data.token !== "string") {
      return { ok: false, error: typeof data.detail === "string" ? data.detail : `Error ${response.status}` };
    }
    await chrome.storage.local.set({ token: data.token, email: data.email });
    return { ok: true, email: data.email };
  } catch {
    return { ok: false, error: "Can't reach Nookmark. Is the backend running?" };
  }
}

// Ends the session on the server too, so a copied token stops working.
async function logOut() {
  await request("POST", "/auth/logout");
  await chrome.storage.local.remove(["token", "email"]);
  return { ok: true };
}

async function save(imageDataUrl, country, identification, sourceUrl, boardId) {
  const form = new FormData();
  form.append("image", await (await fetch(imageDataUrl)).blob(), "screenshot.jpg");
  form.append("country", country);
  form.append("identification", JSON.stringify(identification));
  if (sourceUrl?.startsWith("http")) form.append("source_url", sourceUrl.slice(0, 2048));
  if (Number.isInteger(boardId) && boardId > 0) form.append("board_id", String(boardId));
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

  // credentials "omit": never send the web app's login cookie along. The extension signs in
  // only with its own token, so a cookie can't stand in for a missing or ended log-in.
  const options = { method, credentials: "omit", headers: { Authorization: `Bearer ${token}` } };
  if (body instanceof FormData) options.body = body;
  else if (body !== undefined) {
    options.body = JSON.stringify(body);
    options.headers["Content-Type"] = "application/json";
  }
  try {
    const response = await fetch(`${API_URL}${path}`, options);
    if (response.status === 401) {
      await chrome.storage.local.remove(["token", "email"]); // expired or logged out elsewhere
      return { ok: false, error: `Your session ended. ${NO_TOKEN}` };
    }
    const data = await response.json().catch(() => ({}));
    if (response.ok) return { ok: true, result: data };

    const detail = typeof data.detail === "string" ? data.detail : `Error ${response.status}`;
    return { ok: false, error: detail };
  } catch {
    return { ok: false, error: "Can't reach Nookmark. Is the backend running?" };
  }
}
