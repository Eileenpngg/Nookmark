// Injected into the current tab when the user clicks the Nookmark icon.
// On a reel: drag a box → screenshot + crop (stays on this computer) → preview → Confirm →
// what the item is, with shop search links. Nothing leaves the browser until Confirm.
// On a shop's product page: save that product (its photo, price and link) for the item you
// found, onto a board. Items are only ever saved from a product page, never from a screenshot.
(() => {
  // Clicking the icon again closes the selector.
  if (window.__nookmark) {
    window.__nookmark.close();
    return;
  }

  const MIN_SIZE = 20; // px: ignore accidental clicks
  const host = document.createElement("div");
  // The host itself lets clicks through; only the drawing layer and panel catch them.
  host.style.cssText = "position:fixed;inset:0;z-index:2147483647;pointer-events:none;";
  const root = host.attachShadow({ mode: "closed" }); // page scripts can't reach inside
  // Styles via a constructed stylesheet: a <style> tag can be blocked by strict pages (CSP).
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(`
      * { box-sizing: border-box; font: 14px/1.4 system-ui, sans-serif; }
      .layer { position: fixed; inset: 0; cursor: crosshair; background: rgba(0,0,0,.25); }
      .box { position: fixed; border: 2px solid #fff; box-shadow: 0 0 0 9999px rgba(0,0,0,.45); display: none; }
      .hint, .panel { position: fixed; background: #fff; color: #222; border-radius: 10px;
        box-shadow: 0 6px 24px rgba(0,0,0,.3); }
      .hint { top: 16px; left: 50%; transform: translateX(-50%); padding: 8px 14px; }
      .layer, .panel { pointer-events: auto; }
      input { width: 100%; padding: 6px; border: 1px solid #ccc; border-radius: 6px; margin-top: 4px; }
      label { display: block; margin-top: 8px; }
      .panel { right: 16px; bottom: 16px; width: 320px; padding: 14px; display: none; cursor: default;
        max-height: 80vh; overflow: auto; }
      .panel img { max-width: 100%; max-height: 200px; display: block; margin: 0 auto 10px; border-radius: 6px; }
      .row { display: flex; gap: 8px; margin-top: 10px; }
      button, select { padding: 6px 12px; border-radius: 6px; border: 1px solid #ccc; background: #f6f6f6; cursor: pointer; }
      button.primary { background: #2f6b4f; color: #fff; border-color: #2f6b4f; }
      button:disabled { opacity: .5; cursor: default; }
      .name { font-weight: 600; font-size: 16px; }
      .muted { color: #666; }
      .error { color: #b00020; }
      a { color: #2f6b4f; }`);
  root.adoptedStyleSheets = [sheet];
  root.innerHTML = `
    <div class="layer"></div>
    <div class="box"></div>
    <div class="hint">Drag a box around the item · Esc to cancel</div>
    <div class="panel"></div>`;

  const layer = root.querySelector(".layer");
  const box = root.querySelector(".box");
  const hint = root.querySelector(".hint");
  const panel = root.querySelector(".panel");
  document.documentElement.append(host);

  function startSelect() {
    layer.style.display = "";
    hint.style.display = "";
    box.style.display = "none";
    panel.style.display = "none";
    hint.textContent = "Drag a box around the item · Esc to cancel";
    // Pause videos so the frame you boxed is the frame that gets captured.
    document.querySelectorAll("video").forEach((v) => v.pause());
  }

  let start = null;
  let rect = null;

  layer.addEventListener("pointerdown", (e) => {
    start = { x: e.clientX, y: e.clientY };
    rect = null;
    box.style.display = "block";
    panel.style.display = "none";
    updateBox(e);
  });
  layer.addEventListener("pointermove", (e) => start && updateBox(e));
  layer.addEventListener("pointerup", async (e) => {
    if (!start) return;
    updateBox(e);
    start = null;
    if (rect.width < MIN_SIZE || rect.height < MIN_SIZE) {
      box.style.display = "none";
      return;
    }
    await captureAndPreview();
  });

  function updateBox(e) {
    const x = Math.min(start.x, e.clientX);
    const y = Math.min(start.y, e.clientY);
    rect = { x, y, width: Math.abs(e.clientX - start.x), height: Math.abs(e.clientY - start.y) };
    Object.assign(box.style, { left: `${x}px`, top: `${y}px`, width: `${rect.width}px`, height: `${rect.height}px` });
  }

  async function captureAndPreview() {
    // Hide our overlay so it isn't in the screenshot, then wait for the page to repaint.
    host.style.display = "none";
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const shot = await chrome.runtime.sendMessage({ type: "capture" });
    host.style.display = "";
    if (!shot?.ok) return showError(shot?.error || "Screenshot failed");

    const cropped = await crop(shot.dataUrl, rect);
    showPreview(cropped);
  }

  async function crop(dataUrl, r) {
    const img = new Image();
    img.src = dataUrl;
    await img.decode();
    // Screenshot pixels vs page pixels differ on high-DPI screens and when zoomed.
    const scale = img.naturalWidth / window.innerWidth;
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(r.width * scale);
    canvas.height = Math.round(r.height * scale);
    canvas.getContext("2d").drawImage(
      img, r.x * scale, r.y * scale, canvas.width, canvas.height, 0, 0, canvas.width, canvas.height,
    );
    return canvas.toDataURL("image/jpeg", 0.92);
  }

  async function showPreview(imageDataUrl) {
    const { country } = await chrome.storage.local.get("country");
    panel.replaceChildren(
      el("img", { src: imageDataUrl, alt: "Selected item" }),
      el("label", {}, "Shopping in ", countrySelect(country)),
      el("div", { className: "row" },
        el("button", { className: "primary", id: "confirm", disabled: !country, onclick: () => send(imageDataUrl) }, "Confirm"),
        el("button", { onclick: reselect }, "Reselect"),
        el("button", { onclick: close }, "Cancel"),
      ),
    );
    panel.style.display = "block";
    hint.textContent = "Check the selection, then Confirm";
  }

  function countrySelect(current) {
    const select = el("select", {
      onchange: async () => {
        await chrome.storage.local.set({ country: select.value });
        panel.querySelector("#confirm").disabled = false;
      },
    },
      el("option", { value: "", disabled: true }, "Choose country"),
      el("option", { value: "MY" }, "Malaysia"),
      el("option", { value: "SG" }, "Singapore"),
    );
    select.value = current || "";
    return select;
  }

  async function send(imageDataUrl) {
    const { country } = await chrome.storage.local.get("country");
    panel.replaceChildren(el("p", { className: "muted" }, "Identifying…"));
    const reply = await chrome.runtime.sendMessage({ type: "identify", imageDataUrl, country });
    if (!reply?.ok) return showError(reply?.error || "Something went wrong");
    // Remembered by the service worker (not this page) until you save it from a product page.
    await chrome.runtime.sendMessage({ type: "rememberFind", imageDataUrl, country, identification: reply.result.identification });
    showResult(reply.result);
  }

  function showResult({ identification: item, search_links: links }) {
    const details = [item.colour, item.material, item.style].filter(Boolean).join(" · ");
    panel.replaceChildren(
      el("div", { className: "name" }, item.item_name),
      el("div", { className: "muted" }, `${item.product_type}${item.brand ? ` · ${item.brand}` : ""}`),
      el("div", {}, details),
      item.found ? "" : el("p", { className: "error" }, "Not sure this is a product. Try a tighter box."),
      el("p", {}, "Find it in a shop:"),
      el("div", { className: "row" }, ...links.filter(isSafeLink).map((l) =>
        el("a", { href: l.url, target: "_blank", rel: "noopener noreferrer" }, l.shop))),
      el("p", { className: "muted" },
        "Open the product you want, then click Nookmark on its page to save it with the shop's photo and price."),
      el("div", { className: "row" },
        el("button", { onclick: reselect }, "Select another"),
        el("button", { onclick: close }, "Done"),
      ),
    );
    hint.textContent = "Drag again to select another item";
  }

  // Fill the board list; the board used last time is picked first. The last choice,
  // "+ New board…", shows a name box to create one without leaving the reel.
  const NEW_BOARD = "new";

  async function loadBoards(select, newBoardRow) {
    const [reply, { boardId }] = await Promise.all([
      chrome.runtime.sendMessage({ type: "listBoards" }),
      chrome.storage.local.get("boardId"),
    ]);
    if (!reply?.ok) return; // saving without a board still works
    select.append(...reply.result.map((b) => el("option", { value: String(b.id) }, b.name)),
      el("option", { value: NEW_BOARD }, "+ New board…"));
    if (reply.result.some((b) => b.id === boardId)) select.value = String(boardId);

    let previous = select.value;
    select.addEventListener("change", () => {
      if (select.value !== NEW_BOARD) {
        previous = select.value;
        return;
      }
      const name = el("input", { maxLength: 80, placeholder: "Board name, e.g. Living Room" });
      Object.assign(name.style, { flex: "1", width: "auto", marginTop: "0" });
      const cancel = () => {
        select.value = previous;
        newBoardRow.style.display = "none";
      };
      const create = el("button", {
        className: "primary",
        onclick: async () => {
          if (!name.value.trim()) return name.focus();
          create.disabled = true;
          const made = await chrome.runtime.sendMessage({ type: "createBoard", name: name.value });
          create.disabled = false;
          if (!made?.ok) return alertInPanel(made?.error || "Couldn't create the board");
          const option = el("option", { value: String(made.result.id) }, made.result.name);
          select.insertBefore(option, select.lastElementChild); // keep "+ New board…" last
          select.value = previous = option.value;
          newBoardRow.style.display = "none";
        },
      }, "Create");
      name.addEventListener("keydown", (e) => {
        e.stopPropagation(); // typing here mustn't trigger the page's keyboard shortcuts
        if (e.key === "Enter") create.click();
      });
      newBoardRow.replaceChildren(name, create, el("button", { onclick: cancel }, "Cancel"));
      newBoardRow.style.display = "";
      name.focus();
    });
  }

  function showError(message) {
    panel.replaceChildren(
      el("p", { className: "error" }, message),
      el("div", { className: "row" }, el("button", { onclick: reselect }, "Try again"), el("button", { onclick: close }, "Cancel")),
    );
    panel.style.display = "block";
  }

  // Only open real web links, never javascript: or data: URLs.
  function isSafeLink(link) {
    try {
      return new URL(link.url).protocol === "https:";
    } catch {
      return false;
    }
  }

  function reselect() {
    startSelect();
  }

  // ---------- Attach mode: on a shop's product page ----------

  // Read the product shown on this page. Order: standard product data (JSON-LD),
  // then product meta tags, then microdata. Returns null if this isn't a product page.
  function readProduct() {
    let product = null;
    for (const script of document.querySelectorAll('script[type="application/ld+json"]')) {
      try {
        product = findProduct(JSON.parse(script.textContent));
      } catch {
        continue;
      }
      if (product) break;
    }
    const meta = (key) =>
      document.querySelector(`meta[property="${key}"], meta[name="${key}"]`)?.content?.trim();
    const offer = [product?.offers].flat()[0] || {};
    // One marked-up price = a product page. Several = a list of results (search or category page).
    const microPrices = document.querySelectorAll('[itemprop="price"]');
    const microPrice = microPrices.length === 1 ? microPrices[0] : null;
    const title = product?.name || meta("og:title") || "";
    const price = parsePrice(offer.price ?? offer.lowPrice ?? meta("product:price:amount")
      ?? meta("og:price:amount") ?? microPrice?.getAttribute("content") ?? microPrice?.textContent)
      ?? shopPagePrice();
    const currency = (offer.priceCurrency || meta("product:price:currency") || meta("og:price:currency")
      || document.querySelector('[itemprop="priceCurrency"]')?.getAttribute("content")
      || siteCurrency() || "").toUpperCase();
    const isProduct = Boolean(product) || meta("og:type") === "product" || price !== null;
    if (!isProduct || !title) return null;
    const canonical = document.querySelector('link[rel="canonical"]')?.href;
    const url = canonical?.startsWith("https://") ? canonical : location.href.split("#")[0];
    return { title: String(title).slice(0, 300), price, currency, url, image: productImage(product, meta) };
  }

  // The product photo: from the product data, else the page's share image. https only.
  function productImage(product, meta) {
    const first = [product?.image].flat()[0];
    const candidate = (typeof first === "string" ? first : first?.url) || meta("og:image");
    if (typeof candidate !== "string" || !candidate.trim()) return null;
    try {
      const url = new URL(candidate, location.href);
      return url.protocol === "https:" ? url.href : null;
    } catch {
      return null;
    }
  }

  // Shops that show the price only on the page, not in product data. Checked on real pages:
  // Lazada SG (Dec 2026). Only the main product's sale price, never the original price
  // or the "you may also like" prices further down.
  const SHOP_PRICE_ELEMENTS = [
    { host: /(^|\.)lazada\.(sg|com\.my)$/, selector: ".pdp-v2-product-price-content-salePrice-amount" },
  ];

  function shopPagePrice() {
    const shop = SHOP_PRICE_ELEMENTS.find((s) => s.host.test(location.hostname));
    if (!shop) return null;
    const prices = new Set([...document.querySelectorAll(shop.selector)]
      .map((e) => parsePrice(e.textContent)).filter((p) => p !== null));
    // The price can appear twice (e.g. a sticky header). Different values: don't guess.
    return prices.size === 1 ? [...prices][0] : null;
  }

  // When the page doesn't say, the shop's country site does.
  function siteCurrency() {
    const host = location.hostname;
    if (/(^|\.)(lazada|shopee)\.sg$/.test(host)) return "SGD";
    if (/(^|\.)(lazada|shopee)\.com\.my$/.test(host)) return "MYR";
    return null;
  }

  function findProduct(node) {
    if (Array.isArray(node)) return node.map(findProduct).find(Boolean) || null;
    if (!node || typeof node !== "object") return null;
    const types = [node["@type"]].flat();
    if (types.includes("Product")) return node;
    return findProduct(node["@graph"] || null);
  }

  // "S$1,299.00" → 1299, "14.9" → 14.9. Null if there's no usable number.
  function parsePrice(value) {
    if (value == null) return null;
    const number = parseFloat(String(value).replace(/[^\d.]/g, ""));
    return Number.isFinite(number) && number >= 0 ? number : null;
  }

  // On a product page: save it for the item you found in a reel.
  async function showProduct(product) {
    layer.style.display = "none";
    hint.style.display = "none";
    panel.replaceChildren(el("p", { className: "muted" }, "Loading…"));
    panel.style.display = "block";
    const reply = await chrome.runtime.sendMessage({ type: "getFind" });
    if (reply?.find) return showSaveProduct(product, reply.find);
    panel.replaceChildren(
      el("div", { className: "name" }, product.title),
      el("p", {}, "No recent find. Box the item in a reel first, then come back to this page to save it."),
      el("div", { className: "row" },
        el("button", { onclick: startSelect }, "Select an item on this page"),
        el("button", { onclick: close }, "Cancel")),
    );
  }

  function priceInputs(product, fallbackCurrency) {
    return {
      price: el("input", { type: "number", min: "0", step: "0.01", value: product.price ?? "", placeholder: "Type the price" }),
      currency: el("input", { value: product.currency || fallbackCurrency || "", maxLength: 3, placeholder: "SGD" }),
    };
  }

  // Checks the price and currency the user can edit. Returns null (and says why) if they're wrong.
  function readPrice(inputs) {
    const price = parsePrice(inputs.price.value);
    const currency = inputs.currency.value.trim().toUpperCase();
    if (price === null) return alertInPanel("Enter a price (numbers only)."), null;
    if (!/^[A-Z]{3}$/.test(currency)) return alertInPanel("Currency must be 3 letters, like SGD or MYR."), null;
    return { price: price.toFixed(2), currency };
  }

  function showSaveProduct(product, find) {
    const inputs = priceInputs(product, find.country === "MY" ? "MYR" : "SGD");
    const boardSelect = el("select", {}, el("option", { value: "" }, "No board"));
    const newBoardRow = el("div", { className: "row" });
    newBoardRow.style.display = "none";
    loadBoards(boardSelect, newBoardRow);
    const minutes = Math.max(1, Math.round((Date.now() - find.at) / 60000));
    panel.replaceChildren(
      product.image ? el("img", { src: product.image, alt: "" }) : "",
      el("div", { className: "name" }, product.title),
      el("p", { className: "muted" },
        `For the ${find.identification.item_name} you selected ${minutes} min ago`),
      el("label", {}, product.price == null ? "Price (not found on page: type it)" : "Price (from this page)", inputs.price),
      el("label", {}, "Currency", inputs.currency),
      el("label", {}, "Save to board", boardSelect),
      newBoardRow,
      el("div", { className: "row" },
        el("button", { className: "primary", onclick: (e) => saveProduct(e.currentTarget, product, inputs, boardSelect) }, "Save"),
        el("button", { onclick: close }, "Cancel"),
      ),
    );
  }

  async function saveProduct(button, product, inputs, boardSelect) {
    const priced = readPrice(inputs);
    if (!priced) return;
    const boardId = /^\d+$/.test(boardSelect.value) ? Number(boardSelect.value) : null;
    if (boardId) await chrome.storage.local.set({ boardId }); // offered first next time
    button.disabled = true;
    button.textContent = "Saving…";
    const reply = await chrome.runtime.sendMessage({
      type: "saveProduct", boardId, photoUrl: product.image,
      shop: { title: product.title, shop_url: product.url, ...priced },
    });
    if (!reply?.ok) {
      button.disabled = false;
      button.textContent = "Save";
      return alertInPanel(reply?.error || "Couldn't save");
    }
    const board = boardSelect.selectedOptions[0];
    panel.replaceChildren(
      el("p", {}, `Saved ✓ ${priced.currency} ${priced.price}${boardId ? ` to ${board.textContent}` : ""}`),
      el("p", { className: "muted" }, reply.photoError ? `Photo not saved: ${reply.photoError}` : "Product photo saved ✓"),
      el("div", { className: "row" }, el("button", { onclick: close }, "Done")),
    );
  }

  function alertInPanel(message) {
    panel.querySelector(".error")?.remove();
    panel.append(el("p", { className: "error" }, message));
  }

  function onKey(e) {
    if (e.key === "Escape") close();
  }
  document.addEventListener("keydown", onKey, true);

  function close() {
    document.removeEventListener("keydown", onKey, true);
    host.remove();
    delete window.__nookmark;
  }
  window.__nookmark = { close };

  // On a shop's product page, offer to save it; anywhere else, start box-selecting.
  const productOnPage = readProduct();
  if (productOnPage) showProduct(productOnPage);
  else startSelect();

  // Small DOM helper. Text always goes in as text, never as HTML.
  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter((c) => c !== "" && c != null));
    return node;
  }
})();
