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
};

const state = {
  documents: [],
  limits: { max_upload_mb: 10, max_pages: 100, max_documents: 5, session_ttl_minutes: 30 },
  llmConfigured: true,
  uploading: 0,
  asking: false,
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
    summary.textContent = "Indexing PDF…";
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
  updateComposer();
}

function renderLimits() {
  const { limits } = state;
  els.limits.textContent =
    `PDF with selectable text · up to ${limits.max_upload_mb} MB · ${limits.max_pages} pages · ${limits.max_documents} files`;
  els.privacy.textContent =
    `Files are only used in this browser session. Each file is deleted right after indexing, and your session is cleared after ${limits.session_ttl_minutes} minutes of inactivity.`;
}

function addPendingRow(name) {
  const li = els.tplDoc.content.firstElementChild.cloneNode(true);
  li.classList.add("is-pending");
  li.querySelector(".doc-name").textContent = name;
  li.querySelector(".doc-meta").textContent = "Reading and indexing…";
  els.docList.prepend(li);
  return li;
}

function markRowFailed(li, message) {
  li.classList.remove("is-pending");
  li.classList.add("is-error");
  li.querySelector(".doc-meta").textContent = message;
  setTimeout(() => li.remove(), 9000);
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
  let failed = false;
  const fail = (row, message) => { failed = true; markRowFailed(row, message); };

  // One at a time: keeps server memory low and errors easy to read.
  for (const file of Array.from(fileList)) {
    const row = addPendingRow(file.name);
    if (state.documents.length >= state.limits.max_documents) {
      fail(row, `You can add up to ${state.limits.max_documents} PDFs. Clear documents to add more.`);
      continue;
    }
    const problem = checkFile(file);
    if (problem) { fail(row, problem); continue; }

    state.uploading++;
    renderPanelSummary();
    updateComposer();
    const slowHint = setTimeout(() => {
      if (row.isConnected) {
        row.querySelector(".doc-meta").textContent = "Still indexing… big PDFs take a while on the free server.";
      }
    }, 8000);
    try {
      const body = new FormData();
      body.append("file", file);
      const res = await fetch("/api/documents", { method: "POST", body });
      if (!res.ok) { fail(row, await errorMessage(res)); continue; }
      const data = await res.json();
      row.remove();
      state.documents = data.documents;
      renderDocuments();
    } catch {
      fail(row, "Upload failed. Check your connection and try again.");
    } finally {
      clearTimeout(slowHint);
      state.uploading--;
      renderPanelSummary();
      updateComposer();
    }
  }

  // On mobile, give the screen back to the chat once everything went in.
  // If something failed, stay open so the error stays visible.
  if (!failed && state.documents.length && mobileQuery.matches) {
    setPanelOpen(false);
    renderPanelSummary();
  }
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

function inline(text) {
  return text
    .replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>")
    // The server already turns 【n】 into [n]; accept both (and 【n†…】) just in case.
    .replace(/[[【](\d{1,2})(?:†[^\]】\n]*)?[\]】]/g, '<button type="button" class="cite" data-n="$1" aria-label="Source $1">$1</button>');
}

function renderMarkdown(source) {
  const lines = escapeHtml(source).split("\n");
  const out = [];
  let list = null; // "ul" | "ol"
  let para = [];

  const flushPara = () => { if (para.length) { out.push(`<p>${inline(para.join(" "))}</p>`); para = []; } };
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
      out.push(`<li>${inline((bullet || numbered)[1])}</li>`);
    } else if (heading) {
      flushPara(); closeList();
      out.push(`<h3>${inline(heading[1])}</h3>`);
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

function renderSources(container, sources) {
  const box = document.createElement("div");
  box.className = "sources";
  box.innerHTML = `<div class="sources-title">Sources</div>`;
  for (const s of sources) {
    const card = document.createElement("div");
    card.className = "source";
    card.dataset.n = s.n;
    card.innerHTML = `
      <span class="cite" aria-hidden="true">${s.n}</span>
      <div class="source-ref">${escapeHtml(s.doc)} <span>· page ${s.page}</span></div>
      <div class="source-excerpt">${escapeHtml(s.excerpt)}</div>`;
    box.appendChild(card);
  }
  container.appendChild(box);
}

function highlightSource(msg, n) {
  const card = msg.querySelector(`.source[data-n="${n}"]`);
  if (!card) return;
  card.scrollIntoView({ behavior: "smooth", block: "nearest" });
  card.classList.add("is-highlight");
  setTimeout(() => card.classList.remove("is-highlight"), 1600);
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
  const paint = () => { frame = 0; answerEl.innerHTML = renderMarkdown(text); scrollToBottom(); };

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
      renderSources(botMsg, event.sources);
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
    updateComposer();
    scrollToBottom();
    els.question.focus();
  }
}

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

els.messages.addEventListener("click", (e) => {
  const cite = e.target.closest("button.cite");
  if (cite) highlightSource(cite.closest(".msg"), cite.dataset.n);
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
