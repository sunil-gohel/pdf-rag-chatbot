# PDF Chat — RAG Chatbot with Page Citations

**Live Demo: https://sunil-pdf-chatbot.onrender.com**

> Hosted on Render's free tier, which sleeps when idle. The first visit after a while can take ~50 seconds to wake up; after that it responds normally.

![Loading the sample PDF, asking a suggested question, the answer streaming in, then tapping the page citation to open the PDF page with the passage highlighted](docs/demo.gif)

Upload PDFs and ask questions about them. Answers stream in word by word, come **only** from your documents, and cite the page each fact came from. Tap a citation to see that page with the passage highlighted. If the answer isn't in your PDFs, the app says so instead of guessing. Built with **FastAPI**, **fastembed**, **FAISS**, **Groq** and **pdf.js**, using **Retrieval-Augmented Generation (RAG)**.

## 🌟 Features

- **Answers only from your PDFs**: off-topic questions are refused before the LLM is called, and if the excerpts don't hold the answer you get "I couldn't find this in your documents" instead of general knowledge.
- **Page citations inline**: every fact carries a small `p.4` label. With more than one PDF the label names the file too (`sample.pdf · p.4`), and citations side by side merge into one label (`p.2, p.3`).
- **PDF preview with highlight and zoom**: tap a citation to open that page with the cited passage highlighted. It's a side panel on desktop and a bottom sheet on mobile, with Prev/Next, zoom from 50% to 300%, keyboard shortcuts (←/→, +/−, 0, Esc) and pinch-zoom. On a phone the page opens zoomed in to readable text, scrolled to the passage.
- **Sample PDF**: "Try with a sample PDF" loads a small made-up handbook, so you can try the app without a file of your own.
- **Real upload progress**: Uploading (bytes sent) → Reading pages → Indexing (chunks embedded so far, streamed by the server) → Ready. If a step fails, it's marked with the reason.
- **Suggested questions** once a PDF is ready, plus one-click copy for each answer (citations copied as `(p.4)`).
- **Mobile-first, accessible UI**: works from 320px wide, in light and dark mode, with keyboard and screen reader support (a citation is read as "Open sample.pdf, page 4", and focus returns to it when the preview closes).
- **Private by design**: each browser session gets its own index. Each file is deleted from the server right after indexing, page previews are drawn in your browser from your own copy, and idle sessions are cleared after 30 minutes.

---

## 📸 Screenshots

| Desktop | Mobile |
| :---: | :---: |
| <img src="docs/screenshots/desktop-answer.png" alt="Desktop: answer listing the safety rules, with a p.2 citation" width="560"><br>A streamed answer with its page citation | <img src="docs/screenshots/mobile-answer.png" alt="Mobile: answer about dinner and drones with p.4 and p.3 citations" width="220"><br>Each fact cites its own page on a phone |

| PDF preview | Out-of-scope question |
| :---: | :---: |
| <img src="docs/screenshots/preview-highlight.png" alt="Mobile: bottom sheet showing page 4 of the PDF at 200% with the cited passage highlighted" width="220"><br>Tapping `p.4` opens the page, zoomed to readable text, with the passage highlighted | <img src="docs/screenshots/refuse.png" alt="Desktop: a question about the FIFA World Cup is answered with 'I couldn't find this in your documents'" width="560"><br>Questions the PDF can't answer are refused, not guessed |

---

## 🏛️ Architecture

```
[ Your PDF ] ──upload──► (pypdf) page text          the upload is deleted after indexing
                                │
                                ▼ (own chunker: ~900 chars, overlap, never crosses a page)
                   [ Chunks with file + page ]
                                │
                                ▼ (fastembed · BAAI/bge-small-en-v1.5 · ONNX)
                   [ 384-dim normalized vectors ]
                                │
                                ▼
          [ FAISS index, one per browser session, in memory ]
                                ▲
                                │ (cosine similarity, top-k, relevance floor)
                                │
[ Question ] ──► [ Retrieve ] ──┴──► [ Groq · gpt-oss-120b ] ──► NDJSON stream to the browser:
                       │                                        sources (file, page, chunk text)
                       └─ nothing relevant? "not found",        → tokens → done
                          no LLM call                                     │
                                                                  tap a p.4 chip
                                                                          ▼
              [ Your own copy of the PDF, kept in the browser ] ──► pdf.js draws the page
                                                                    and highlights the chunk
```

