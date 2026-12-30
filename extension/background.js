// Service worker: the only part that takes screenshots and talks to the backend.
// The page script never gets the API address or makes network calls itself.

const API_URL = "http://localhost:8100";
const NO_TOKEN = "Log in first: right-click the Nookmark icon → Options.";
const OPTIONS_PAGE = chrome.runtime.getURL("options.html");

// Clicking the toolbar icon grants activeTab for this tab, then we inject the selector.
chrome.action.onClicked.addListener(async (tab) => {
  try {
    await chrome.scripting.executeScript({ target: { tabId: tab.id }, files: ["reader.js", "content.js"] });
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

  if (message.type === "rememberFind") {
    // The reel's address comes from Chrome (sender.tab), not from the page itself.
    rememberFind({ ...message, sourceUrl: sender.tab.url }).then(sendResponse);
    return true;
  }

  if (message.type === "getFind") {
    getFind().then((find) => sendResponse({ ok: true, find: find && summary(find) }));
    return true;
  }

  if (message.type === "rankResults") {
    rankResults(message.candidates).then(sendResponse);
    return true;
  }

  if (message.type === "googleMatches") {
    googleMatches(message).then(sendResponse);
    return true;
  }

  if (message.type === "openGoogleMatch") {
    openGoogleMatch(message, sender).then(sendResponse);
    return true;
  }

  if (message.type === "visualMatches") {
    visualMatches().then(sendResponse);
    return true;
  }

  if (message.type === "openVisualMatch") {
    openVisualMatch(message, sender).then(sendResponse);
    return true;
  }

  if (message.type === "pickMatch") {
    pickMatch(message).then(sendResponse);
    return true;
  }

  if (message.type === "saveProduct") {
    saveProduct(message).then(sendResponse);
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

// The latest find (screenshot + what it is), kept until it's saved from a product page.
// chrome.storage.session: in memory only, cleared when Chrome closes, and not readable by
// page scripts. Only the service worker reads it, so a shop's page never gets the screenshot.
const FIND_MINUTES = 120;

async function rememberFind({ imageDataUrl, country, identification, sourceUrl }) {
  if (typeof imageDataUrl !== "string" || !imageDataUrl.startsWith("data:image/")) {
    return { ok: false, error: "No screenshot" };
  }
  const source = typeof sourceUrl === "string" && sourceUrl.startsWith("https://") ? sourceUrl.slice(0, 2048) : null;
  await chrome.storage.session.set({ find: { imageDataUrl, country, identification, sourceUrl: source, at: Date.now() } });
  return { ok: true };
}

async function getFind() {
  const { find } = await chrome.storage.session.get("find");
  if (!find) return null;
  if (Date.now() - find.at > FIND_MINUTES * 60_000) {
    await chrome.storage.session.remove("find");
    return null;
  }
  return find;
}

// What the product page panel needs: not the screenshot itself.
const summary = (find) => ({ identification: find.identification, country: find.country, at: find.at });

// Compare the results on a shop's search page with the screenshot. The screenshot goes from
// here to the backend; the shop's page never sees it.
const MAX_CANDIDATES = 30;

async function rankResults(candidates) {
  const find = await getFind();
  if (!find) return { ok: false, error: "That find has expired. Box the item in the reel again." };
  if (!Array.isArray(candidates) || candidates.length === 0) {
    return { ok: false, error: "No results found on this page" };
  }
  const form = new FormData();
  form.append("image", await (await fetch(find.imageDataUrl)).blob(), "screenshot.jpg");
  form.append("candidates", JSON.stringify(candidates.slice(0, MAX_CANDIDATES)));
  const description = describe(find.identification);
  if (description) form.append("description", description); // e.g. "cream ceramic Vase"
  return post("/matches", form);
}

// What was identified, in a few words, so the ranking also favours photos of that kind of
// item (not just whatever else was in the box).
function describe(identification) {
  const parts = [identification?.colour, identification?.material, identification?.item_name];
  return parts.filter((p) => typeof p === "string" && p.trim()).join(" ").slice(0, 200);
}

// What to search Google Shopping for: the most detailed search phrase ("green ceramic bubble
// vase"), not the short item name ("glass vase"), which suits a shop's own search better. Falls
// back to the name. Opening a match looks it up in the cached search by this same text.
function googleQuery(identification) {
  const phrase = identification?.search_phrases?.[0];
  if (typeof phrase === "string" && phrase.trim().length >= 2) return phrase.trim().slice(0, 100);
  return identification.item_name;
}

// ---------- Top matches straight after identifying, in the reel's panel ----------
// The backend searches Google Shopping for the item (in your country) and ranks the results
// by photo and description. Names, shops and prices are Google's listing.
async function googleMatches({ localOnly }) {
  const find = await getFind();
  if (!find) return { ok: false, error: "That find has expired. Box the item in the reel again." };
  const form = new FormData();
  form.append("image", await (await fetch(find.imageDataUrl)).blob(), "screenshot.jpg");
  form.append("query", googleQuery(find.identification));
  form.append("country", find.country);
  const description = describe(find.identification);
  if (description) form.append("description", description);
  form.append("local_only", localOnly ? "true" : "false");
  const ranked = await post("/shopping/matches", form);
  // To see this: chrome://extensions → Nookmark → "service worker" → Console.
  if (ranked.ok) console.info("Nookmark Google matches:", ranked.result.matches.map(
    (m) => `${m.score} (photo ${m.photo_score}, text ${m.text_score}) ${m.source}: ${m.title}`));
  return ranked;
}

// Open one of the Google matches on its shop's own site. Google lists only its own page;
// the backend looks up the shop's link (that costs a search, so only when you open one).
async function openGoogleMatch({ productId, source, rank, image }, sender) {
  const find = await getFind();
  if (!find) return { ok: false, error: "That find has expired. Box the item in the reel again." };
  if (typeof productId !== "string" || !/^\d{1,30}$/.test(productId)) return { ok: false, error: "Not a match" };
  if (!Number.isInteger(rank) || rank < 1 || rank > 3) return { ok: false, error: "Not a match" };
  const form = new FormData();
  form.append("query", googleQuery(find.identification));
  form.append("country", find.country);
  form.append("product_id", productId);
  if (typeof source === "string" && source) form.append("source", source); // shops can share a product
  const reply = await post("/shopping/link", form);
  if (!reply.ok) return reply;
  const url = reply.result.url;
  if (typeof url !== "string" || !url.startsWith("https://")) return { ok: false, error: "No shop link" };
  // Remember the pick: saving that product records that Nookmark found it, and if the shop's
  // own photo can't be used, Google's photo of it is.
  const photo = typeof image === "string" && image.startsWith("https://") ? image.slice(0, 2048) : null;
  await chrome.storage.session.set({ find: { ...find, picked: { key: productKey(url), rank, photo, step: "ranked" } } });
  await chrome.tabs.create({ url, windowId: sender.tab.windowId, openerTabId: sender.tab.id });
  return { ok: true };
}

// ---------- Visual search: products that look like the screenshot (Google Lens) ----------
// The backend sends the screenshot to Google Lens (through SerpApi) once per screenshot, so
// asking again for the same item is free.
async function visualMatches() {
  const find = await getFind();
  if (!find) return { ok: false, error: "That find has expired. Box the item in the reel again." };
  const form = new FormData();
  form.append("image", await (await fetch(find.imageDataUrl)).blob(), "screenshot.jpg");
  form.append("country", find.country);
  const found = await post("/shopping/visual", form);
  if (!found.ok) return found;
  console.info("Nookmark visual matches:", found.result.matches.map((m) => `${m.source}: ${m.title}`));
  // Kept here, so opening one goes only to a link the backend returned (not whatever the
  // page asks for).
  const visual = found.result.matches.map(({ link, image }) => ({ link, image }));
  await chrome.storage.session.set({ find: { ...find, visual } });
  return found;
}

// Open a visual match by its rank: Lens already gives the shop's own page, so no lookup.
async function openVisualMatch({ rank }, sender) {
  const find = await getFind();
  if (!find) return { ok: false, error: "That find has expired. Box the item in the reel again." };
  const match = Number.isInteger(rank) && rank >= 1 && rank <= 3 ? find.visual?.[rank - 1] : null;
  if (typeof match?.link !== "string" || !match.link.startsWith("https://")) return { ok: false, error: "Not a match" };
  const photo = typeof match.image === "string" && match.image.startsWith("https://") ? match.image : null;
  await chrome.storage.session.set({ find: { ...find, picked: { key: productKey(match.link), rank, photo, step: "visual" } } });
  await chrome.tabs.create({ url: match.link, windowId: sender.tab.windowId, openerTabId: sender.tab.id });
  return { ok: true };
}

// One shop product, however its link is written: shops add tracking bits and the search
// page link can differ from the product page's own address.
function productKey(url) {
  let u;
  try {
    u = new URL(url);
  } catch {
    return null;
  }
  const shopee = u.pathname.match(/-i\.(\d+)\.(\d+)/) || u.pathname.match(/^\/product\/(\d+)\/(\d+)/);
  if (/(^|\.)shopee\./.test(u.hostname) && shopee) return `shopee:${shopee[1]}.${shopee[2]}`;
  const lazada = u.pathname.match(/-i(\d+)(?:-s\d+)?\.html/);
  if (/(^|\.)lazada\./.test(u.hostname) && lazada) return `lazada:${lazada[1]}`;
  const ikea = u.pathname.match(/\/p\/[^/]*?-(s?\d{8})\/?$/);
  if (/(^|\.)ikea\.com$/.test(u.hostname) && ikea) return `ikea:${ikea[1]}`;
  return `${u.hostname}${u.pathname}`.replace(/\/$/, "");
}

// The user opened one of our top matches: remember which, so saving it can record that
// Nookmark's ranking found it (for accuracy stats).
async function pickMatch({ url, rank }) {
  const find = await getFind();
  const key = typeof url === "string" ? productKey(url) : null;
  if (!find || !key || !Number.isInteger(rank) || rank < 1 || rank > 3) return { ok: false };
  await chrome.storage.session.set({ find: { ...find, picked: { key, rank, step: "ranked" } } });
  return { ok: true };
}

async function saveProduct({ boardId, photoUrl, shop }) {
  const find = await getFind();
  if (!find) return { ok: false, error: "That find has expired. Box the item in the reel again." };

  const form = new FormData();
  form.append("image", await (await fetch(find.imageDataUrl)).blob(), "screenshot.jpg");
  form.append("country", find.country);
  form.append("identification", JSON.stringify(find.identification));
  if (find.sourceUrl) form.append("source_url", find.sourceUrl); // the reel it was found in
  if (Number.isInteger(boardId) && boardId > 0) form.append("board_id", String(boardId));
  for (const key of ["title", "price", "currency", "shop_url"]) {
    if (typeof shop?.[key] === "string" && shop[key]) form.append(key, shop[key].slice(0, 2048));
  }
  // Ranked / visual: it's the product the user opened from our text-search or visual-search
  // matches. Manual: they found it.
  const picked = find.picked && find.picked.key === productKey(shop?.shop_url);
  form.append("match_step", picked ? (find.picked.step === "visual" ? "visual" : "ranked") : "manual");
  if (picked) form.append("match_rank", String(find.picked.rank));
  const saved = await post("/items/screenshot", form);
  if (!saved.ok) return saved;
  await chrome.storage.session.remove("find"); // saved: don't offer it again

  // The backend downloads the photo, and only from known image servers (Shopee, Lazada,
  // IKEA, Google Shopping). Other shops' photos are refused: then, if this is the Google
  // match you opened (text or visual search), Google's photo of the same product is used instead.
  const addPhoto = (url) => request("POST", `/items/${saved.result.id}/photo`, { url: url.slice(0, 2048) });
  let photoError = "No product photo on this page.";
  if (typeof photoUrl === "string" && photoUrl.startsWith("https://")) {
    const photo = await addPhoto(photoUrl);
    photoError = photo.ok ? null : photo.error;
  }
  if (photoError && picked && find.picked.photo) {
    const photo = await addPhoto(find.picked.photo);
    if (photo.ok) photoError = null;
  }
  return { ok: true, item: saved.result, photoError };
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
