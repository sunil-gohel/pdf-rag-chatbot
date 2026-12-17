# PDF RAG Chatbot

Upload PDFs and ask questions about them. Answers stream in word by word, come **only** from your documents, and cite the file and page each fact came from. If the answer isn't in your PDFs, the app says so instead of guessing.

Architecture inspired by open-source RAG demos; all code written from scratch.

## Screenshots

| View | Status |
| --- | --- |
| Desktop | _Coming soon_ |
| Mobile | _Coming soon_ |
| Answer with citations | _Coming soon_ |

<!--
To show the screenshots: save these files in docs/, then replace the table
above with the lines below.

![Desktop: documents panel and chat](docs/screenshot-desktop.png)
![Mobile layout](docs/screenshot-mobile.png)
![Streaming answer with page citations](docs/screenshot-citations.png)
-->

## What it does

- **Try it without a file**: "Try with a sample PDF" loads a small made-up handbook, so a visitor can test the app in one click.
- **Upload PDFs** by drag and drop or file picker. Up to 5 PDFs per session, each up to 10 MB and 100 pages (all configurable).
- **Real upload progress**: Uploading (bytes sent) → Reading pages → Indexing (chunks embedded so far, streamed by the server) → Ready. If something fails, the step that failed is marked with the reason.
- **Suggested questions** once a PDF is ready: "What is this document about?", "List the key points", "What are the important dates or numbers?".
- **Ask questions** in plain language and get a **streaming answer**.
- **Page citations inline**: every fact carries a small label with the page it came from, like `p.4`. With more than one PDF the label names the file too (`sample.pdf · p.4`, long names shortened). Citations side by side merge into one label (`p.2, p.3`).
- **PDF preview on citation tap**: tapping a citation opens that page of the PDF, with the passage the answer came from highlighted. It opens as a side panel on desktop and a bottom sheet on mobile (swipe down, Esc or tap outside to close), with Prev/Next and ←/→ to move between pages. Zoom goes from 50% to 300% of the panel width (−/+ buttons or keys, 0 or "Fit width" to reset), and pinch-zoom still works. On a phone the page opens zoomed in so body text is about 14px, scrolled to the highlighted passage. Screen readers hear "Open sample.pdf, page 4", and focus goes back to the citation on close.
- **Copy an answer** with one click. Citations are copied as `(p.4)`.
- **Refuses honestly**: if nothing in your PDFs is relevant, or the model finds no answer in the excerpts, you get "I couldn't find this in your documents" instead of general knowledge.
- **Private per browser session**: each browser gets its own index. Clearing documents only affects your session, and idle sessions are deleted after 30 minutes. The uploaded file is deleted from the server right after indexing; only the session's index stays, in memory. Page previews are drawn in your browser from your own copy.
- **Clear messages** for scanned (image-only) PDFs, files that are too big or too long, rate limits, AI service errors and a sleeping free-tier server.
- **Responsive UI** for desktop and mobile, light and dark mode.

## Architecture

```mermaid
flowchart LR
    subgraph Browser
        UI["HTML / CSS / JS<br/>(no build step)"]
    end

    subgraph Server["FastAPI · 1 uvicorn worker"]
        API["routes.py<br/>upload · ask · clear · health"]
        S["sessions.py<br/>session UUID → own index<br/>30 min idle cleanup"]
        L["pdf_loader.py<br/>pypdf → page text"]
        C["chunker.py<br/>overlapping chunks<br/>+ file + page"]
        E["embeddings.py<br/>fastembed (ONNX)<br/>bge-small-en-v1.5"]
        V["vector_store.py<br/>FAISS inner product<br/>(cosine)"]
        LLM["llm.py<br/>Groq streaming"]
    end

    G[("Groq API<br/>openai/gpt-oss-120b")]

    UI -- "PDF upload" --> API
    API --> L --> C --> E --> V
    API --- S
    S --- V
    UI -- "question" --> API
    API -- "embed query, top-k" --> V
    API -- "relevant excerpts" --> LLM --> G
    LLM -- "NDJSON stream:<br/>sources → tokens → done" --> UI
```

**Upload:** the PDF is read in memory, split into page-numbered text, chunked, embedded, and added to that session's FAISS index. The upload (and any temp file the web server spooled it to) is then deleted.

**Ask:** the question is embedded and the closest chunks are retrieved. Chunks below a relevance threshold are dropped. If none are left, the app answers "not found" without calling the LLM. Otherwise the numbered excerpts go to Groq with strict instructions to use only them and cite `[n]`. The reply streams to the browser as newline-delimited JSON. Just before the first word, the server sends which file and page each excerpt number `[n]` belongs to (no excerpt text), so the browser can show `[1]` as `p.4` while the answer is still streaming.

## Tech stack

