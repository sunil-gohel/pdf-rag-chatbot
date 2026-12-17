// PDF Chat frontend. Plain JavaScript, no build step.
"use strict";

const $ = (sel) => document.querySelector(sel);

const els = {
  panel: $(".panel"),
  panelToggle: $("#panel-toggle"),
  panelSummary: $("#panel-summary"),
  banner: $("#status-banner"),
  dropzone: $("#dropzone"),
  fileInput: $("#file-input"),
  limits: $("#limits"),
  docList: $("#doc-list"),
  docCount: $("#doc-count"),
  clearBtn: $("#clear-btn"),
  privacy: $("#privacy-note"),
  messages: $("#messages"),
  empty: $("#empty-state"),
  form: $("#ask-form"),
  question: $("#question"),
  sendBtn: $("#send-btn"),
  tplDoc: $("#tpl-doc"),
  tplSteps: $("#tpl-steps"),
  sampleCta: $("#sample-cta"),
  sampleBtn: $("#sample-btn"),
  suggestions: $("#suggestions"),
  srStatus: $("#sr-status"),
};

const state = {
  documents: [],
  limits: { max_upload_mb: 10, max_pages: 100, max_documents: 5, session_ttl_minutes: 30 },
  llmConfigured: true,
  uploading: 0,
  uploadLabel: "",
  asking: false,
  askedOnce: false, // suggested questions hide after the first question
};

// Same breakpoints as styles.css.
const mobileQuery = window.matchMedia("(max-width: 820px)");
const narrowQuery = window.matchMedia("(max-width: 400px)");

// ---------- Helpers ----------

function escapeHtml(text) {
  return text.replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
}