How it's built, and why:

- **No PyTorch.** `fastembed` runs the embedding model on ONNX Runtime, so the whole app fits Render's 512 MB free tier (measured peak: about 290 MB, see [Tests & Eval](#-tests--eval)).
- **Chunks never cross pages,** so every citation points at exactly one page.
- **Two guards against made-up answers.** A cosine-similarity floor (`MIN_RELEVANCE`, tuned with the eval) refuses off-topic questions before calling the LLM. For on-topic questions the PDF can't answer, the model replies with a fixed marker that the server turns into a friendly "not found" message.
- **Summary questions get a wider net.** "What is this document about?" matches any document weakly, so [`app/intent.py`](app/intent.py) spots summary-style questions and sends more excerpts in reading order, starting with page 1. A summary of a named subject is still checked against that subject, so "Summarize the history of France" is refused.
- **Previews never touch the server.** Keeping PDFs on the server would not fit in 512 MB, so the browser keeps its own copy and pdf.js draws the page. The server only sends each citation's file, page and chunk text. pypdf and pdf.js extract text a little differently, so both are reduced to lowercase letters and digits before matching ([`app/static/highlight.js`](app/static/highlight.js)), with a start-and-end fallback.
- **pdf.js is self-hosted and lazy.** It's pinned in `app/static/vendor/pdfjs/` (no CDN) and loads only when a preview first opens. Static files are gzipped (pdf.js is about 550 KB over the wire); the answer stream is not, so it still arrives word by word.
- **In-memory sessions,** no database, nothing kept on disk. The trade-off: the server runs with **one worker**, and a restart clears all sessions.
- **pypdf instead of PyMuPDF,** because PyMuPDF is AGPL, which doesn't fit an MIT project.

---

## 📁 Project Structure

```
.
├── app/
│   ├── main.py               # FastAPI app: session cookie, static gzip, cache headers
│   ├── routes.py             # API routes (upload, sample, ask, clear, session, health)
│   ├── rag.py                # Indexing steps, retrieval and the answer stream
│   ├── intent.py             # Spots summary-style questions
│   ├── pdf_loader.py         # pypdf → page text, scanned-PDF detection
│   ├── chunker.py            # Overlapping chunks that never cross a page
│   ├── embeddings.py         # fastembed (ONNX) wrapper
│   ├── vector_store.py       # FAISS inner-product index
│   ├── llm.py                # Groq streaming client and prompt
│   ├── sessions.py           # Per-browser sessions with idle cleanup
│   ├── rate_limit.py         # Requests per IP per minute
│   ├── config.py             # Settings from environment variables
│   ├── assets.py             # ?v= cache-busting for static files
│   └── static/
│       ├── index.html, styles.css, app.js
│       ├── citations.js      # [n] markers → page chips
│       ├── preview.js        # PDF preview dialog
│       ├── highlight.js      # Finds the cited passage on the page
│       ├── zoom.js           # Zoom levels and canvas size limits
│       └── vendor/pdfjs/     # pdf.js 6.5.438 legacy build (Apache-2.0)
├── eval/
│   ├── sample.pdf            # 5-page made-up handbook (also the in-app sample)
│   ├── make_sample_pdf.py
│   ├── questions.json        # Eval questions with expected pages
│   └── run_eval.py           # Retrieval accuracy + threshold sweeps
├── scripts/
│   ├── download_model.py     # Downloads the embedding model (used in the Render build)
│   └── memory_check.py       # Peak RAM while indexing a 100-page PDF
├── tests/                    # pytest (Groq mocked) + tests/js (node --test)
├── docs/                     # demo.gif and screenshots
├── requirements.txt          # Runtime dependencies (no PyTorch)
├── requirements-dev.txt      # + pytest
├── render.yaml               # Render Blueprint
├── .env.example
└── LICENSE                   # MIT
```

---

## ⚙️ Setup

### 1. Clone
```bash
git clone https://github.com/sunil-gohel/pdf-rag-chatbot.git
cd pdf-rag-chatbot
```

### 2. Create a virtual environment & install dependencies
You need Python 3.11 (`python3.11 --version`).
```bash
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
python scripts/download_model.py
```
The embedding model (~65 MB) is downloaded once into `.model_cache/`.