| Part | Choice |
| --- | --- |
| Backend | Python 3.11, FastAPI, uvicorn |
| PDF text | `pypdf` (BSD) |
| Chunking | Own splitter with overlap, never crosses a page |
| Embeddings | `fastembed` with `BAAI/bge-small-en-v1.5` (ONNX Runtime, 384 dimensions) |
| Vector search | `faiss-cpu`, exact inner product on normalized vectors |
| LLM | Groq SDK, `openai/gpt-oss-120b`, streaming |
| Frontend | Plain HTML, CSS and JavaScript served by FastAPI |
| PDF preview | [pdf.js](https://github.com/mozilla/pdf.js) 6.5.438 (legacy build, Apache-2.0), self-hosted in `app/static/vendor/pdfjs/`, loaded on first use |
| Hosting | Render free web service (`render.yaml`) |
| Tests | `pytest`, with a fake embedder and mocked Groq client |

## Design decisions

- **No torch.** `sentence-transformers` pulls in PyTorch, which doesn't fit Render's 512 MB free tier. `fastembed` runs the same kind of model on ONNX Runtime. Measured peak memory is about 290 MB (see [Memory](#memory)).
- **pypdf instead of PyMuPDF.** PyMuPDF is AGPL, which doesn't fit an MIT project.
- **One service, custom UI.** FastAPI serves the API and the static frontend from one process: one URL, one cold start, less memory than a separate Streamlit service, and full control over the design.
- **Chunks never cross pages,** so every citation points at exactly one page.
- **Two guards against made-up answers.** A cosine-similarity floor (`MIN_RELEVANCE`, tuned with the eval) refuses off-topic questions before calling the LLM. For questions that are on-topic but not answered by the PDF, the model is told to reply with a fixed marker, which the server turns into a friendly "not found" message.
- **Summary questions get a wider net.** "What is this document about?" is vague, so it matches the document weakly and would fail the normal relevance floor. [`app/intent.py`](app/intent.py) spots summary-style questions. A whole-document summary sends more excerpts (`SUMMARY_TOP_K`), always includes the start of each PDF, and puts them in reading order. A summary of a named subject ("Summarize the history of France") is checked against that subject alone, with its own floor (`SUMMARY_TOPIC_MIN_RELEVANCE`), so a summary-shaped question can't sneak an off-topic subject past the guard.
- **Reasoning stays hidden.** gpt-oss models think before answering. The app sends `include_reasoning=false` so that text never reaches the user, and `reasoning_effort` (default `low`) is configurable.
- **In-memory sessions.** No database, and nothing kept on disk. The trade-off is that the server must run with **one uvicorn worker** and data is lost on restart (see limitations).
- **PDF previews never touch the server.** Keeping PDFs on the server for previews would not fit in 512 MB (5 files × 10 MB × up to 100 sessions). Instead the browser keeps its own copy of each uploaded file and pdf.js draws the page right there; the server only sends each citation's file name, page and chunk text. The chunk text is used to find and highlight the passage: pypdf (server) and pdf.js (browser) extract text a little differently, so both sides are reduced to lowercase letters and digits before matching ([`app/static/highlight.js`](app/static/highlight.js)), with a start-and-end fallback, and a "Couldn't mark the exact passage" note if neither works.
- **pdf.js is self-hosted and lazy.** It's pinned and served from this app (no third-party CDN request, and the same `?v=` cache-busting as the other files). It loads only when a preview is first opened, so the first page load doesn't grow. The legacy build is used because the modern one relies on brand-new JavaScript features that older iOS Safari lacks. Static files are gzipped (pdf.js: about 550 KB over the wire); the answer stream is not, so it still arrives word by word.
- **Honest UI.** The limits shown in the UI come from the server's real settings. Features that don't exist (like scanned-PDF OCR or chat history) aren't shown.

## Run it locally (Mac)

You need Python 3.11 (`python3.11 --version`) and a free Groq API key from <https://console.groq.com/keys>.

```bash
git clone https://github.com/sunil-gohel/pdf-rag-chatbot.git
cd pdf-rag-chatbot
python3.11 -m venv .venv
source .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env          # then open .env and paste your GROQ_API_KEY
python scripts/download_model.py
uvicorn app.main:app --reload --workers 1
```

Open <http://localhost:8000>. Try it with [`eval/sample.pdf`](eval/sample.pdf), a small made-up handbook.

### Tests, eval and memory check

```bash
pytest                          # 110 tests, Groq is mocked (no key needed); also runs the JS tests if Node is installed
python eval/run_eval.py         # retrieval accuracy + threshold sweep
python scripts/memory_check.py  # peak RAM while indexing a 100-page PDF
```

## Evaluation

[`eval/run_eval.py`](eval/run_eval.py) indexes `eval/sample.pdf` with the real embedding model and asks the questions in [`eval/questions.json`](eval/questions.json): 10 with a known answer page, 2 off-topic, 1 near-topic question that the PDF can't answer, and 9 summary-style questions. Results on the current settings:

- **hit@1: 9/10**, **hit@4: 10/10** (the right page is in the excerpts sent to the LLM for every question).
- Threshold sweep: every answerable question keeps its page and both off-topic questions are refused for any `MIN_RELEVANCE` between **0.42 and 0.52**. The default is **0.48**.
- The near-topic question scores like a real one, so retrieval can't reject it. The LLM's "not in documents" rule handles that case.
- **Summary checks: 9/9.** The three suggested questions send all 5 pages, starting with page 1. Topic summaries (safety rules, data policy, meals) reach their pages. Summary-shaped off-topic questions (history of France, World War 2, quantum computing) are refused before the LLM is called.
- Topic-gate sweep: all on-topic summaries are kept and all off-topic ones refused for any `SUMMARY_TOPIC_MIN_RELEVANCE` between **0.54 and 0.66**. The default is **0.60**.

The sample is small (5 pages), so treat these numbers as a sanity check, not a benchmark.

## Memory

`scripts/memory_check.py` on a Mac (Python 3.11):

| Stage | RSS |
| --- | --- |
| Python + app imports | 94 MB |
| Embedding model loaded | 288 MB |
| After indexing 100 pages / 500 chunks | 204 MB |
| **Peak** | **288 MB** (56% of 512 MB) |

Numbers on Linux will differ a little. Check Render's metrics after deploying.

## Deploy on Render (free)

1. Push this repo to GitHub.
2. In Render, choose **New → Blueprint** and pick the repo. Render reads [`render.yaml`](render.yaml).
3. When asked, paste your `GROQ_API_KEY`. It's stored as a secret env var, never in the repo.
4. Deploy. The build installs dependencies and downloads the embedding model. The app also loads the model at startup, so no user request waits for a download.

Important settings in `render.yaml`:

- `PYTHON_VERSION=3.11.11`. Render needs a full version in this variable. `.python-version` says `3.11` for local tools.
- The start command uses **`--workers 1`**. Sessions live in memory, so more workers would split them up.
- Health check on `/health`.

## Configuration

All settings are environment variables. See [`.env.example`](.env.example).

| Variable | Default | Meaning |
| --- | --- | --- |
| `GROQ_API_KEY` | (none) | Required for answers |
| `GROQ_MODEL` | `openai/gpt-oss-120b` | Any Groq chat model, for example `openai/gpt-oss-20b` for faster answers |
| `GROQ_REASONING_EFFORT` | `low` | `low`, `medium` or `high` |
| `EMBEDDING_MODEL` | `BAAI/bge-small-en-v1.5` | Any fastembed text model |
| `EMBEDDING_CACHE_DIR` | `.model_cache` | Where the model is downloaded |
| `MAX_UPLOAD_MB` / `MAX_PAGES` / `MAX_DOCS_PER_SESSION` | `10` / `100` / `5` | Upload limits |
| `CHUNK_SIZE` / `CHUNK_OVERLAP` | `900` / `150` | Characters |
| `TOP_K` / `MIN_RELEVANCE` | `4` / `0.48` | Retrieval |
| `SUMMARY_TOP_K` / `SUMMARY_MIN_RELEVANCE` | `8` / `0.30` | Retrieval for whole-document summaries |
| `SUMMARY_TOPIC_MIN_RELEVANCE` | `0.60` | Floor for summaries of a named subject |
| `SESSION_TTL_MINUTES` | `30` | Idle time before a session is deleted |
| `RATE_LIMIT_PER_MINUTE` | `20` | Uploads (including the sample PDF) + questions per IP per minute |

## Limitations

- **Scanned PDFs aren't supported.** There's no OCR; image-only PDFs get a clear message.
- **One question at a time.** Each question is answered on its own; there's no chat memory for follow-ups like "tell me more".
- **Data is temporary.** A restart, a redeploy or Render's free-tier sleep wipes all sessions, and users must upload again.
- **Single worker** means one server process handles everyone, which is fine for a demo, not for heavy traffic.
- **Slow on the free tier.** Render free instances sleep after inactivity (the first visit can take about a minute) and have little CPU, so indexing a large PDF can take a while.
- **The rate limit is a courtesy guard.** It trusts the first `X-Forwarded-For` address, which a client can fake.
- **English-first embeddings.** `bge-small-en-v1.5` is an English model; questions in other languages retrieve less reliably.
- **Previews need the file in this tab.** The server never keeps your PDF, so after a page reload the preview asks you to choose the file again (it shows the cited text meanwhile). The sample PDF always works because it's bundled with the app.
- **Text extraction quality** depends on the PDF. Complex layouts, tables and multi-column pages can come out jumbled.

## Roadmap

- Follow-up questions with short chat history
- OCR for scanned PDFs (for example Tesseract, if memory allows)
- A multilingual embedding model option
- Remove a single document instead of clearing all
- A larger eval set, including LLM answer grading

## License

[MIT](LICENSE) © 2026 Sunil Gohel
