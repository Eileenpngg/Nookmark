// Reads a shop's search results and prices on the page you're on. Injected before
// content.js, which uses it. Nothing here talks to the network.
(() => {
  if (globalThis.__nookmarkReader) return; // already injected into this page

  // Product links on the shops we compare. Shapes seen on real pages (Dec 2026):
  // Lazada /products/…-i2048175532.html, IKEA /sg/en/p/…-40322174/, Shopee /…-i.<shop>.<item>.
  // The page layout differs per shop and changes often, so results are found by their links,
  // not by the shop's class names: a result is a product link with a photo next to it.
  const SHOP_PRODUCT_LINKS = [
    { host: /(^|\.)shopee\.(sg|com\.my)$/, path: /-i\.\d+\.\d+|^\/product\/\d+\/\d+/ },
    { host: /(^|\.)lazada\.(sg|com\.my)$/, path: /^\/products\/.*-i\d+(-s\d+)?\.html$/ },
    { host: /(^|\.)ikea\.com$/, path: /^\/(sg|my)\/[a-z]{2}\/p\/[^/]+-s?\d{8}\/?$/ },
  ];
  const PRICE = /(RM|S\$|\$)\s*(\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?|\d+(?:\.\d{1,2})?)/;

  const isShopSite = () => SHOP_PRODUCT_LINKS.some((s) => s.host.test(location.hostname));

  // The product page a link goes to, without tracking bits. Null if it's not a product link.
  function productLink(anchor) {
    let url;
    try {
      url = new URL(anchor.getAttribute("href"), location.href);
    } catch {
      return null;
    }
    if (url.protocol !== "https:") return null;
    const shop = SHOP_PRODUCT_LINKS.find((s) => s.host.test(url.hostname) && s.path.test(url.pathname));
    return shop ? url.origin + url.pathname : null;
  }

  // Why product links were left out at the last read (no photo or no name found), for the console.
  let skipped = { noPhoto: 0, noName: 0, sample: null };

  // The results on screen, in the shop's own order, at most `max`. Only ones whose photo
  // link is there yet: scrolling loads more.
  function readSearchResults(max) {
    const anchorsByLink = new Map();
    for (const anchor of document.querySelectorAll("a[href]")) {
      const link = productLink(anchor);
      if (link && !anchorsByLink.has(link)) anchorsByLink.set(link, anchor);
    }
    const results = [];
    skipped = { noPhoto: 0, noName: 0, sample: null };
    for (const [url, anchor] of anchorsByLink) {
      const card = productCard(anchor, url);
      const image = cardImage(card);
      const title = cardTitle(card, anchor);
      if (!image || !title) {
        skipped[image ? "noName" : "noPhoto"] += 1;
        skipped.sample ??= card.outerHTML.slice(0, 600); // for the console, when a shop changes
        continue;
      }
      const price = cardPrice(card);
      const currency = siteCurrency();
      results.push({ title, url, image, ...(price !== null && currency ? { price: price.toFixed(2), currency } : {}) });
      if (results.length === max) break;
    }
    return results;
  }

  // The biggest element around the link that holds no other product: the result's card.
  function productCard(anchor, url) {
    let card = anchor;
    for (let i = 0; i < 6; i++) {
      const parent = card.parentElement;
      if (!parent || parent === document.body) break;
      const holdsAnother = [...parent.querySelectorAll("a[href]")].some((a) => {
        const link = productLink(a);
        return link && link !== url;
      });
      if (holdsAnother) break;
      card = parent;
    }
    return card;
  }

  // The card's biggest photo. Icons and badges (known to be small) are skipped; a lazy photo
  // may not have a size yet, so it still counts.
  function cardImage(card) {
    let best = null;
    for (const img of card.querySelectorAll("img")) {
      const width = img.naturalWidth || img.width || img.getBoundingClientRect().width;
      if (width && width < 60) continue;
      const url = imageLink(img);
      if (url && (!best || width > best.width)) best = { url, width };
    }
    return best?.url ?? null;
  }

  // Where an image's photo is. A photo that hasn't loaded yet (lazy loading, and background
  // tabs load late) often has a placeholder in src and the real link in another attribute.
  const LAZY_ATTRIBUTES = ["data-src", "data-original", "data-lazy-src", "data-ks-lazyload", "data-srcset", "srcset"];

  function imageLink(img) {
    // Lazy attributes first: when there is one, src may be a placeholder pixel.
    const candidates = [...LAZY_ATTRIBUTES.map((a) => img.getAttribute(a)), img.currentSrc, img.getAttribute("src")];
    for (const value of candidates) {
      const first = (value || "").trim().split(/[\s,]+/)[0]; // a srcset's first link
      if (!first) continue; // empty would resolve to the page's own address
      try {
        const url = new URL(first, location.href);
        if (url.protocol === "https:") return url.href;
      } catch {
        // not a usable link: try the next one
      }
    }
    return null;
  }

  // Screen-reader labels often start with an action, e.g. Shopee's "View product: …" (Dec 2026).
  const LABEL_PREFIX = /^(view|see|open|shop|go to)( the)?( product| item| details)?\s*[:\-–]\s*/i;

  // IKEA's product link spells out the name: /sg/en/p/stockholm-vase-black-10512345/ →
  // "STOCKHOLM vase black". More reliable than its cards, which also hold buttons
  // ("Compare") and, with few results, list headings.
  function ikeaTitle(url) {
    const slug = url.match(/\/p\/([a-z0-9-]+?)-s?\d{8}\/?$/i)?.[1];
    if (!slug) return null;
    const [name, ...rest] = slug.split("-");
    return [name.toUpperCase(), ...rest].join(" ").slice(0, 300);
  }

  function cardTitle(card, anchor) {
    if (/(^|\.)ikea\.com$/.test(new URL(anchor.href, location.href).hostname)) {
      const fromLink = ikeaTitle(productLink(anchor) || "");
      if (fromLink) return fromLink;
    }
    const clean = (t) => (t || "").trim().replace(LABEL_PREFIX, "");
    const named = [anchor.title, anchor.getAttribute("aria-label")].map(clean).find((t) => t.length > 3);
    if (named) return named.slice(0, 300);
    // Then the longest piece of text in the card that isn't a price. Text pieces, not
    // elements: a name can sit next to a badge in the same element ("Vase <span>Mall</span>").
    const walker = document.createTreeWalker(card, NodeFilter.SHOW_TEXT);
    const texts = [];
    while (walker.nextNode()) {
      const text = walker.currentNode.textContent.trim();
      if (text.length > 3 && !PRICE.test(text)) texts.push(text);
    }
    const shown = [...texts].sort((a, b) => b.length - a.length)[0];
    if (shown) return shown.slice(0, 300);
    // Last, the photo's alt text: on IKEA that describes the picture ("A black textured
    // vase named STOCKHOLM…"), not the product's name.
    return clean(card.querySelector("img[alt]")?.alt).slice(0, 300) || null;
  }

  // The first price in the card, skipping crossed-out "was" prices.
  function cardPrice(card) {
    const copy = card.cloneNode(true);
    copy.querySelectorAll("del, s, strike").forEach((e) => e.remove());
    const found = copy.textContent.match(PRICE);
    return found ? parsePrice(found[2]) : null;
  }

  // When the page doesn't say, the shop's country site does.
  function siteCurrency() {
    const host = location.hostname;
    if (/(^|\.)(lazada|shopee)\.sg$/.test(host)) return "SGD";
    if (/(^|\.)(lazada|shopee)\.com\.my$/.test(host)) return "MYR";
    if (/(^|\.)ikea\.com$/.test(host)) return { sg: "SGD", my: "MYR" }[location.pathname.split("/")[1]] || null;
    return null;
  }

  // "S$1,299.00" → 1299, "14.9" → 14.9. Null if there's no usable number.
  function parsePrice(value) {
    if (value == null) return null;
    const number = parseFloat(String(value).replace(/[^\d.]/g, ""));
    return Number.isFinite(number) && number >= 0 ? number : null;
  }

  globalThis.__nookmarkReader = { isShopSite, readSearchResults, parsePrice, siteCurrency };
})();