function plural(n, word) {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

// Tell screen reader users about changes that happen without focus moving.
function announce(text) {
  els.srStatus.textContent = "";
  requestAnimationFrame(() => { els.srStatus.textContent = text; });
}

function showBanner(text) {
  els.banner.textContent = text;
  els.banner.hidden = !text;
}

async function errorMessage(res) {
  if (res.status === 502 || res.status === 503) {
    return "The server is starting up. Please try again in a few seconds.";
  }
  try {
    const body = await res.json();
    if (typeof body.detail === "string") return body.detail;
  } catch { /* not JSON */ }
  return "Something went wrong. Please try again.";
}

// ---------- Server wake-up (free hosting sleeps when idle) ----------

async function loadSession() {
  const slowTimer = setTimeout(
    () => showBanner("Waking up the server… Free hosting sleeps when idle, so this can take up to a minute."),
    2500,
  );
  for (let attempt = 0; attempt < 30; attempt++) {
    try {
      const res = await fetch("/api/session");
      if (res.ok) {
        clearTimeout(slowTimer);
        showBanner("");
        return res.json();
      }
    } catch { /* server not reachable yet */ }
    await new Promise((r) => setTimeout(r, 3000));
  }
  clearTimeout(slowTimer);
  showBanner("Couldn't reach the server. Please refresh the page in a minute.");
  return null;
}

// ---------- Documents panel (folds into a bar on mobile) ----------

function setPanelOpen(open) {
  els.panel.classList.toggle("is-open", open);
  els.panelToggle.setAttribute("aria-expanded", String(open));
}

function renderPanelSummary() {
  const { documents } = state;
  const summary = els.panelSummary;
  summary.textContent = "";
  if (state.uploading) {
    summary.textContent = state.uploadLabel || "Adding PDF…";
  } else if (!documents.length) {
    summary.textContent = "Add a PDF";
  } else {
    const strong = document.createElement("strong");
    strong.textContent = documents.length === 1 ? "1 PDF" : `${documents.length} PDFs`;
    const names = documents.length === 1 ? documents[0].name : `${documents[0].name} +${documents.length - 1}`;
    summary.append(strong, ` · ${names}`);
  }
  const action = els.panel.classList.contains("is-open") ? "Hide" : "Show";
  els.panelToggle.setAttribute("aria-label", `${action} documents: ${summary.textContent}`);
}

// ---------- Documents ----------

function renderDocuments() {
  const { documents, limits } = state;
  els.docList.querySelectorAll(".doc:not(.is-pending):not(.is-error)").forEach((li) => li.remove());

  for (const doc of documents) {
    const li = els.tplDoc.content.firstElementChild.cloneNode(true);
    li.querySelector(".doc-name").textContent = doc.name;
    li.querySelector(".doc-name").title = doc.name;
    li.querySelector(".doc-meta").textContent = plural(doc.pages, "page");
    els.docList.prepend(li);
  }

  els.docCount.textContent = documents.length ? `${documents.length} / ${limits.max_documents}` : "";
  els.clearBtn.hidden = documents.length === 0;
  els.dropzone.classList.toggle("is-disabled", documents.length >= limits.max_documents);
  renderPanelSummary();
  renderStartHelpers();
  updateComposer();
}

// Empty-state sample button and suggested questions.
function renderStartHelpers() {
  const hasDocs = state.documents.length > 0;
  els.sampleCta.hidden = hasDocs;
  els.sampleBtn.disabled = state.uploading > 0;
  els.sampleBtn.textContent = state.uploading > 0 ? "Adding PDF…" : "Try with a sample PDF";
  els.suggestions.hidden = !(hasDocs && state.llmConfigured && !state.askedOnce && !state.uploading);
  for (const chip of els.suggestions.querySelectorAll(".chip")) chip.disabled = state.asking;
}

function renderLimits() {
  const { limits } = state;
  els.limits.textContent =
    `PDF with selectable text · up to ${limits.max_upload_mb} MB · ${limits.max_pages} pages · ${limits.max_documents} files`;
  els.privacy.textContent =
    `Files are only used in this browser session. Each file is deleted from the server right after indexing. Page previews are drawn in your browser from your own copy, and your session is cleared after ${limits.session_ttl_minutes} minutes of inactivity.`;
}

// ---------- Upload progress ----------
// Uploading (real bytes sent) → Reading pages (server parses the PDF) →
// Indexing (real chunk count streamed by the server) → Ready.

const STEP_ORDER = ["upload", "read", "index", "ready"];
const STEP_LABELS = { upload: "Uploading", read: "Reading pages", index: "Indexing", ready: "Ready" };

function addPendingRow(name, { withUpload = true } = {}) {
  const li = els.tplDoc.content.firstElementChild.cloneNode(true);
  li.classList.add("is-pending");
  li.querySelector(".doc-name").textContent = name;
  li.querySelector(".doc-name").title = name;
  const steps = els.tplSteps.content.firstElementChild.cloneNode(true);
  if (!withUpload) steps.querySelector('[data-step="upload"]').remove();
  li.querySelector(".doc-name").after(steps);
  li.querySelector(".doc-meta").hidden = true;
  els.docList.prepend(li);
  return li;
}

function setStep(row, step, detail = "") {
  const changed = row.dataset.step !== step;
  row.dataset.step = step;
  const current = STEP_ORDER.indexOf(step);
  for (const item of row.querySelectorAll(".progress-steps li")) {
    const i = STEP_ORDER.indexOf(item.dataset.step);
    const isCurrent = i === current;
    item.classList.toggle("is-done", i < current || (step === "ready" && isCurrent));
    item.classList.toggle("is-current", isCurrent && step !== "ready");
    item.classList.remove("is-failed");
    item.querySelector("span").textContent = STEP_LABELS[item.dataset.step] + (isCurrent && detail ? ` ${detail}` : "");
    if (isCurrent) item.setAttribute("aria-current", "step");
    else item.removeAttribute("aria-current");
  }
  state.uploadLabel = step === "ready" ? "Ready" : `${STEP_LABELS[step]}${detail ? ` ${detail}` : ""}…`;
  renderPanelSummary();
  if (changed) announce(`${row.querySelector(".doc-name").textContent}: ${STEP_LABELS[step]}`);
}

function failRow(row, message) {
  const step = row.dataset.step || "upload";
  const failed = row.querySelector(`.progress-steps li[data-step="${step}"]`)
    || row.querySelector(".progress-steps li");
  failed?.classList.remove("is-current", "is-done");
  failed?.classList.add("is-failed");
  failed?.removeAttribute("aria-current");
  row.classList.remove("is-pending");
  row.classList.add("is-error");
  const meta = row.querySelector(".doc-meta");
  meta.hidden = false;
  meta.textContent = message;
  const stepName = failed ? STEP_LABELS[failed.dataset.step] : "Upload";
  announce(`${row.querySelector(".doc-name").textContent} failed at ${stepName}: ${message}`);
  setTimeout(() => row.remove(), 12000);
}

function xhrErrorMessage(xhr) {
  if (xhr.status === 502 || xhr.status === 503) return "The server is starting up. Please try again in a few seconds.";
  try {
    const body = JSON.parse(xhr.responseText);
    if (typeof body.detail === "string") return body.detail;
  } catch { /* not JSON */ }
  return "Something went wrong. Please try again.";
}

// POST a file (or nothing, for the sample) and follow the server's NDJSON progress.
// Resolves true once the document is indexed, false if any step failed.
function sendToIndex(url, formData, row) {
  return new Promise((resolve) => {
    const xhr = new XMLHttpRequest();
    xhr.open("POST", url);
    let seen = 0;
    let buffer = "";
    let finished = false;
    const finish = (ok) => { if (!finished) { finished = true; resolve(ok); } };

    const handle = (event) => {
      if (event.type === "stage" || event.type === "progress") {
        setStep(row, "index", `${event.done}/${event.total}`);
      } else if (event.type === "done") {
        state.documents = event.documents;
        setStep(row, "ready");
        finish(true);
      } else if (event.type === "error") {
        failRow(row, event.message);
        finish(false);
      }
    };
    const readStream = () => {
      buffer += xhr.responseText.slice(seen);
      seen = xhr.responseText.length;
      let nl;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (line) { try { handle(JSON.parse(line)); } catch { /* ignore a bad line */ } }
      }
    };

    if (formData) {
      xhr.upload.onprogress = (e) => {
        if (e.lengthComputable) setStep(row, "upload", `${Math.round((e.loaded / e.total) * 100)}%`);
      };
      xhr.upload.onload = () => setStep(row, "read");
    }
    xhr.onprogress = () => { if (xhr.status === 200) readStream(); };
    xhr.onload = () => {
      if (xhr.status === 200) {
        readStream();
        if (!finished) { failRow(row, "Indexing stopped before it finished. Please try again."); finish(false); }
        return;
      }
      // Refused before indexing began: unreadable PDFs fail while reading pages;
      // size, duplicate, limit and rate-limit checks happen on the upload itself.
      if (xhr.status === 422) row.dataset.step = "read";
      else if (formData && xhr.status < 500) row.dataset.step = "upload";
      failRow(row, xhrErrorMessage(xhr));
      finish(false);
    };
    xhr.onerror = () => {
      failRow(row, formData ? "Upload failed. Check your connection and try again." : "Couldn't reach the server. Please try again.");
      finish(false);
    };
    xhr.send(formData);
  });
}