### 3. Configure environment variables
```bash
cp .env.example .env
```
Then open `.env` and paste your Groq key (free at [console.groq.com/keys](https://console.groq.com/keys)):
```env
GROQ_API_KEY="your-groq-api-key"
```
`.env` is git-ignored. Never commit it.

### 4. (Optional) Other settings
All settings are environment variables, listed in [`.env.example`](.env.example):

| Variable | Default | Meaning |
| :--- | :--- | :--- |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Any Groq chat model, for example `openai/gpt-oss-20b` for faster answers |
| `GROQ_REASONING_EFFORT` | `low` | `low`, `medium` or `high` (the reasoning text is never shown) |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Any fastembed text model |
| `MAX_UPLOAD_MB` / `MAX_PAGES` / `MAX_DOCS_PER_SESSION` | `10` / `100` / `5` | Upload limits (the UI shows the real values) |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `900` / `150` | Characters |
| `TOP_K` / `MIN_RELEVANCE` | `4` / `0.48` | Retrieval |
| `SUMMARY_TOP_K` / `SUMMARY_MIN_RELEVANCE` / `SUMMARY_TOPIC_MIN_RELEVANCE` | `8` / `0.30` / `0.60` | Retrieval for summary questions |
| `SESSION_TTL_MINUTES` | `30` | Idle time before a session is deleted |
| `RATE_LIMIT_PER_MINUTE` | `20` | Uploads + questions per IP per minute |

---

## 🚀 Run

### Step 1: Start the app
```bash
uvicorn app.main:app --reload --workers 1
```
Keep it to **one worker**: sessions live in that process's memory.

### Step 2: Open the chatbot
Go to `http://localhost:8000`, click **Try with a sample PDF** (or drop in your own PDF) and ask a question.

---

## ☁️ Deploy on Render (free tier)

The repo includes [`render.yaml`](render.yaml), a Render Blueprint for one free web service that serves both the API and the UI:

1. Push the repo to GitHub.
2. In Render, choose **New → Blueprint** and pick the repo.
3. Set `GROQ_API_KEY` in the service's **Environment** settings in the Render dashboard. It's marked `sync: false` in `render.yaml`, so the key is never stored in the repo.
4. Deploy.

What `render.yaml` sets up:

- **Build**: installs `requirements.txt` and downloads the embedding model, so no visitor waits for a download.
- **Start**: `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 1`. **One worker**, because sessions are in memory and more workers would split them up.
- **Python**: `PYTHON_VERSION=3.11.11` (Render needs a full version; `.python-version` says `3.11` for local tools).
- **Health check**: `/health`.
- **Memory**: peak about 290 MB of the 512 MB limit (see [Tests & Eval](#-tests--eval)).

> Free Render services sleep after ~15 minutes without traffic, so the first request after that can take up to a minute. A restart or redeploy also clears all sessions.

---

## 🔌 API Endpoints

Each browser is identified by an HTTP-only session cookie (`pdfchat_session`), set on the first request. Streaming endpoints return newline-delimited JSON (`application/x-ndjson`).

| Endpoint | Method | Description |
| :--- | :--- | :--- |
| `/` | `GET` | The chat interface. |
| `/health` | `GET` | Health check: `{status, embedding_model_loaded, llm_configured, active_sessions}`. |
| `/api/session` | `GET` | This session's documents, the upload limits for the UI, and whether the LLM is configured. |
| `/api/documents` | `POST` | Upload one PDF (`multipart/form-data`, field `file`). File problems (not a PDF, too big, too many pages, scanned) come back as a plain 4xx with a message. Otherwise it streams indexing progress: `stage` `{pages, done, total}`, `progress` `{done, total}` (repeated), then `done` `{document, documents}` or `error` `{message}`. |
| `/api/documents/sample` | `POST` | Index the bundled sample PDF. Same stream as `/api/documents`. |
| `/api/sample.pdf` | `GET` | The sample PDF file, so the browser can preview it even after a reload. |
| `/api/documents` | `DELETE` | Clear this session's documents. Other sessions aren't affected. |
| `/api/ask` | `POST` | Ask a question: JSON `{"question": "..."}`. Streams `sources` `{sources: [{n, doc, page, score, text}]}` just before the first word, then `token` `{text}` (repeated), then `done`; or `no_answer` `{message}` when the PDFs don't cover it; or `error` `{message}` (for example a Groq rate limit). |

Uploads and questions are rate limited per IP (`RATE_LIMIT_PER_MINUTE`; HTTP 429 when exceeded).

---

## 📋 Tech Stack

- **Backend**: Python 3.11, FastAPI, uvicorn
- **LLM**: Groq SDK, `openai/gpt-oss-120b`, streaming
- **Embeddings**: `fastembed` with `BAAI/bge-small-en-v1.5` (ONNX Runtime, 384 dimensions)
- **Vector search**: `faiss-cpu`, exact inner product on normalized vectors (cosine)
- **PDF extraction**: `pypdf`
- **PDF preview**: [pdf.js](https://github.com/mozilla/pdf.js) 6.5.438, legacy build (supports older iOS Safari), self-hosted
- **Frontend**: HTML, CSS and vanilla JavaScript, no build step
- **Hosting**: Render free web service

---

## 🧪 Tests & Eval

```bash
pytest                          # 110 tests, Groq is mocked (no key needed); also runs the 26 JS tests if Node is installed
node --test tests/js/*.test.mjs # the JS tests alone: citations, passage highlighting, zoom
python eval/run_eval.py         # retrieval accuracy + threshold sweeps
python scripts/memory_check.py  # peak RAM while indexing a 100-page PDF
```

[`eval/run_eval.py`](eval/run_eval.py) indexes `eval/sample.pdf` with the real embedding model and asks the questions in [`eval/questions.json`](eval/questions.json): 10 with a known answer page, 2 off-topic, 1 near-topic question that the PDF can't answer, and 9 summary-style questions.

| Check | Result |
| :--- | :--- |
| Right page ranked first (hit@1) | **9/10** |
| Right page among the excerpts sent to the LLM (hit@4) | **10/10** |
| Off-topic questions refused | **2/2**, for any `MIN_RELEVANCE` from 0.42 to 0.52 (default 0.48) |
| Summary checks | **9/9**: whole-document summaries start at page 1, topic summaries reach their pages, off-topic summaries are refused |
| Topic-summary floor | Works for any `SUMMARY_TOPIC_MIN_RELEVANCE` from 0.54 to 0.66 (default 0.60) |

The near-topic question scores like a real one, so retrieval can't reject it; the LLM's "not in documents" rule handles that case. The sample is small (5 pages), so treat these numbers as a sanity check, not a benchmark.

Memory (`scripts/memory_check.py`, Mac, Python 3.11): app imports 94 MB, embedding model loaded 288 MB, after indexing 100 pages / 500 chunks 204 MB. **Peak 288 MB**, 56% of Render's 512 MB. Numbers on Linux differ a little.

---

## ⚠️ Limitations

- **Scanned PDFs aren't supported.** There's no OCR; image-only PDFs get a clear message.
- **One question at a time.** There's no chat memory for follow-ups like "tell me more".
- **Data is temporary.** A restart, a redeploy or the free tier's sleep clears all sessions.
- **Previews need the file in this tab.** The server never keeps your PDF, so after a page reload the preview asks you to choose the file again and shows the cited text meanwhile. The sample PDF always works.
- **Single worker:** fine for a demo, not for heavy traffic.
- **The rate limit is a courtesy guard.** It trusts the first `X-Forwarded-For` address, which a client can fake.
- **English-first embeddings.** Questions in other languages retrieve less reliably.
- **Text extraction quality** depends on the PDF. Tables and multi-column pages can come out jumbled.

Next up: follow-up questions with short chat history, OCR for scanned PDFs, a multilingual embedding model, removing a single document, and a larger eval set with LLM answer grading.

## 📄 License

MIT License — see [LICENSE](LICENSE). © 2026 Sunil Gohel

## 🙏 Acknowledgements

- Architecture idea inspired by open-source RAG demos; all code written from scratch.
- [pdf.js](https://github.com/mozilla/pdf.js) by Mozilla (Apache-2.0), bundled in [`app/static/vendor/pdfjs/`](app/static/vendor/pdfjs/) with its [LICENSE](app/static/vendor/pdfjs/LICENSE). The text-layer CSS in `styles.css` is adapted from pdf.js's `pdf_viewer.css`.
