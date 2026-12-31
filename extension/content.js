// Injected into the current tab when the user clicks the Nookmark icon.
// On a reel: drag a box → screenshot + crop (stays on this computer) → preview → Confirm →
// what the item is, the 3 closest Google Shopping matches from any shop, and the Shopee,
// Lazada and IKEA search links. Nothing leaves the browser until Confirm.
// On a shop's search page: the 3 results whose photo looks most like your screenshot.
// On a shop's product page: save that product (its photo, price and link) for the item you
// found, onto a board. Items are only ever saved from a product page, never from a screenshot.
(() => {
  // Clicking the icon again closes the selector.
  if (window.__nookmark) {
    window.__nookmark.close();
    return;
  }

  const MIN_SIZE = 20; // px: ignore accidental clicks
  const MAX_RESULTS = 30; // the backend's limit
  // From reader.js, injected just before this file.
  const { isShopSite, readSearchResults, parsePrice, siteCurrency } = globalThis.__nookmarkReader;
  const host = document.createElement("div");
  // The host itself lets clicks through; only the drawing layer and panel catch them.
  // all:initial and !important: the page's own styles apply to the host. Many Shopify shops
  // hide empty elements (div:empty), and to the page the host is empty.
  host.style.cssText = "all:initial;position:fixed;inset:0;z-index:2147483647;pointer-events:none;";
  const showHost = (shown) => host.style.setProperty("display", shown ? "block" : "none", "important");
  showHost(true);
  const root = host.attachShadow({ mode: "closed" }); // page scripts can't reach inside
  // Styles via a constructed stylesheet: a <style> tag can be blocked by strict pages (CSP).
  const sheet = new CSSStyleSheet();
  sheet.replaceSync(`
      * { box-sizing: border-box; }
      .hint, .panel { font: 14px/1.4 system-ui, sans-serif; }
      button, input, select { font: inherit; }
      .layer { position: fixed; inset: 0; cursor: crosshair; background: rgba(0,0,0,.25); }
      .box { position: fixed; border: 2px solid #fff; box-shadow: 0 0 0 9999px rgba(0,0,0,.45); display: none; }
      .hint, .panel { position: fixed; background: #fff; color: #222; border-radius: 10px;
        box-shadow: 0 6px 24px rgba(0,0,0,.3); }
      .hint { top: 16px; left: 50%; transform: translateX(-50%); padding: 8px 14px; }
      .layer, .panel, .hint button { pointer-events: auto; }
      .hint button { margin-left: 10px; }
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
      a { color: #2f6b4f; }
      .match { display: flex; gap: 10px; align-items: center; margin-top: 8px; padding: 8px;
        border: 1px solid #e3e3e3; border-radius: 8px; color: #222; text-decoration: none; }
      .match:hover, .match:focus { border-color: #2f6b4f; }
      .match img { width: 64px; height: 64px; max-height: none; object-fit: cover; margin: 0; flex: none; }
      .match .rank { flex: none; width: 22px; height: 22px; border-radius: 50%; background: #2f6b4f;
        color: #fff; display: grid; place-items: center; font-size: 12px; }
      .match > span:last-child { display: flex; flex-direction: column; min-width: 0; }
      .match .title { display: -webkit-box; -webkit-line-clamp: 2; -webkit-box-orient: vertical; overflow: hidden; }
      /* Results view */
      .panel.results { width: 360px; padding: 0; border-radius: 14px; border: 1px solid #e6e6e1;
        background: #fbfbf9; }
      .results .head { padding: 16px 16px 12px; background: #fff; border-bottom: 1px solid #eeeee9; }
      .eyebrow { font-size: 11px; letter-spacing: .08em; text-transform: uppercase; color: #2f6b4f; font-weight: 600; }
      .results .name { font-size: 18px; font-weight: 650; margin-top: 2px; text-transform: capitalize; }
      .chips { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
      .chip { font-size: 12px; padding: 2px 9px; border-radius: 999px; background: #eef4f0; color: #2f6b4f; }
      .results .body { padding: 12px 16px 16px; }
      .section-head { display: flex; justify-content: space-between; align-items: center; }
      .section-title { font-weight: 600; font-size: 13px; }
      .switch { display: flex; align-items: center; gap: 6px; margin: 0; font-size: 12px; color: #555; cursor: pointer; }
      .switch input { appearance: none; width: 30px; height: 18px; margin: 0; padding: 0; border: none;
        border-radius: 999px; background: #d6d6d0; position: relative; cursor: pointer; transition: background .15s; }
      .switch input::after { content: ""; position: absolute; top: 2px; left: 2px; width: 14px; height: 14px;
        border-radius: 50%; background: #fff; box-shadow: 0 1px 2px rgba(0,0,0,.25); transition: left .15s; }
      .switch input:checked { background: #2f6b4f; }
      .switch input:checked::after { left: 14px; }
      .switch input:disabled { opacity: .5; }
      .card { display: flex; gap: 12px; align-items: stretch; width: 100%; margin-top: 8px; padding: 8px;
        background: #fff; border: 1px solid #ebebe6; border-radius: 12px; text-align: left; color: #222;
        cursor: pointer; transition: box-shadow .15s, transform .15s, border-color .15s; }
      .card:hover, .card:focus-visible { border-color: #2f6b4f; box-shadow: 0 4px 14px rgba(0,0,0,.08);
        transform: translateY(-1px); outline: none; }
      .card:disabled { opacity: .6; transform: none; }
      .thumb { position: relative; flex: none; width: 76px; height: 76px; }
      .thumb img { width: 76px; height: 76px; max-height: none; margin: 0; object-fit: cover;
        border-radius: 9px; background: #f1f1ed; }
      .thumb .rank { position: absolute; top: -6px; left: -6px; width: 22px; height: 22px; border-radius: 50%;
        background: #2f6b4f; color: #fff; display: grid; place-items: center; font-size: 12px; font-weight: 600;
        border: 2px solid #fff; }
      .info { display: flex; flex-direction: column; justify-content: space-between; min-width: 0; flex: 1; }
      .info .title { font-size: 13px; line-height: 1.35; display: -webkit-box; -webkit-line-clamp: 2;
        -webkit-box-orient: vertical; overflow: hidden; }
      .price { font-size: 15px; font-weight: 700; color: #1d1d1b; }
      .price-row { display: flex; justify-content: space-between; align-items: baseline; gap: 8px; }
      .alike { font-size: 12px; font-weight: 600; color: #2f6b4f; white-space: nowrap; }
      .meta { display: flex; align-items: center; gap: 6px; flex-wrap: wrap; font-size: 12px; color: #777; }
      .badge { font-size: 11px; padding: 1px 7px; border-radius: 999px; background: #fdf1e1; color: #9a5b12; }
      .note { font-size: 12px; color: #888; margin: 8px 0 0; }
      .shops { margin: 4px 0 0 12px; padding-left: 10px; border-left: 2px solid #dfe9e3; }
      .shop { display: flex; justify-content: space-between; align-items: center; gap: 10px; width: 100%;
        margin-top: 4px; padding: 6px 10px; background: #fff; border: 1px solid #ebebe6; text-align: left; }
      .shop:hover, .shop:focus-visible { border-color: #2f6b4f; outline: none; }
      .shop .price { font-size: 13px; white-space: nowrap; }
      .skeleton { height: 94px; margin-top: 8px; border-radius: 12px;
        background: linear-gradient(90deg, #efefea 25%, #f7f7f3 50%, #efefea 75%); background-size: 200% 100%;
        animation: shimmer 1.2s infinite linear; }
      @keyframes shimmer { from { background-position: 200% 0; } to { background-position: -200% 0; } }
      .pills { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 8px; }
      .pill { font-size: 12px; padding: 4px 10px; border-radius: 999px; border: 1px solid #dcdcd5; background: #fff;
        color: #333; text-decoration: none; }
      .pill:hover { border-color: #2f6b4f; color: #2f6b4f; }
      button.pill { cursor: pointer; }
      .words { display: flex; gap: 6px; margin-top: 8px; }
      .words input { flex: 1; min-width: 0; margin: 0; font-size: 13px; }
      .words button { font-size: 13px; }
      .visual { margin-top: 10px; }
      .link-button { background: none; border: 0; padding: 2px 0; color: #2f6b4f; font-weight: 600; font-size: 13px;
        cursor: pointer; }
      .link-button:hover { text-decoration: underline; }
      .divider { height: 1px; background: #eeeee9; margin: 14px 0 10px; }
      .results .row button { flex: 1; }`);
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
    panel.classList.remove("results"); // the results view has its own layout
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
    showHost(false);
    await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
    const shot = await chrome.runtime.sendMessage({ type: "capture" });
    showHost(true);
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
    showResult(reply.result, country);
  }

  function showResult({ identification: item, search_links: links }, country) {
    const chips = [item.product_type, item.colour, item.material, item.style, item.brand]
      .filter(Boolean).map((text) => el("span", { className: "chip" }, text));
    const visual = visualSection();
    const google = googleSection(country, item.search_phrases, visual.run);
    panel.classList.add("results");
    panel.replaceChildren(
      el("div", { className: "head" },
        el("div", { className: "eyebrow" }, "Nookmark found"),
        el("div", { className: "name" }, item.item_name),
        el("div", { className: "chips" }, ...chips),
        item.found ? "" : el("p", { className: "error" }, "Not sure this is a product. Try a tighter box.")),
      el("div", { className: "body" },
        google.node,
        visual.node,
        el("div", { className: "divider" }),
        el("div", { className: "section-title" }, "Or search a shop"),
        el("div", { className: "pills" }, ...links.filter(isSafeLink).map((link) =>
          el("a", { className: "pill", href: link.url, target: "_blank", rel: "noopener noreferrer" }, `${link.shop} ↗`))),
        el("p", { className: "note" }, "Open the one you want, then click Nookmark on its page to save it."),
        el("div", { className: "row" },
          el("button", { onclick: reselect }, "Select another"),
          el("button", { className: "primary", onclick: close }, "Done"))),
    );
    hint.textContent = "Drag again to select another item";
    google.load();
  }

  // "S$1,212.00" / "RM 89.90": the currency the way shoppers there write it.
  function money(amount, currency) {
    const number = Number(amount).toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    return { SGD: `S$${number}`, MYR: `RM ${number}` }[currency] || `${currency} ${number}`;
  }

  // Google Shopping: the 3 results that look most like the item, from any shop. A switch
  // keeps only shops listing in your country's currency (switching reuses the same search).
  // The words searched are shown and can be changed, as the model can misread a logo or a
  // colour. Its other phrases are one click. New words cost a search.
  function googleSection(country, phrases, searchByPhoto) {
    const place = country === "MY" ? "Malaysia" : "Singapore";
    const list = el("div", {});
    const localOnly = el("input", { type: "checkbox", onchange: () => load() });
    let words; // what was searched last; undefined at first: the service worker picks them
    let original; // what it picked, so you can go back to it
    const input = el("input", { type: "text", maxLength: 100, ariaLabel: "Search words", placeholder: "What to search for" });
    const go = el("button", { onclick: () => search(input.value) }, "Search");
    const others = el("div", { className: "pills" });
    input.addEventListener("keydown", (e) => {
      if (e.key !== "Escape") e.stopPropagation(); // typing mustn't trigger the page's shortcuts
      if (e.key === "Enter" && !e.isComposing) search(input.value);
    });
    const same = (a, b) => a.trim().toLowerCase() === b.trim().toLowerCase();
    const search = (text) => {
      if (go.disabled) return; // one at a time
      if (text.trim().length < 2) return input.focus();
      words = text;
      load();
    };
    const busy = (on) => {
      for (const control of [localOnly, input, go, ...others.children]) control.disabled = on;
    };
    const showWords = (query) => {
      words = input.value = query;
      original ??= query;
      const rest = [original, ...(phrases || [])].filter((p, i, all) => p.trim().length >= 2 && !same(p, query)
        && all.findIndex((q) => same(p, q)) === i);
      others.replaceChildren(...rest.map((p) => el("button", { className: "pill", onclick: () => search(p) }, p)));
    };
    const node = el("div", {},
      el("div", { className: "section-head" },
        el("span", { className: "section-title" }, "Closest matches"),
        el("label", { className: "switch", title: `Only shops listing in ${place}'s currency` },
          localOnly, `${place} shops only`)),
      el("div", { className: "words" }, input, go),
      others,
      list);
    const say = (text) => list.replaceChildren(el("p", { className: "note" }, text));
    const load = async () => {
      busy(true);
      list.replaceChildren(...[1, 2, 3].map(() => el("div", { className: "skeleton" })));
      const reply = await chrome.runtime.sendMessage({ type: "googleMatches", localOnly: localOnly.checked, words });
      if (typeof reply?.query === "string") showWords(reply.query);
      busy(false);
      if (!reply?.ok) return say(reply?.error || "Couldn't search");
      const { matches, found, local, weak } = reply.result;
      if (!matches.length) {
        if (localOnly.checked && found) return say(`None of the ${found} results are listed in ${place}'s currency.`);
        say("No matches found by name.");
        return searchByPhoto(); // nothing to pick from: look by photo instead
      }
      list.replaceChildren(...matches.map(googleMatch),
        el("p", { className: "note" }, `Ranked from ${localOnly.checked ? local : found} Google Shopping results.`));
      // Not for the local switch: it only hides shops, so it shouldn't spend a photo search.
      if (weak && !localOnly.checked) searchByPhoto("These don't look very close, so Nookmark searched by photo too.");
    };
    return { node, load };
  }

  // Visual search (Google Lens): products that look like the screenshot, for when the name
  // search missed. Runs once per item: on "None of these", or by itself when the name search
  // found nothing or nothing that looks close (the backend decides: VISUAL_AUTO_BELOW). It
  // sends the screenshot to Google, so only when asked or needed. `why`: shown if it ran by itself.
  function visualSection() {
    const list = el("div", {});
    const ask = el("button", { className: "link-button", onclick: () => run() }, "None of these? Search by photo");
    const node = el("div", { className: "visual" }, ask, list);
    let started = false;
    const say = (text) => list.replaceChildren(el("p", { className: "note" }, text));
    const run = async (why) => {
      if (started) return;
      started = true;
      ask.remove();
      list.replaceChildren(el("div", { className: "section-head" }, el("span", { className: "section-title" }, "Found by photo")),
        ...[1, 2, 3].map(() => el("div", { className: "skeleton" })));
      const reply = await chrome.runtime.sendMessage({ type: "visualMatches" });
      if (!reply?.ok) return say(reply?.error || "Couldn't search by photo");
      if (why) node.prepend(el("p", { className: "note" }, why)); // only once it really has
      const { matches, found } = reply.result;
      if (!matches.length) return say("Nothing that looks like it in shops. Try the shop searches below.");
      list.replaceChildren(el("div", { className: "section-head" }, el("span", { className: "section-title" }, "Found by photo")),
        ...matches.map(visualMatch), el("p", { className: "note" }, `From ${found} shops Google Lens found by photo.`));
    };
    return { node, run };
  }

  // One visual match. Lens gives the shop's own page; it opens in a new tab. Most have no
  // price in Lens (only one in your country's currency is shown): the shop's page has it.
  function visualMatch(match) {
    const meta = el("span", { className: "meta" }, el("span", {}, match.source));
    const card = el("button", {
      className: "card",
      onclick: async () => {
        card.disabled = true;
        const reply = await chrome.runtime.sendMessage({ type: "openVisualMatch", rank: match.rank });
        card.disabled = false;
        if (!reply?.ok) meta.replaceChildren(el("span", { className: "error" }, reply?.error || "Couldn't open it"));
      },
    },
    el("span", { className: "thumb" }, el("img", { src: match.image, alt: "" }),
      el("span", { className: "rank" }, String(match.rank))),
    el("span", { className: "info" },
      el("span", { className: "title" }, match.title),
      el("span", { className: "price" }, match.price == null ? "Price on its page" : money(match.price, match.currency)),
      meta));
    return card;
  }

  // "From S$40.00" when the shop lists it at several prices (sizes or options).
  function shopPrice(shop, currency) {
    if (shop.price == null) return "Price on its page";
    return `${shop.price_varies ? "From " : ""}${money(shop.price, currency)}`;
  }

  // "83% alike": how much CLIP finds the product photo looks like the screenshot. Not the
  // chance that it's the same product (a wrong one of the same kind often gets 80% or more),
  // and not the order: that also counts the description and the brand.
  function alike(score) {
    if (typeof score !== "number" || !Number.isFinite(score)) return "";
    return el("span", { className: "alike", title: "How much the photos look alike. Not how likely it is the same product." },
      `${Math.round(Math.min(1, Math.max(0, score)) * 100)}% alike`);
  }

  function overseasBadge(shop) {
    return shop.local ? "" : el("span", { className: "badge", title: "The shop lists it in another currency: often an overseas shop" },
      `Listed as ${shop.original_price}`);
  }

  // One Google match: a product, and every shop in the results that lists it. One shop: the
  // card opens it. Several: the card shows the lowest price found and opens the list of shops.
  function googleMatch(match) {
    const { shops } = match;
    const several = shops.length > 1;
    const meta = el("span", { className: "meta" },
      ...(several ? [el("span", {}, `${shops.length} shops · compare`)] : [el("span", {}, match.source), overseasBadge(match)]));
    const list = el("div", { className: "shops", hidden: true }, ...(several ? shops.map((shop) => shopRow(match, shop)) : []),
      el("p", { className: "note" }, "Lowest listed first. Size, option and delivery can change the price."));
    const card = el("button", {
      className: "card",
      onclick: () => {
        if (!several) return openShop(match, shops[0], card, meta);
        list.hidden = !list.hidden;
        card.setAttribute("aria-expanded", String(!list.hidden));
      },
    },
    el("span", { className: "thumb" }, el("img", { src: match.image, alt: "" }),
      el("span", { className: "rank" }, String(match.rank))),
    el("span", { className: "info" },
      el("span", { className: "title" }, match.title),
      el("span", { className: "price-row" },
        el("span", { className: "price" }, several && match.price != null
          ? `From ${money(match.price, match.currency)}` : shopPrice(match, match.currency)),
        alike(match.photo_score)),
      meta));
    if (!several) return card;
    card.setAttribute("aria-expanded", "false");
    return el("div", {}, card, list);
  }

  function shopRow(match, shop) {
    const meta = el("span", { className: "meta" }, el("span", {}, shop.source), overseasBadge(shop));
    const row = el("button", { className: "shop", onclick: () => openShop(match, shop, row, meta) },
      meta, el("span", { className: "price" }, shopPrice(shop, match.currency)));
    return row;
  }

  // Opens the shop's own page in a new tab. Its link is looked up now: that costs a search.
  async function openShop(match, shop, button, meta) {
    button.disabled = true;
    const reply = await chrome.runtime.sendMessage({
      type: "openGoogleMatch", productId: shop.product_id, source: shop.source, rank: match.rank, image: match.image });
    button.disabled = false;
    if (!reply?.ok) meta.replaceChildren(el("span", { className: "error" }, reply?.error || "Couldn't open it"));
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
    panel.classList.remove("results");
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
    const dataPrice = parsePrice(offer.price ?? offer.lowPrice ?? meta("product:price:amount")
      ?? meta("og:price:amount") ?? microPrice?.getAttribute("content") ?? microPrice?.textContent)
      ?? shopPagePrice();
    const currency = (offer.priceCurrency || meta("product:price:currency") || meta("og:price:currency")
      || document.querySelector('[itemprop="priceCurrency"]')?.getAttribute("content")
      || siteCurrency() || "").toUpperCase();
    const isProduct = Boolean(product) || meta("og:type") === "product" || dataPrice !== null;
    // Only with a known currency: "$" alone could be several.
    const price = dataPrice ?? (isProduct && currency ? priceByHeading() : null);
    if (!isProduct || !title) return null;
    const canonical = document.querySelector('link[rel="canonical"]')?.href;
    const url = canonical?.startsWith("https://") ? canonical : location.href.split("#")[0];
    return { title: String(title).slice(0, 300), price, currency, url, image: productImage(product, meta) };
  }

  // A page that doesn't say it's a product (e.g. "call us for the price"), when you say it is:
  // you opened it from a match, or clicked "Save this page". Its heading is the name.
  function readAnyPage() {
    const meta = (key) => document.querySelector(`meta[property="${key}"], meta[name="${key}"]`)?.content?.trim();
    const headings = document.querySelectorAll("h1");
    const heading = headings.length === 1 ? headings[0].textContent.trim().replace(/\s+/g, " ") : "";
    const title = heading || meta("og:title") || document.title.trim() || location.hostname;
    return { title: title.slice(0, 300), price: null, currency: siteCurrency() || "",
      url: location.href.split("#")[0], image: productImage(null, meta) };
  }

  async function offerThisPage() {
    if (!location.href.startsWith("https://")) return; // the backend keeps https shop links only
    const reply = await chrome.runtime.sendMessage({ type: "getFind" });
    if (!reply?.find || start || panel.style.display === "block" || !host.isConnected) return; // already boxing
    if (reply.page === "picked") return showProduct(readAnyPage());
    if (reply.page === "elsewhere") {
      hint.append(el("button", { onclick: () => showProduct(readAnyPage()) }, "Save this page instead"));
    }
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

  // The price shown with the product's name, when the product data leaves it out (some Shopify
  // shops). Looks in the smallest part of the page that holds the heading and a price, so
  // "you may also like" prices don't count. Crossed-out and hidden ones are skipped. Several
  // different prices, or a range: don't guess.
  function priceByHeading() {
    const prices = new Set();
    for (const heading of document.querySelectorAll("h1")) {
      if (!isShown(heading)) continue;
      let part = heading.parentElement;
      for (let i = 0; i < 5 && part && part !== document.body; i++, part = part.parentElement) {
        const found = [...part.querySelectorAll('[class*="price" i], [class*="price" i] *')]
          .filter((e) => !e.children.length && isShown(e) && !e.closest('del, s, strike, [class*="compare" i], [class*="was" i]'))
          .map((e) => e.textContent.trim()).filter((t) => /\d/.test(t));
        if (!found.length) continue;
        // The whole text is one price. "7.600,00 €" isn't read: it could be taken for 7.6.
        const isPrice = (t) => t.length <= 20 && /^[^\d.,]*(\d{1,3}(,\d{3})+|\d+)(\.\d{2})?[^\d.,]*$/.test(t) && /[$£€]|RM|[A-Z]{3}/.test(t);
        if (!found.every(isPrice)) return null; // a range or something unclear: look no further
        found.forEach((t) => prices.add(parsePrice(t)));
        break;
      }
    }
    return prices.size === 1 ? [...prices][0] : null;
  }

  function isShown(element) {
    return element.checkVisibility ? element.checkVisibility({ visibilityProperty: true }) : true;
  }

  function findProduct(node) {
    if (Array.isArray(node)) return node.map(findProduct).find(Boolean) || null;
    if (!node || typeof node !== "object") return null;
    const types = [node["@type"]].flat();
    if (types.includes("Product")) return node;
    return findProduct(node["@graph"] || null);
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
  // An empty price is fine: some shops only give one if you ask.
  function readPrice(inputs) {
    const price = parsePrice(inputs.price.value);
    const currency = inputs.currency.value.trim().toUpperCase();
    const empty = !inputs.price.value.trim() && !inputs.price.validity?.badInput; // "abc" also reads as ""
    if (price === null && !empty) return alertInPanel("Enter a price (numbers only), or leave it empty."), null;
    if (!/^[A-Z]{3}$/.test(currency)) return alertInPanel("Currency must be 3 letters, like SGD or MYR."), null;
    return { price: price === null ? null : price.toFixed(2), currency };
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
      el("label", {}, product.price == null ? "Price (not found on page: type it, or leave empty)" : "Price (from this page)", inputs.price),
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
      el("p", {}, `Saved ✓ ${priced.price ? `${priced.currency} ${priced.price}` : "without a price"}${boardId ? ` to ${board.textContent}` : ""}`),
      el("p", { className: "muted" }, reply.photoError ? `Photo not saved: ${reply.photoError}` : "Product photo saved ✓"),
      el("div", { className: "row" }, el("button", { onclick: close }, "Done")),
    );
  }

  async function showSearch(results) {
    layer.style.display = "none";
    hint.style.display = "none";
    panel.replaceChildren(el("p", { className: "muted" }, "Loading…"));
    panel.style.display = "block";
    const reply = await chrome.runtime.sendMessage({ type: "getFind" });
    if (!reply?.find) {
      return panel.replaceChildren(
        el("p", {}, "No recent find. Box the item in a reel first, then come back to these results."),
        el("div", { className: "row" },
          el("button", { onclick: startSelect }, "Select an item on this page"),
          el("button", { onclick: close }, "Cancel")),
      );
    }
    const item = reply.find.identification.item_name;
    panel.replaceChildren(el("p", { className: "muted" },
      `Comparing ${results.length} results with your ${item}…`));
    const ranked = await chrome.runtime.sendMessage({ type: "rankResults", candidates: results });
    if (!ranked?.ok) return showError(ranked?.error || "Couldn't compare the results");

    const { matches, compared } = ranked.result;
    const viewMore = el("div", { className: "row" },
      el("button", { className: "primary", onclick: close }, "View more results"));
    if (!matches.length) {
      return panel.replaceChildren(
        el("p", {}, "Couldn't load the photos of these results to compare them."),
        el("p", { className: "muted" }, "Open a product yourself, then click Nookmark on its page to save it."),
        viewMore,
      );
    }
    panel.replaceChildren(
      el("div", { className: "name" }, `Closest to your ${item}`),
      el("p", { className: "muted" }, `By photo, out of ${compared} results on screen.`),
      ...matches.filter(isSafeLink).map(matchLink),
      el("p", { className: "muted" },
        "Not here? Scroll for more results and click Nookmark to compare again, "
        + "or open any product and click Nookmark on its page to save it."),
      viewMore,
    );
  }

  // On a shop's search page: opens the product page in this tab. Remembers which match it
  // was, so saving it there can record that Nookmark's ranking found it.
  function matchLink(match) {
    const open = async (e) => {
      e.preventDefault();
      await chrome.runtime.sendMessage({ type: "pickMatch", url: match.url, rank: match.rank });
      location.assign(match.url);
    };
    const price = match.price == null ? "Price on its page" : `${match.currency} ${match.price}`;
    return el("a", { className: "match", href: match.url, onclick: open },
      el("span", { className: "rank" }, String(match.rank)),
      el("img", { src: match.image, alt: "" }),
      el("span", {}, el("span", { className: "title" }, match.title), el("span", { className: "muted" }, price), alike(match.photo_score)),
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

  // On a shop's product page, offer to save it; on its search results, compare them;
  // anywhere else, start box-selecting.
  const productOnPage = readProduct();
  const resultsOnPage = !productOnPage && isShopSite() ? readSearchResults(MAX_RESULTS) : [];
  if (productOnPage) showProduct(productOnPage);
  else if (resultsOnPage.length >= 2) showSearch(resultsOnPage);
  else {
    startSelect();
    offerThisPage();
  }

  // Small DOM helper. Text always goes in as text, never as HTML.
  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter((c) => c !== "" && c != null));
    return node;
  }
})();