async function indexOne(row, url, formData) {
  state.uploading++;
  renderStartHelpers();
  updateComposer();
  try {
    const ok = await sendToIndex(url, formData, row);
    if (ok) {
      await new Promise((r) => setTimeout(r, 600)); // let "Ready" show for a moment
      row.remove();
      renderDocuments();
    }
    return ok;
  } finally {
    state.uploading--;
    state.uploadLabel = "";
    renderPanelSummary();
    renderStartHelpers();
    updateComposer();
  }
}

// On mobile, give the screen back to the chat once everything went in.
// If something failed, stay open so the error stays visible.
function foldPanelAfterUpload(allOk) {
  if (allOk && state.documents.length && mobileQuery.matches) {
    setPanelOpen(false);
    renderPanelSummary();
  }
}

function checkFile(file) {
  const { limits } = state;
  if (!file.name.toLowerCase().endsWith(".pdf")) return "Only PDF files are supported.";
  if (file.size > limits.max_upload_mb * 1024 * 1024) return `This file is larger than ${limits.max_upload_mb} MB.`;
  if (file.size === 0) return "This file is empty.";
  if (state.documents.some((d) => d.name === file.name)) return `“${file.name}” is already added.`;
  return null;
}

async function uploadFiles(fileList) {
  let allOk = true;
  // One at a time: keeps server memory low and errors easy to read.
  for (const file of Array.from(fileList)) {
    const row = addPendingRow(file.name);
    const problem = state.documents.length >= state.limits.max_documents
      ? `You can add up to ${state.limits.max_documents} PDFs. Clear documents to add more.`
      : checkFile(file);
    if (problem) { allOk = false; failRow(row, problem); continue; }

    setStep(row, "upload", "0%");
    const body = new FormData();
    body.append("file", file);
    const ok = await indexOne(row, "/api/documents", body);
    // Keep the browser's own copy for page previews; the server deletes its copy.
    if (ok) localFiles.set(file.name, file);
    allOk = ok && allOk;
  }
  foldPanelAfterUpload(allOk);
}

