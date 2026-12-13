// Injected into the current tab when the user clicks the Nookmark icon.
// Flow: drag a box → screenshot + crop (stays on this computer) → preview → Confirm → results.
// Nothing leaves the browser until the user presses Confirm.
(() => {
  // Clicking the icon again closes the selector.
  if (window.__nookmark) {
    window.__nookmark.close();
    return;
  }

  const MIN_SIZE = 20; // px: ignore accidental clicks
  const host = document.createElement("div");
  host.style.cssText = "position:fixed;inset:0;z-index:2147483647;";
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

  // Pause videos so the frame you boxed is the frame that gets captured.
  document.querySelectorAll("video").forEach((v) => v.pause());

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
    showResult(reply.result, imageDataUrl, country);
  }

  async function saveItem(button, imageDataUrl, country, identification) {
    button.disabled = true;
    button.textContent = "Saving…";
    const reply = await chrome.runtime.sendMessage({ type: "save", imageDataUrl, country, identification });
    if (!reply?.ok) {
      button.disabled = false;
      button.textContent = "Save";
      return showError(reply?.error || "Couldn't save");
    }
    button.textContent = "Saved ✓";
  }

  function showResult({ identification: item, search_links: links }, imageDataUrl, country) {
    const details = [item.colour, item.material, item.style].filter(Boolean).join(" · ");
    panel.replaceChildren(
      el("div", { className: "name" }, item.item_name),
      el("div", { className: "muted" }, `${item.product_type}${item.brand ? ` · ${item.brand}` : ""}`),
      el("div", {}, details),
      item.found ? "" : el("p", { className: "error" }, "Not sure this is a product. Try a tighter box."),
      el("p", {}, "Search for it:"),
      el("div", { className: "row" }, ...links.filter(isSafeLink).map((l) =>
        el("a", { href: l.url, target: "_blank", rel: "noopener noreferrer" }, l.shop))),
      el("div", { className: "row" },
        el("button", {
          className: "primary",
          onclick: (e) => saveItem(e.currentTarget, imageDataUrl, country, item),
        }, "Save"),
        el("button", { onclick: reselect }, "Select another"),
        el("button", { onclick: close }, "Done"),
      ),
    );
    hint.textContent = "Drag again to select another item";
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
    panel.style.display = "none";
    box.style.display = "none";
    hint.textContent = "Drag a box around the item · Esc to cancel";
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

  // Small DOM helper. Text always goes in as text, never as HTML.
  function el(tag, props = {}, ...children) {
    const node = Object.assign(document.createElement(tag), props);
    node.append(...children.filter((c) => c !== "" && c != null));
    return node;
  }
})();
