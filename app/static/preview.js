// PDF preview: opens a cited page in a <dialog> (right panel on desktop, bottom
// sheet on mobile) and highlights the passage the answer came from.
//
// The PDF is drawn in the browser by pdf.js from the user's own copy of the file
// (kept in this tab since upload). Nothing is fetched from the server except the
// bundled sample PDF and pdf.js itself, which loads only on the first preview.
"use strict";

(function () {
  const $ = (sel) => document.querySelector(sel);
  const dialog = $("#preview");
  const els = {
    title: $("#preview-title"),
    close: $("#preview-close"),
    prev: $("#preview-prev"),
    next: $("#preview-next"),
    pageLabel: $("#preview-page"),
    toolbar: $("#preview-toolbar"),
    zoomOut: $("#preview-zoom-out"),
    zoomIn: $("#preview-zoom-in"),
    zoomFit: $("#preview-zoom-fit"),
    zoomLabel: $("#preview-zoom"),
    head: $("#preview-head"),
    note: $("#preview-note"),
    body: $("#preview-body"),
    stage: $("#preview-stage"),
    status: $("#preview-status"),
    missing: $("#preview-missing"),
    missingText: $("#preview-missing-text"),
    missingError: $("#preview-missing-error"),
    choose: $("#preview-choose"),
    input: $("#preview-file"),
    excerpts: $("#preview-excerpts"),
  };
  const mobileQuery = window.matchMedia("(max-width: 820px)");
  const MAX_PIXEL_RATIO = 2; // sharper than 2x costs memory on phones for little gain

  let hooks = { getFile: async () => null, rememberFile: () => {}, onClose: () => {} };
  let pdfjsPromise = null;
  let worker = null; // one pdf.js worker, shared by every document we open
  const view = {
    doc: null, // file name shown
    pdf: null, // loaded pdf.js document
    pdfName: null,
    page: 1,
    pages: 0,
    passages: [], // [{ page, text }] cited by the chip that opened the preview
    request: null, // the open() call, to reopen after "Choose file"
    renderTask: null,
    textLayer: null,
    seq: 0, // bumps on every page change; stale async work checks it and stops
    width: 0,
    zoom: null, // relative to fit width; null = not chosen yet (picked when the page first shows)
  };

  // ---------- pdf.js (loaded on first use) ----------

  function loadPdfjs() {
    if (!pdfjsPromise) {
      const lib = $('meta[name="pdfjs-lib"]').dataset.src;
      const worker = $('meta[name="pdfjs-worker"]').dataset.src;
      pdfjsPromise = import(lib).then((pdfjs) => {
        pdfjs.GlobalWorkerOptions.workerSrc = worker;
        return pdfjs;
      });
      pdfjsPromise.catch(() => { pdfjsPromise = null; }); // allow a retry
    }
    return pdfjsPromise;
  }

  async function closePdf() {
    stopRendering();
    const pdf = view.pdf;
    view.pdf = null;
    view.pdfName = null;
    // Frees the document; the shared worker stays for the next one.
    if (pdf) await pdf.loadingTask.destroy().catch(() => {});
  }

  function stopRendering() {
    view.renderTask?.cancel();
    view.renderTask = null;
    view.textLayer?.cancel();
    view.textLayer = null;
  }

  // ---------- States: loading, page, missing file, error ----------

  function show(state, message = "") {
    els.stage.hidden = state !== "page";
    els.missing.hidden = state !== "missing";
    els.status.hidden = state !== "loading" && state !== "error";
    els.status.classList.toggle("is-error", state === "error");
    els.status.textContent = message;
    if (state !== "page") els.note.hidden = true;
    const hasPages = state === "page" && view.pages > 0;
    els.toolbar.hidden = !hasPages;
    els.prev.disabled = !hasPages || view.page <= 1;
    els.next.disabled = !hasPages || view.page >= view.pages;
    els.pageLabel.textContent = hasPages ? `Page ${view.page} of ${view.pages}` : "";
    updateZoomControls();
  }

  function updateZoomControls() {
    const zoom = view.zoom ?? 1;
    els.zoomLabel.textContent = Zoom.label(zoom);
    els.zoomOut.disabled = zoom <= Zoom.MIN;
    els.zoomIn.disabled = zoom >= Zoom.MAX;
    els.zoomFit.disabled = zoom === 1;
  }

  function showMissing() {
    show("missing");
    els.missingText.textContent = `Preview needs the file again. Choose “${view.doc}” to see the page.`;
    els.missingError.hidden = true;
    els.excerpts.textContent = "";
    for (const passage of [...view.passages].sort((a, b) => a.page - b.page)) {
      const box = document.createElement("figure");
      box.className = "preview-excerpt";
      const cap = document.createElement("figcaption");
      cap.textContent = `Page ${passage.page}`;
      const text = document.createElement("p");
      text.textContent = passage.text;
      box.append(cap, text);
      els.excerpts.append(box);
    }
  }

  // ---------- Open / render ----------

  async function open(request) {
    view.request = request;
    view.doc = request.doc;
    view.passages = request.passages || [];
    view.page = request.page;
    view.zoom = null; // each chip tap starts at a readable default
    els.title.textContent = request.doc;
    els.title.title = request.doc;
    if (!dialog.open) dialog.showModal();
    const seq = ++view.seq;
    stopRendering();
    show("loading", "Opening the page…");

    let file = null;
    try { file = await hooks.getFile(request.doc); } catch { /* treated as missing */ }
    if (seq !== view.seq) return;
    if (!file) { await closePdf(); showMissing(); return; }

    try {
      const pdfjs = await loadPdfjs();
      if (view.pdfName !== request.doc) {
        await closePdf();
        const data = new Uint8Array(await file.arrayBuffer());
        worker ??= new pdfjs.PDFWorker();
        view.pdf = await pdfjs.getDocument({ data, worker, isEvalSupported: false }).promise;
        view.pdfName = request.doc;
      }
      if (seq !== view.seq) return;
      view.pages = view.pdf.numPages;
      await showPage(Math.min(Math.max(1, request.page), view.pages));
    } catch (err) {
      if (seq !== view.seq) return;
      console.error(err);
      show("error", navigator.onLine === false
        ? "You're offline, so the PDF viewer couldn't load."
        : "This PDF couldn't be shown.");
    }
  }

  // Draw page `number`. `scroll` says where to look afterwards:
  //   "passage" - centre the highlighted passage (or the top if there is none)
  //   "keep"    - keep the same spot in view (zooming, resizing)
  async function showPage(number, { scroll = "passage" } = {}) {
    const seq = ++view.seq;
    stopRendering();
    // Where the reader is looking, as a fraction of the page, to keep it after a zoom.
    const focus = scroll === "keep" ? viewCenter() : null;
    view.page = number;
    els.pageLabel.textContent = `Page ${number} of ${view.pages}`;
    els.toolbar.hidden = false;
    els.prev.disabled = number <= 1;
    els.next.disabled = number >= view.pages;

    const pdfjs = await loadPdfjs();
    const page = await view.pdf.getPage(number);
    const textContent = await page.getTextContent();
    if (seq !== view.seq) return;

    // Fit width = the page as wide as the panel's inside; zoom multiplies that.
    const style = getComputedStyle(els.body);
    const inner = els.body.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    view.width = els.body.clientWidth;
    const fitScale = Math.max(200, inner) / page.getViewport({ scale: 1 }).width;
    if (view.zoom === null) {
      // On a phone, fit width makes body text tiny: start zoomed in until it's ~14px.
      view.zoom = mobileQuery.matches
        ? Zoom.readableZoom(Zoom.bodyFontHeight(textContent.items), fitScale)
        : 1;
    }
    updateZoomControls();
    const viewport = page.getViewport({ scale: fitScale * view.zoom });
    const cssWidth = Math.floor(viewport.width);
    const cssHeight = Math.floor(viewport.height);
    const ratio = Zoom.canvasRatio(cssWidth, cssHeight, window.devicePixelRatio, MAX_PIXEL_RATIO);

    // Draw into a new canvas, then swap it in, so the old page stays until the new one is ready.
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width * ratio);
    canvas.height = Math.floor(viewport.height * ratio);
    canvas.style.width = `${cssWidth}px`;
    canvas.style.height = `${cssHeight}px`;
    canvas.setAttribute("aria-hidden", "true");
    const task = page.render({
      canvasContext: canvas.getContext("2d", { alpha: false }),
      viewport,
      transform: ratio === 1 ? null : [ratio, 0, 0, ratio, 0, 0],
    });
    view.renderTask = task;
    try {
      await task.promise;
    } catch (err) {
      if (err?.name === "RenderingCancelledException") return;
      throw err;
    }
    if (seq !== view.seq) return;

    // The text layer (and so the highlight) is laid out at the same scale as the canvas.
    const textDiv = document.createElement("div");
    textDiv.className = "textLayer";
    textDiv.style.setProperty("--total-scale-factor", String(viewport.scale));
    els.stage.style.width = `${cssWidth}px`;
    els.stage.style.height = `${cssHeight}px`;
    els.stage.replaceChildren(canvas, textDiv);
    show("page");
    if (focus) restoreCenter(focus);
    else els.body.scrollTo({ top: 0, left: 0, behavior: "instant" });

    const textLayer = new pdfjs.TextLayer({ textContentSource: textContent, container: textDiv, viewport });
    view.textLayer = textLayer;
    try {
      await textLayer.render();
    } catch {
      return; // cancelled by a newer page
    }
    if (seq !== view.seq) return;
    const marks = markPassages(textLayer);
    if (!focus && marks.length) centerOn(marks);
  }

  function markPassages(textLayer) {
    const texts = view.passages.filter((p) => p.page === view.page && p.text).map((p) => p.text);
    if (!texts.length) { els.note.hidden = true; return []; }
    const items = textLayer.textContentItemsStr;
    const { ranges } = Highlight.findPassages(items, texts);
    const marks = Highlight.markRanges(textLayer.textDivs, items, ranges);
    els.note.hidden = marks.length > 0;
    return marks;
  }

  // Scroll so the passage sits in the middle of the panel (its start, if it's taller).
  function centerOn(marks) {
    const body = els.body.getBoundingClientRect();
    const rects = marks.map((m) => m.getBoundingClientRect()).filter((r) => r.width || r.height);
    if (!rects.length) return;
    const top = Math.min(...rects.map((r) => r.top));
    const bottom = Math.max(...rects.map((r) => r.bottom));
    const left = Math.min(...rects.map((r) => r.left));
    const right = Math.max(...rects.map((r) => r.right));
    const toY = (y) => y - body.top + els.body.scrollTop;
    const toX = (x) => x - body.left + els.body.scrollLeft;
    const y = bottom - top < els.body.clientHeight - 32
      ? (toY(top) + toY(bottom)) / 2 - els.body.clientHeight / 2
      : toY(top) - 16;
    const x = right - left < els.body.clientWidth - 32
      ? (toX(left) + toX(right)) / 2 - els.body.clientWidth / 2
      : toX(left) - 12;
    els.body.scrollTo({ top: Math.max(0, y), left: Math.max(0, x), behavior: "instant" });
  }

  function viewCenter() {
    const w = els.stage.offsetWidth;
    const h = els.stage.offsetHeight;
    if (els.stage.hidden || !w || !h) return null;
    return {
      x: (els.body.scrollLeft + els.body.clientWidth / 2 - els.stage.offsetLeft) / w,
      y: (els.body.scrollTop + els.body.clientHeight / 2 - els.stage.offsetTop) / h,
    };
  }

  function restoreCenter({ x, y }) {
    const left = els.stage.offsetLeft + x * els.stage.offsetWidth - els.body.clientWidth / 2;
    const top = els.stage.offsetTop + y * els.stage.offsetHeight - els.body.clientHeight / 2;
    els.body.scrollTo({ top: Math.max(0, top), left: Math.max(0, left), behavior: "instant" });
  }

  function setZoom(zoom) {
    if (!view.pdf || !dialog.open || els.stage.hidden) return;
    const next = Zoom.clamp(zoom);
    if (next === view.zoom) return;
    view.zoom = next;
    updateZoomControls();
    showPage(view.page, { scroll: "keep" }).catch((err) => { console.error(err); show("error", "This page couldn't be shown."); });
  }

  function go(delta, options) {
    if (!view.pdf || !dialog.open) return;
    const target = view.page + delta;
    if (target < 1 || target > view.pages) return;
    showPage(target, options).catch((err) => { console.error(err); show("error", "This page couldn't be shown."); });
  }

  function close() {
    if (dialog.open) dialog.close();
  }

  // ---------- Events ----------

  els.close.addEventListener("click", close);
  els.prev.addEventListener("click", () => go(-1));
  els.next.addEventListener("click", () => go(1));
  els.zoomOut.addEventListener("click", () => setZoom(Zoom.step(view.zoom ?? 1, -1)));
  els.zoomIn.addEventListener("click", () => setZoom(Zoom.step(view.zoom ?? 1, 1)));
  els.zoomFit.addEventListener("click", () => setZoom(1));

  dialog.addEventListener("keydown", (e) => {
    if (e.target === els.input || e.altKey || e.ctrlKey || e.metaKey) return;
    if (e.key === "ArrowLeft" || e.key === "PageUp") { e.preventDefault(); go(-1); }
    if (e.key === "ArrowRight" || e.key === "PageDown") { e.preventDefault(); go(1); }
    if (e.key === "+" || e.key === "=") { e.preventDefault(); setZoom(Zoom.step(view.zoom ?? 1, 1)); }
    if (e.key === "-" || e.key === "_") { e.preventDefault(); setZoom(Zoom.step(view.zoom ?? 1, -1)); }
    if (e.key === "0") { e.preventDefault(); setZoom(1); }
  });

  // A click on the dimmed backdrop lands on the <dialog> itself.
  dialog.addEventListener("click", (e) => { if (e.target === dialog) close(); });

  dialog.addEventListener("close", () => {
    view.seq++;
    stopRendering();
    dialog.style.transform = "";
    hooks.onClose(view.request);
  });

  els.choose.addEventListener("click", () => els.input.click());
  els.input.addEventListener("change", () => {
    const file = els.input.files[0];
    els.input.value = "";
    if (!file) return;
    if (file.name !== view.doc) {
      els.missingError.hidden = false;
      els.missingError.textContent = `That's “${file.name}”. Choose “${view.doc}” to see this page.`;
      return;
    }
    hooks.rememberFile(view.doc, file);
    open(view.request);
  });

  // Mobile: drag the sheet's top bar down to close it.
  let drag = null;
  els.head.addEventListener("pointerdown", (e) => {
    if (!mobileQuery.matches || e.button !== 0 || e.target.closest("button")) return;
    drag = { y: e.clientY, t: performance.now(), dy: 0 };
    els.head.setPointerCapture(e.pointerId);
    dialog.classList.add("is-dragging");
  });
  els.head.addEventListener("pointermove", (e) => {
    if (!drag) return;
    drag.dy = Math.max(0, e.clientY - drag.y);
    dialog.style.transform = `translateY(${drag.dy}px)`;
  });
  const endDrag = () => {
    if (!drag) return;
    const speed = drag.dy / Math.max(1, performance.now() - drag.t); // px per ms
    const shouldClose = drag.dy > 120 || (drag.dy > 40 && speed > 0.6);
    drag = null;
    dialog.classList.remove("is-dragging");
    dialog.style.transform = "";
    if (shouldClose) close();
  };
  els.head.addEventListener("pointerup", endDrag);
  els.head.addEventListener("pointercancel", endDrag);

  // Redraw at the new width after a rotation or window resize.
  let resizeTimer = 0;
  new ResizeObserver(() => {
    if (!dialog.open || !view.pdf || els.stage.hidden) return;
    if (Math.abs(els.body.clientWidth - view.width) < 16) return;
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => go(0, { scroll: "keep" }), 150);
  }).observe(els.body);

  window.Preview = {
    init(options) { hooks = { ...hooks, ...options }; },
    open,
    close,
    // Documents were cleared: forget the loaded PDF.
    reset() { close(); closePdf(); },
  };
})();