async function addSamplePdf() {
  if (state.uploading) return;
  setPanelOpen(true); // show the progress, also on mobile
  renderPanelSummary();
  const row = addPendingRow("sample-handbook.pdf", { withUpload: false });
  setStep(row, "read");
  const ok = await indexOne(row, "/api/documents/sample", null);
  foldPanelAfterUpload(ok);
  if (ok) announce("Sample PDF ready. Ask a question or pick a suggestion.");
}

let clearArmed = null;
async function onClearClick() {
  if (!clearArmed) {
    els.clearBtn.textContent = "Click again to clear";
    els.clearBtn.classList.add("is-confirm");
    clearArmed = setTimeout(resetClearButton, 3000);
    return;
  }
  resetClearButton();
  const res = await fetch("/api/documents", { method: "DELETE" });
  if (res.ok) {
    state.documents = [];
    state.askedOnce = false;
    localFiles.clear();
    Preview.reset();
    setPanelOpen(true);
    renderDocuments();
    els.messages.querySelectorAll(".msg").forEach((m) => m.remove());
    els.empty.hidden = false;
  }
}

function resetClearButton() {
  clearTimeout(clearArmed);
  clearArmed = null;
  els.clearBtn.textContent = "Clear documents";
  els.clearBtn.classList.remove("is-confirm");
}

// ---------- Composer ----------

function updateComposer() {
  const hasDocs = state.documents.length > 0;
  const canType = hasDocs && state.llmConfigured;
  els.question.disabled = !canType;
  const narrow = narrowQuery.matches;
  els.question.placeholder = !state.llmConfigured
    ? (narrow ? "Answers unavailable" : "Answers aren't available on this server right now")
    : hasDocs
      ? (narrow ? "Ask about your PDFs…" : "Ask a question about your PDFs")
      : (narrow ? "Add a PDF first" : "Add a PDF to start asking");
  els.sendBtn.disabled = !canType || state.asking || !els.question.value.trim();
}

function autosize() {
  els.question.style.height = "auto";
  els.question.style.height = `${els.question.scrollHeight}px`;
}

// ---------- Markdown (small, safe subset) ----------

// A citation group plus the punctuation right after it, kept on one line so a
// wrapped line never starts with a lone "." after a chip.
const CITE_WITH_PUNCT = new RegExp(`(${Citations.GROUP.source})([.,;:!?)]*)`, "g");

// `cites` = { sourcesByN, multiDoc } for this answer; see citations.js.
function inline(text, cites) {
  return text
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    .replace(CITE_WITH_PUNCT, (_, group, punct) => {
      const chips = Citations.chipsHtml(group, cites.sourcesByN, cites.multiDoc, escapeHtml);
      const last = chips.lastIndexOf('<button type="button" class="cite"');
      if (last < 0) return chips + punct;
      return `${chips.slice(0, last)}<span class="cite-wrap">${chips.slice(last)}${punct}</span>`;
    });
}

function renderMarkdown(source, cites = { sourcesByN: new Map(), multiDoc: false }) {
  const lines = escapeHtml(source).split("\n");
  const out = [];
  let list = null; // "ul" | "ol"
  let para = [];

  const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join(" "), cites)}</p>`); para = []; } };
  const closeList = () => { if (list) { out.push(`</${list}>`); list = null; } };

  for (const raw of lines) {
    const line = raw.trim();
    const bullet = line.match(/^[-*•]\s+(.*)$/);
    const numbered = line.match(/^\d+[.)]\s+(.*)$/);
    const heading = line.match(/^#{1,4}\s+(.*)$/);

    if (bullet || numbered) {
      flushPara();
      const type = bullet ? "ul" : "ol";
      if (list !== type) { closeList(); out.push(`<${type}>`); list = type; }
      out.push(`<li>${inline((bullet || numbered)[1], cites)}</li>`);
    } else if (heading) {
      flushPara(); closeList();
      out.push(`<h3>${inline(heading[1], cites)}</h3>`);
    } else if (!line) {
      flushPara(); closeList();
    } else {
      closeList();
      para.push(line);
    }
  }
  flushPara(); closeList();
  return out.join("");
}

// ---------- Chat ----------

function addMessage(kind) {
  els.empty.hidden = true;
  const wrap = document.createElement("div");
  wrap.className = `msg msg-${kind}`;
  els.messages.appendChild(wrap);
  return wrap;
}

function scrollToBottom() {
  els.messages.scrollTop = els.messages.scrollHeight;
}

const COPY_ICON = '<svg class="icon-copy" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><rect x="8.75" y="8.75" width="11.5" height="11.5" rx="2.25" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M15.25 8.75V5A1.25 1.25 0 0 0 14 3.75H5A1.25 1.25 0 0 0 3.75 5v9A1.25 1.25 0 0 0 5 15.25h3.75" fill="none" stroke="currentColor" stroke-width="1.5"/></svg>';
const CHECK_ICON = '<svg class="icon-check" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg>';

// Under each finished answer: a Copy button.
function renderAnswerActions(msg, getText, cites) {
  const bar = document.createElement("div");
  bar.className = "answer-actions";
  const copy = document.createElement("button");
  copy.type = "button";
  copy.className = "copy-btn";
  copy.setAttribute("aria-label", "Copy answer");
  copy.title = "Copy answer";
  copy.innerHTML = `${COPY_ICON}${CHECK_ICON}<span class="copy-feedback" aria-hidden="true"></span>`;
  copy.addEventListener("click", () => copyAnswer(copy, getText(), cites));
  bar.append(copy);
  msg.append(bar);
}

// ---------- Copy answer ----------

// Plain text: markdown marks removed, citations written as "(p.4)".
function answerAsText(markdown, cites) {
  const body = markdown
    .replace(/\*\*(.+?)\*\*/g, "$1")
    .replace(/`([^`]+)`/g, "$1")
    .replace(/^#{1,4}\s+/gm, "");
  return Citations.citationsAsText(body, cites.sourcesByN, cites.multiDoc).trim();
}

async function writeClipboard(text) {
  if (navigator.clipboard && window.isSecureContext) {
    await navigator.clipboard.writeText(text);
    return;
  }
  // Fallback for older browsers / non-HTTPS.
  const area = document.createElement("textarea");
  area.value = text;
  area.setAttribute("readonly", "");
  area.style.cssText = "position:fixed;opacity:0;pointer-events:none";
  document.body.appendChild(area);
  area.select();
  const ok = document.execCommand("copy");
  area.remove();
  if (!ok) throw new Error("copy failed");
}

async function copyAnswer(button, markdown, cites) {
  const feedback = button.querySelector(".copy-feedback");
  let ok = true;
  try {
    await writeClipboard(answerAsText(markdown, cites));
  } catch {
    ok = false;
  }
  button.classList.toggle("is-copied", ok);
  feedback.textContent = ok ? "Copied" : "Couldn't copy";
  button.setAttribute("aria-label", ok ? "Copied" : "Copy answer");
  announce(ok ? "Answer copied" : "Couldn't copy the answer");
  clearTimeout(button._reset);
  button._reset = setTimeout(() => {
    button.classList.remove("is-copied");
    feedback.textContent = "";
    button.setAttribute("aria-label", "Copy answer");
  }, 1800);
}

function showNotice(msg, text, isError = false) {
  msg.innerHTML = "";
  const div = document.createElement("div");
  div.className = `notice${isError ? " is-error" : ""}`;
  div.textContent = text;
  msg.appendChild(div);
}

async function ask(question) {
  state.asking = true;
  state.askedOnce = true;
  renderStartHelpers();
  updateComposer();

  const userMsg = addMessage("user");
  userMsg.innerHTML = `<div class="bubble"></div>`;
  userMsg.firstChild.textContent = question;

  const botMsg = addMessage("bot");
  botMsg.innerHTML = `<div class="thinking" aria-label="Thinking"><i></i><i></i><i></i></div>`;
  scrollToBottom();

  let answerEl = null;
  let text = "";
  let frame = 0;
  // File names show in chips only when the session has more than one PDF.
  const cites = { sourcesByN: new Map(), multiDoc: state.documents.length > 1 };
  botMsg.citeSources = cites.sourcesByN; // read by the chip click handler
  const paint = () => { frame = 0; answerEl.innerHTML = renderMarkdown(text, cites); scrollToBottom(); };

  const handle = (event) => {
    if (event.type === "token") {
      if (!answerEl) {
        botMsg.innerHTML = "";
        answerEl = document.createElement("div");
        answerEl.className = "answer is-streaming";
        botMsg.appendChild(answerEl);
      }
      text += event.text;
      if (!frame) frame = requestAnimationFrame(paint);
    } else if (event.type === "sources") {
      // Arrives before the first token, so chips can show page numbers while streaming.
      for (const s of event.sources) cites.sourcesByN.set(s.n, s);
    } else if (event.type === "done") {
      if (frame) { cancelAnimationFrame(frame); paint(); }
      if (answerEl) renderAnswerActions(botMsg, () => text, cites);
    } else if (event.type === "no_answer") {
      showNotice(botMsg, event.message);
    } else if (event.type === "error") {
      if (answerEl) {
        const div = document.createElement("div");
        div.className = "notice is-error";
        div.textContent = event.message;
        botMsg.appendChild(div);
      } else {
        showNotice(botMsg, event.message, true);
      }
    }
  };

  try {
    const res = await fetch("/api/ask", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ question }),
    });
    if (!res.ok) {
      showNotice(botMsg, await errorMessage(res), true);
      return;
    }
    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });
      let nl;
      while ((nl = buffer.indexOf("\n")) >= 0) {
        const line = buffer.slice(0, nl).trim();
        buffer = buffer.slice(nl + 1);
        if (line) handle(JSON.parse(line));
      }
    }
  } catch {
    showNotice(botMsg, "The connection dropped before the answer finished. Please try again.", true);
  } finally {
    if (frame) { cancelAnimationFrame(frame); paint(); }
    if (answerEl) answerEl.classList.remove("is-streaming");
    state.asking = false;
    renderStartHelpers();
    updateComposer();
    scrollToBottom();
    els.question.focus();
  }
}

// ---------- PDF preview ----------

// The user's own copies of their PDFs, by file name, kept in this tab for previews.
// The server never keeps them, so after a reload the preview asks for the file again.
const localFiles = new Map();

async function previewFile(name) {
  if (localFiles.has(name)) return localFiles.get(name);
  const doc = state.documents.find((d) => d.name === name);
  if (doc?.is_sample) {
    // The demo PDF is public, so it can always be fetched again.
    const res = await fetch("/api/sample.pdf");
    if (!res.ok) return null;
    const blob = await res.blob();
    localFiles.set(name, blob);
    return blob;
  }
  return null;
}

function openPreviewFromChip(chip) {
  const msg = chip.closest(".msg");
  const sources = msg?.citeSources;
  if (!sources) return;
  const passages = chip.dataset.ns
    .split(",")
    .map((n) => sources.get(Number(n)))
    .filter(Boolean)
    .map((s) => ({ page: s.page, text: s.text || "" }));
  // A streaming answer re-renders its chips; remember which one this was to return focus.
  const index = Array.from(msg.querySelectorAll("button.cite")).indexOf(chip);
  Preview.open({ doc: chip.dataset.doc, page: Number(chip.dataset.page), passages, opener: { chip, msg, index } });
}

Preview.init({
  getFile: previewFile,
  rememberFile: (name, file) => localFiles.set(name, file),
  onClose: (request) => {
    const opener = request?.opener;
    if (!opener) return;
    const target = opener.chip.isConnected ? opener.chip : opener.msg.querySelectorAll("button.cite")[opener.index];
    (target || els.question).focus();
  },
});

// ---------- Events ----------

els.fileInput.addEventListener("change", () => {
  if (els.fileInput.files.length) uploadFiles(els.fileInput.files);
  els.fileInput.value = "";
});

for (const type of ["dragenter", "dragover"]) {
  els.dropzone.addEventListener(type, (e) => { e.preventDefault(); els.dropzone.classList.add("is-over"); });
}
for (const type of ["dragleave", "drop"]) {
  els.dropzone.addEventListener(type, () => els.dropzone.classList.remove("is-over"));
}
els.dropzone.addEventListener("drop", (e) => {
  e.preventDefault();
  if (e.dataTransfer.files.length) uploadFiles(e.dataTransfer.files);
});
// A PDF dropped outside the drop zone shouldn't open in the tab and lose the chat.
window.addEventListener("dragover", (e) => e.preventDefault());
window.addEventListener("drop", (e) => e.preventDefault());

els.clearBtn.addEventListener("click", onClearClick);

els.messages.addEventListener("click", (e) => {
  const chip = e.target.closest("button.cite");
  if (chip) openPreviewFromChip(chip);
});
els.sampleBtn.addEventListener("click", addSamplePdf);

els.suggestions.addEventListener("click", (e) => {
  const chip = e.target.closest(".chip");
  if (!chip || state.asking || els.question.disabled) return;
  ask(chip.dataset.question);
});

els.panelToggle.addEventListener("click", () => {
  setPanelOpen(!els.panel.classList.contains("is-open"));
  renderPanelSummary();
});
narrowQuery.addEventListener("change", updateComposer);

els.question.addEventListener("input", () => { autosize(); updateComposer(); });
els.question.addEventListener("keydown", (e) => {
  if (e.key === "Enter" && !e.shiftKey && !e.isComposing) {
    e.preventDefault();
    els.form.requestSubmit();
  }
});

els.form.addEventListener("submit", (e) => {
  e.preventDefault();
  const question = els.question.value.trim();
  if (!question || state.asking || els.question.disabled) return;
  els.question.value = "";
  autosize();
  ask(question);
});

// ---------- Start ----------

(async () => {
  renderLimits();
  const data = await loadSession();
  if (!data) return;
  state.documents = data.documents;
  state.limits = data.limits;
  state.llmConfigured = data.llm_configured;
  if (!state.llmConfigured) {
    showBanner("Answers are turned off: the server has no AI key configured. You can still upload PDFs.");
  }
  renderLimits();
  setPanelOpen(state.documents.length === 0);
  renderDocuments();
})();
