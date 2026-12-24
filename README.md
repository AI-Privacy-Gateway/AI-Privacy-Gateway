# AI Privacy Gateway (Doppel)

> **Tagline:** *Looks like your data. Acts like your data. Never is your data.*

A local-first AI privacy gateway that intercepts prompts and file uploads in the browser, masks PII before it reaches the LLM, and stores the mapping locally — **no PII ever leaves your machine.**

## Table of Contents

1. [How It Works](#how-it-works)
2. [Architecture](#architecture)
3. [Quickstart](#quickstart)
4. [Chrome Extension](#chrome-extension)
5. [Local Backend](#local-backend)
6. [Detection Engine](#detection-engine)
7. [File Masking](#file-masking)
8. [API Endpoints](#api-endpoints)
9. [Security Model](#security-model)
10. [Cloud Backend](#cloud-backend)
11. [Admin Dashboard](#admin-dashboard)
12. [Configuration](#configuration)
13. [Tests](#tests)
14. [Deployment](#deployment)
15. [Evaluation](#evaluation)
16. [Project Structure](#project-structure)
17. [Key Design Decisions](#key-design-decisions)
18. [Team](#team)

---

## How It Works

```
User types prompt / uploads file in ChatGPT
         │
         ▼
  Chrome Extension (chrome.debugger + CDP Fetch domain)
    Intercepts at the NETWORK layer — below page, page SW, and page CSP
         │
         ▼
  Local Backend (FastAPI, 127.0.0.1:8765)
    ├── 1. DETECT (Tier 1 regex+checksums ∥ Tier 2 GLiNER2-PII)
    ├── 2. MERGE (union overlaps, strictest action wins)
    ├── 3. MASK (offset-based, never str.replace)
    ├── 4. RESIDUAL SCAN (independent, fail-closed)
    └── 5. RECONSTRUCT (for files: per-segment offset edits)
         │
         ▼
  Masked text/file sent to ChatGPT (LLM only sees surrogates)
         │
         ▼
  ChatGPT responds (with fake values)
         │
         ▼
  Replies show the surrogates by default. If the user turns on "Show real values",
  a content script swaps them back in the page (display only), which puts the real
  values in the DOM where the site's own scripts can read them. Values redacted
  without storage (e.g. [REDACTED:CREDIT_CARD]) always stay redacted.
```

**PII never crosses the network.** Only masked surrogates are sent to OpenAI. The one exception to "never in the page" is the optional, off-by-default "Show real values" switch: with it on, real values are written into the page for you to read, and the site's scripts can see them.

---

## Architecture

### Two-Process Local Design

```
┌─────────────────────────────────────────────────────────────────────┐
│  BROWSER                                                             │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │  Service Worker (the enforcement point)                       │    │
│  │  ├── chrome.debugger.attach({tabId}, "1.3")                  │    │
│  │  ├── Fetch.enable (CDP network-layer interception)           │    │
│  │  ├── On Fetch.requestPaused → mask → Fetch.continueRequest   │    │
│  │  ├── per-tab queues kept in chrome.storage.session            │    │
│  │  └── holds the install token                                  │    │
│  └──────────────────────────────────────────────────────────────┘    │
│  ┌──────────────────────────────────────────────────────────────┐    │
│  │  Content scripts (convenience only, never the safety net)     │    │
│  │  ├── file-interceptor: masks a picked file before upload      │    │
│  │  └── demask: shows real values in replies (opt-in, display)    │    │
│  └──────────────────────────────────────────────────────────────┘    │
└─────────────────────────────────────────────────────────────────────┘
                                     │ HTTP (127.0.0.1:8765)
┌────────────────────────────────────┼─────────────────────────────────┐
│  LOCAL BACKEND (trusted)            ▼                                 │
│                                                                     │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  dlp_core — Detection Engine (pure Python)          │   │
│  │                                                                │   │
│  │  ┌─────────────────────────────────────────────────────────┐  │   │
│  │  │  DetectionPipeline (parallel tiers, timeouts, degraded) │  │   │
│  │  │                                                         │  │   │
│  │  │  ┌──────────┐  ┌──────────┐                            │  │   │
│  │  │  │ Tier 1   │  │ Tier 2   │                            │  │   │
│  │  │  │ regex    │  │ GLiNER2  │                            │  │   │
│  │  │  │ 24 types │  │ 17 labels│                            │  │   │
│  │  │  │ ~1ms/KB  │  │ ~50-200ms│                            │  │   │
│  │  │  │ CRITICAL │  │ DEGRADED │                            │  │   │
│  │  │  └────┬─────┘  └────┬─────┘                            │  │   │
│  │  │       └──────┬───────┘                                 │  │   │
│  │  │              ▼                                          │  │   │
│  │  │       MergeEngine (union, strictest wins)              │  │   │
│  │  │              ▼                                          │  │   │
│  │  │       OffsetMasker (offset-based, no str.replace)       │  │   │
│  │  │       + Vault (Fernet-encrypted, HMAC-keyed)            │  │   │
│  │  │              ▼                                          │  │   │
│  │  │       ResidualScanner (independent, fail-closed)         │  │   │
│  │  └─────────────────────────────────────────────────────────┘  │   │
│  │                                                                │   │
│  │  ┌─────────────────┐  ┌─────────────────┐  ┌──────────────┐  │   │
│  │  │ SegmentMasker   │  │ Per-format      │  │ Eval harness │  │   │
│  │  │ (for files)     │  │ handlers        │  │ + bake-off   │  │   │
│  │  └─────────────────┘  └─────────────────┘  └──────────────┘  │   │
│  └──────────────────────────────────────────────────────────────┘   │
│                                                                     │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  app/ — FastAPI Layer (thin wrappers)                         │   │
│  │  ├── api/ (mask, demask, mapping, detect, process_file, policies) │
│  │  ├── pipeline/engine.py (shared singleton)                   │   │
│  │  ├── multimodal/ (PDF, Word, Excel, text handlers + OOXML)   │   │
│  │  └── security/ (token, origin check)                        │   │
│  └──────────────────────────────────────────────────────────────┘   │
└─────────────────────────────────────────────────────────────────────┘
```

### Trust Boundaries

- **Browser extension service worker:** the enforcement point. It intercepts at the CDP layer — below page scripts, page workers, and page CSP — and blocks anything it cannot mask. Content scripts only add convenience (masking a picked file early, showing real values in replies); nothing depends on them for safety.
- **Local backend:** All sensitive processing happens here. Same machine, different process, bound to `127.0.0.1`. It only answers the pinned extension ID (plus `DLP_EXTENSION_IDS`) and holds the install token. The vault's keys live in the OS credential store.
- **Cloud (optional):** the control plane for a fleet. It carries policies, deny terms, audit **metadata** (counts, timing, entity types) and device status — never prompt or file content. Three separate credentials: an admin key (dashboard), an enrollment key (can only register a device) and a per-device token (heartbeat, audit write, policy read).

---

## Quickstart

### Prerequisites

- Python 3.12+
- Node.js 18+ (dashboard, website, extension)
- Chrome 116+ (for `chrome.debugger` support)

`scripts/setup_dev_env.sh` creates every virtualenv and installs every dependency in one step.

### 1. Set up the Local Backend

```bash
cd local-backend

# Install dependencies (includes gliner2, torch, transformers for Tier 2, and the shared
# packages/dlp_core package as an editable install)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Start the backend
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8765 --reload
```

Verify:
```bash
curl http://127.0.0.1:8765/health
# → {"status":"ok","service":"pii-gateway-backend","version":"1.0.0","tier1":"ready","tier2":"warming_up"}
```

On first start, Tier 2 (GLiNER2) loads in a background thread (~10-30s). Until ready, `/health` reports `"tier2":"warming_up"` and name detection is unavailable (degraded mode).

For a managed install (pinned model, service that restarts at login) see [Deployment](#deployment).

### 2. Load the Chrome Extension

1. Open `chrome://extensions` in Chrome
2. Enable **Developer Mode** (top right toggle)
3. Click **Load unpacked** → select the `extension/` folder
4. Accept the `debugger` permission warning
5. Visit `chatgpt.com` or `gemini.google.com` — a yellow banner appears: "Doppel is debugging this browser"

### 3. Test It

Type a prompt in ChatGPT containing PII:
> "My name is Farah Ahmed, my card is 4242424242424242, email sarah@example.com"

The extension will:
1. Intercept the request via CDP `Fetch.requestPaused`
2. Send to backend for detection + masking
3. Replace the body with masked text
4. Forward the masked request via `Fetch.continueRequest` (base64-encoded)
5. Re-attach itself if Chrome drops the debugger, and keep its per-tab state across service-worker restarts

Attached files (PDF, Word, Excel) are intercepted the same way and sent to `/api/process_file`;
the masked file is what gets uploaded. Anything that can't be masked is blocked.

ChatGPT receives: "My name is [FAKE NAME], my card is [REDACTED:CREDIT_CARD], email [FAKE EMAIL]". In the page you keep seeing your own name and email; the card stays redacted.

---

## Chrome Extension

Chrome extension (Manifest V3) that masks sensitive data **before it leaves the browser** on
ChatGPT and Gemini, by rewriting network requests with the local backend's output.

### How it works

The service worker attaches `chrome.debugger` to ChatGPT/Gemini tabs and uses the Chrome
DevTools Protocol `Fetch` domain to pause matching requests *below* page scripts, workers and
CSP. That interception path needs no content scripts, so the page's own code never sees real PII
flow through it. Two small content scripts sit alongside it for the two things the network layer
cannot do — swap a file *before* the page reads it (`src/content/file-interceptor.js`) and
restore real values in replies (`src/content/demask.js`, off by default). Both are described
below.

For each paused request the worker classifies it, reads the full body, sends the sensitive
parts to the local backend (`http://127.0.0.1:8765`), and continues the request with the
masked body.

| Site | Intercepted request | What is masked |
|------|---------------------|----------------|
| ChatGPT | `/backend-api/f/conversation` | prompt text, attachment names |
| ChatGPT | `/f/conversation/prepare` | draft text |
| ChatGPT | `/backend-api/files` + blob `PUT` | file name; file bytes (PDF, Word, Excel) |
| Gemini | `StreamGenerate` (`f.req`) | prompt text |
| Gemini | resumable upload / multipart upload | file name; file bytes (PDF, Word, Excel) |

Text goes to `/api/mask`; files go to `/api/process_file`. File type is detected from the
bytes (PDF magic, `word/document.xml` / `xl/workbook.xml` inside the ZIP), not from the name.

### Files: swapped in the page, then verified on the network

ChatGPT uploads files as blobs, which the debugger can't always read reliably. So on
chatgpt.com a small content script (`src/content/file-interceptor.js`) replaces each attached
file with its **masked** version before the page's own code sees it. It covers the file picker,
drag-and-drop and paste. The file goes to the local backend through the service worker; if any
file in a batch can't be masked, none is attached and a red notice explains why.

The network layer still checks the upload: a request whose body matches a file the extension
just masked (by SHA-256, single use) is passed through; anything else is masked or blocked as
below. Gemini has no file-swapping content script — `file-interceptor.js` matches ChatGPT only,
so Gemini file uploads go over the network path; its only content script is `demask.js`.

### Replies: real values shown in the page (optional, off by default)

The model only sees fake values, so its answers contain them. If you turn the popup switch on, `src/content/demask.js` (ChatGPT
and Gemini) restores your real values in the text you see, as it streams in: it asks the service
worker for this conversation's fake→real entries (`/api/mapping` on the local backend, versioned
asked once when the page opens and then only while a reply is changing on the page, at most about once every 1.5 s, so an idle tab makes no requests), and a MutationObserver rewrites the
text nodes that contain a known fake. Replacement is longest-fake-first with word boundaries —
the same rule as the backend's `/api/demask`. Because it works on rendered text, streaming and
reloaded chat history both work. The composer is never touched.

The popup switch **Show real values in replies** is **off by default**, because of an honest limit: the restored values are written into the page's DOM, so the site's own scripts can technically read them, which undoes part of what masking protects. Turn it on only when readability matters more than that. (Turning it off affects new text only; reload to see the fakes again.) `[REDACTED:TYPE]` placeholders for values that are not
stored for restoring (e.g. card numbers) stay as they are.

### Fail closed

If anything goes wrong — body can't be read, backend unreachable or rejects the token,
backend reports `safe_to_send: false`, unsupported file (image, scanned PDF, unknown type),
file over 50 MB — the request is **blocked** (`Fetch.failRequest`), never forwarded unmasked.
Degraded coverage (e.g. the name model still warming up) is surfaced in the popup.

### Staying protected (restarts, detaches, admin lock)

Chrome stops the MV3 service worker after about 30 s idle and may drop the debugger (DevTools opening, another extension). Doppel copes with both:

- **Restarts:** per-tab queues (masked upload names, the authorizations for browser-masked files, Gemini upload names, pending conversation ids) are kept in `chrome.storage.session`: memory only, cleared when the browser closes, metadata only (never file bytes or text). A restarted worker reloads them before it judges the next request.
- **Re-attach:** when the debugger is detached, Doppel re-attaches at once (up to 3 tries), and also when a chat tab is activated or its content script talks to the worker. The exception is the person clicking Cancel on Chrome's debugging bar; that is respected (the badge shows `!`).
- **Admin lock:** set the managed policy `protectionLocked: true` (schema in `managed_schema.json`; Chrome Enterprise / MDM, e.g. a `ExtensionSettings` + 3rd-party `policy` for the extension ID) and users cannot turn protection off; the popup switch is disabled and Cancel no longer stops re-attaching. Policy that cannot be read counts as not locked.

### Backend auth

The worker fetches the per-install token from `GET /token` and sends it as
`Authorization: Bearer <token>`. On a `401` it drops the cached token and retries once. The
local backend only accepts requests from extension origins.

### Install (development)

1. Start the local backend (see [Quickstart](#quickstart)).
2. `chrome://extensions` → enable **Developer mode** → **Load unpacked** → select the `extension/` folder.
3. Accept the debugger warning; open chatgpt.com or gemini.google.com. Chrome shows
   "Doppel is debugging this browser" while attached.

### Test

```bash
cd extension
npm test        # node --test; mocked chrome + CDP, fake backend mirroring the real contract
npm run lint
```

### Limitations

- Replies are restored in the page only (not on the wire); `[REDACTED:TYPE]` values that are not stored stay redacted.
- Images and scanned PDFs are blocked while `DLP_OCR_ENABLED` is off (the default). With the flag
  on, scanned PDF pages are OCR'd, redacted on the image and flattened (ADR 0002); standalone
  images still fail closed until the image handler lands.
- On scanned pages, only **text** is inspected. Photos, faces, logos and other large graphics are
  left as they are (results carry `visual_pii_not_inspected`); signatures, handwriting and stamps
  are not read, only blacked out when they are text-sized, or the page is refused. Text lighter
  than the ink threshold that OCR also misses is not caught. The full list of what is and is not
  covered is in [ADR 0002, "Protection guarantees"](docs/adr/0002-ocr-engine-and-scanned-pdf-redaction.md#protection-guarantees-for-scanned-pages).
- ChatGPT/Gemini change request formats without notice; re-verify on real traffic after updates.

### Timing logs

File masking prints stage timings tagged `[Doppel Timing]`: elapsed milliseconds and sizes or
counts only — never file names, contents, tokens, or vault mappings. Filter on `Doppel Timing`
in the page console for `content.*` stages and in the service worker's console for
`background.*`.

| Stage | What it covers |
|-------|----------------|
| `content.file_array_buffer`, `content.bytes_to_base64`, `content.base64_to_bytes`, `content.construct_file` | page-side work on one file |
| `content.send_message_round_trip` | end-to-end wait on the service worker (which includes the backend call) |
| `content.file_total`, `content.mask_all_total` | one file, then the whole batch |
| `background.get_token` | install-token lookup |
| `background.process_file_http_round_trip` | `/api/process_file` from request to response headers — transfer plus backend, so it does not separate Tier 1 from Tier 2 |
| `background.process_file_response_body_read` | reading the response body |

If `background.process_file_http_round_trip` dominates, the time is on the backend side; add
stage timers there rather than guessing from the extension.

### Layout

```
manifest.json, managed_schema.json
src/background/service-worker.js   # entry: event wiring only (CDP router, popup messages, alarms)
src/background/core.js             # constants, protection on/off + admin lock, shared per-tab state, diagnostics
src/background/backend.js          # local-backend calls (token, mask, file), activity log
src/background/vault-id.js         # conversation → vault id
src/background/cdp.js              # continue/block/body helpers, request classification
src/background/chatgpt.js          # ChatGPT send, prepare, reserve, file PUT, browser-masked files, mapping
src/background/gemini.js           # Gemini send and uploads
src/background/attach.js           # debugger attach/detach/re-attach, badge
src/background/state.js            # per-tab queues persisted in chrome.storage.session
src/background/body.js             # pure helpers: body parsing/building, file sniffing
src/content/file-interceptor.js    # ChatGPT: swap attached files for masked ones (picker/drop/paste)
src/content/demask.js              # ChatGPT + Gemini: show real values in replies
src/popup/                         # stats, attach status, diagnostics
tests/                             # body, sw, sw-resilience, resilience, content, demask tests
```

Dependencies only point one way: `core` ← `backend` / `vault-id` ← `cdp` ← `chatgpt` / `gemini`; `service-worker.js` imports them all.

### Pinned extension ID

`manifest.json` carries a `key`, so the extension ID is always `efcejekkbkbbknfpjgbpkojgnoomggbi`
(unpacked, force-installed, any machine). The local backend only accepts requests whose Origin is
that ID (`origin_check.PINNED_EXTENSION_ID`; a test checks the two stay in sync). If you publish
under a different ID (e.g. the Chrome Web Store), set `DLP_EXTENSION_IDS=<id>[,<id>]` on the backend.
The matching private key is only needed to sign packages; keep it out of the repository.

---

## Local Backend

FastAPI service on `localhost:8765`. Runs the `dlp_core` detection engine
(Tier 1 + Tier 2), offset-based masking, encrypted vault, and an independent
residual scanner that fail-closes if any PII survives.

### Layout

```
packages/dlp_core/                     ← DETECTION ENGINE (shared Python package, `pip install -e`)
├── span.py                            # Span contract (start, end, label, score, source, validated)
├── policy.py                          # Label → Action (REDACT / FAKER / KEEP; unknown = REDACT)
├── merge.py                           # MergeEngine (unions overlaps, strictest action wins)
├── masker.py                          # OffsetMasker (offset-based, no str.replace) + Demasker
├── vault.py                           # InMemoryVault (Fernet-encrypted, HMAC-keyed, thread-safe)
├── detection.py                       # DetectionPipeline (parallel tiers, refiners, timeouts, degraded reporting)
├── residual_scanner.py                # Independent last-gate (checksums only, fail-closed)
├── keystore.py                        # OS credential store for the vault keys (file fallback)
├── segments.py                        # SegmentMasker (per-segment offset edits for files)
├── tier1/                             # Deterministic (regex + validators)
│   ├── engine.py                      # Tier1Engine.scan(text) → list[Span]
│   ├── patterns.py                    # 50+ boundary-safe regex patterns
│   ├── validators.py                  # Luhn, mod-97, ABA, base58check, bech32, JWT, PEM
│   ├── recognizers.py                 # Card/IBAN/AWS/Recovery/DenyTerm recognizers
│   ├── registry.py                    # Single wiring point (add entity = one line)
│   └── config.py                      # Tier1Config (tenant domains, deny-terms, phone switch)
├── tier2/                             # Semantic (GLiNER2-PII)
│   ├── engine.py                      # Tier2Engine — PyTorch, windowed scan with a time budget
│   └── config.py                      # Tier2Config (model, labels, threshold, chunking)
└── eval/                              # Evaluation harness
    ├── metrics.py                     # Char-level leak recall, strict/overlap F1, CI
    ├── run.py                         # Runner (one command reproduces the report)
    ├── make_holdout.py                # Hold-out generator (298 cases, 325 gold spans)
    ├── holdout_v1.jsonl               # Frozen hold-out (tamper-checked)
    └── report.json                    # Tier 1 baseline (0.974 leak recall)

app/                                   ← FASTAPI LAYER (thin wrappers around dlp_core)
├── api/                               # HTTP endpoints
│   ├── mask.py                        # POST /api/mask → DetectionPipeline → OffsetMasker → scan
│   ├── demask.py                      # POST /api/demask → Demasker
│   ├── detect.py                      # POST /api/detect → DetectionPipeline (no masking)
│   └── process_file.py                # POST /api/process_file → multimodal → Pipeline
├── pipeline/
│   └── engine.py                      # Shared singleton: wires dlp_core for FastAPI
├── cloud_sync.py                      # Enroll, heartbeat, audit events, policy + tenant config pull
├── multimodal/                        # File parsers + reconstructors
│   ├── pipeline.py                    # extract → detect → mask → write → verify
│   ├── file_type_detector.py          # type from bytes (zip layout, magic), not the file name
│   └── handlers/                      # PDF, Word, Excel, text/CSV: extract segments, write edits in place
└── security/                          # Per-install token, origin check
```

### Mask endpoint example

```bash
curl -X POST http://127.0.0.1:8765/api/mask \
  -H "Authorization: Bearer $TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"text": "My name is Farah Ahmed, card 4242424242424242", "conversation_id": "chat_123"}'
```

Response:
```json
{
  "masked_text": "My name is [FAKE NAME], card [REDACTED:CREDIT_CARD]",
  "entities_found": 2,
  "entity_types": ["CREDIT_CARD", "PERSON"],
  "leaks": [],
  "safe_to_send": true,
  "degraded": false,
  "blocked": false
}
```

- `degraded: true` → Tier 2 (GLiNER) failed/timed out; names not detected. Send with warning.
- `blocked: true` → Tier 1 (critical) failed. Do NOT send.

### Vault

- **Fernet-encrypted** — real values stored as AES-128-CBC + HMAC tokens
- **HMAC-keyed reverse index** — no plaintext, no brute-forceable hash
- **Bijective** — both directions enforced (real→fake and fake→real)
- **Per-conversation** — same person gets same fake within a chat; different fakes across chats
- **24h TTL** — entries expire and are lazily purged
- **Thread-safe** — RLock on all operations

### Multimodal pipeline details

| Format | Parse | Reconstruct |
|--------|-------|-------------|
| Text (`.txt`, `.md`, `.csv`) | ✅ | ✅ |
| PDF (`.pdf`) | ✅ | ✅ (redaction + insert at position) |
| Word (`.docx`) | ✅ (body + tables + headers/footers) | ✅ |
| Excel (`.xlsx`) | ✅ | ✅ |

Unprocessable files (images, scans, encrypted) are **rejected** — never
silently passed through.

- **File type comes from the bytes, not the name.** A zip is Word if it holds `word/document.xml`,
  Excel if it holds `xl/workbook.xml`; any other zip, legacy `.doc`/`.xls`, or a `.pdf`/`.docx`/`.xlsx`
  name without the matching bytes is rejected as unknown.
- **Tables keep their column header as scan context.** Excel columns, Word table columns and CSV/TSV
  columns are scanned as `Header: value`, so a bare cell under "SSN" or "Phone" is recognised. The header
  text is read-only context and is never edited or written back.
- **Numeric Excel cells are scanned** (a card number stored as a number is masked; the cell becomes text).
- **CSV/TSV** are masked cell by cell with delimiters, quotes and line endings preserved exactly.

### Configuration code examples

#### Tier 1

```python
from dlp_core.tier1 import Tier1Config

config = Tier1Config(
    internal_suffixes=("internal", "intranet", "corp", "lan", "local"),
    tenant_domains=("corp.acme.com",),   # tenant-specific internal domains
    deny_terms=("Project Falcon",),      # words that must never leave
    ignore_loopback_ips=True,
    emit_uncued_phones=False,             # Tier 2 handles uncued phones
)
```

#### Tier 2

```python
from dlp_core.tier2 import Tier2Config

config = Tier2Config(
    model_name="Hager290/gliner2_FT",   # default; the base model is fastino/gliner2-privacy-filter-PII-multi
    threshold=0.3,                        # low = high recall
    chunk_size=384,                       # GLiNER2 token window
    chunk_overlap=64,
    enabled=True,
)
```

#### Policy (label → action)

```python
from dlp_core import Policy, Action

policy = Policy(default=Action.REDACT)  # unknown labels = REDACT (fail-closed)
# Override per tenant:
policy = policy.with_overrides(IP_ADDRESS=Action.REDACT)  # redact all IPs
```

---

## Detection Engine

### Architecture

```
                           text
                             │
                 ┌───────────┼───────────┐
                 ▼           ▼
            ┌─────────┐ ┌─────────┐
            │ Tier 1  │ │ Tier 2  │
            │ regex   │ │ GLiNER2 │
            │ 24 types│ │ 17 types│
            │~1ms/KB  │ │~50-200ms│
            │VALIDATED │ │ MODEL   │
            └────┬────┘ └────┬────┘
                 └─────┬─────┘
                       ▼
              ┌─────────────────┐
              │  MergeEngine    │  unions overlaps, strictest action wins
              └────────┬────────┘
                       ▼
              ┌─────────────────┐
              │  OffsetMasker   │  offset-based, never str.replace
              │  + Vault        │  Fernet-encrypted fake↔real
              └────────┬────────┘
                       ▼
              ┌─────────────────┐
              │ ResidualScanner │  independent, checksums only, fail-closed
              └────────┬────────┘
                       ▼
              masked_text + safe_to_send + degraded
```

### Tier 1 — Deterministic (`dlp_core/tier1/`)

Catches **structured PII** with regex patterns + mathematical validators. Runs first, always, on every input. ~1ms per KB. **Critical** — failure blocks the request.

**24 entity types:**

| Category | Types | Validator |
|----------|-------|-----------|
| Payment (PCI-DSS) | `CREDIT_CARD`, `CVV`, `CARD_EXPIRY` | Luhn + issuer brand |
| Banking | `IBAN`, `SWIFT_BIC`, `ABA_ROUTING`, `BANK_ACCOUNT_NUMBER` | mod-97, 3-7-1 mod-10 |
| Crypto | `CRYPTO_WALLET` | base58check, bech32 |
| Government/Health (HIPAA) | `US_SSN`, `TAX_ID`, `MEDICAL_RECORD_NUMBER`, `HEALTH_INSURANCE_ID` | SSN rules, EIN prefix |
| Contact | `EMAIL`, `PHONE_NUMBER` | RFC 5322, E.164/NANP (cue-anchored) |
| Network (SOC2) | `IP_ADDRESS`, `INTERNAL_URL`, `INTERNAL_HOSTNAME` | ipaddress, tenant config |
| Secrets (SOC2 CC6) | `API_KEY`, `AUTH_TOKEN`, `PRIVATE_KEY`, `CLOUD_SECRET`, `CONNECTION_STRING`, `PASSWORD`, `RECOVERY_CODE` | Prefix + entropy, JWT, PEM, Shannon |

**Eval baseline (frozen hold-out, 298 cases):**
- Character-level leak recall: **0.974**
- Strict F1: **0.975**
- Benign false positives: **1/40**
- P95 latency: **0.45ms**

### Tier 2 — Semantic (`dlp_core/tier2/`)

Uses **GLiNER2-PII**: installs pin our fine-tune `Hager290/gliner2_FT` (from `fastino/gliner2-privacy-filter-PII-multi`, 205M params) for context-dependent PII that Tier 1 can't catch. **Non-critical** — failure degrades (names not detected, request continues with warning).

**17 semantic labels:**

| GLiNER label | Our label | Routing |
|---|---|---|
| person, full_name, first_name, last_name | `PERSON` | FAKER |
| date_of_birth | `DATE_OF_BIRTH` | FAKER |
| address, street_address | `ADDRESS` | FAKER |
| city, state_or_region, postal_code, country | `LOCATION` | FAKER |
| username | `USERNAME` | FAKER |
| password, secret | `PASSWORD` / `SECRET` | REDACT |
| government_id, passport_number, drivers_license_number | `GOVERNMENT_ID` etc. | REDACT |
| sensitive_date | `SENSITIVE_DATE` | FAKER |

**Inference mode:** PyTorch only (`GLiNER2.from_pretrained()` + `extract_entities_long()`; `pip install gliner2 torch transformers`). ONNX export does not work for this model (dynamic control flow), so it is not offered. Speed depends on your CPU: run `python benchmark_tier2.py` and set `DLP_TIER2_PER_KCHAR_S` from the result.

**Threshold:** 0.3 (low = high recall — missed PII = data leak). For production: 0.75 (fewer false positives, 0.986 leak recall).

**Chunking:** GLiNER2's `extract_entities_long()` handles texts > 384 tokens
with built-in chunking (chunk_size=384, overlap=64).

**Failure handling:** Non-critical. If GLiNER fails to load or times out,
`DetectionResult.degraded = True` and the pipeline continues with Tier 1 only.
The API response includes `degraded: true` so the extension can warn the user.

**Bake-off results (461 cases, 6 models tested on Colab GPU):**

| Model | Best F1 | Leak Recall | PERSON F1 | Latency p50 |
|-------|---------|-------------|-----------|-------------|
| **GLiNER2-PII-multi** | **0.896** | **0.986** | **0.953** | 366ms |
| urchade/gliner_multi_pii-v1 | 0.844 | 0.880 | 0.919 | 25ms |
| knowledgator/gliner-pii-base | 0.859 | 0.865 | 0.806 | 15ms |
| nvidia/gliner-PII | 0.817 | 0.959 | 0.630 | 46ms |

GLiNER2 won on F1, leak recall, and PERSON F1. All labels met target threshold — no fine-tuning needed.

### DetectionPipeline (`dlp_core/detection.py`)

Runs all tiers in **parallel** with per-tier timeouts:

```python
result = pipeline.run(text)
result.merged           # disjoint spans to mask
result.blocked          # True if critical detector failed → do NOT send
result.degraded         # True if any detector didn't complete → send with warning
result.uncovered_labels # labels nobody checked (e.g. PERSON while Tier 2 is down)
```

**Fail-closed rules:**
- Tier 1 failure → `blocked = True` (request blocked)
- Tier 2 failure → `degraded = True` (request sent with warning)
- Timeout → detector abandoned, reported as `TIMEOUT`
- Exception → only class name in report (no user text in error messages)
- Stuck detector → remembered, prevents thread pile-up

### Refiners (`RefinerSpec`)

Tier 3 is a post-merge **refiner**, not a detector. Refiners run in order after the merge and may
only suppress spans whose evidence is `MODEL` and whose policy action is `FAKER`; validated or
context-backed spans and `REDACT`/`BLOCK` spans are untouchable. They can never add, move, widen
or relabel a span. Invalid output, a timeout or an exception keeps the pre-refiner spans, so a
broken refiner can only leave more PII masked — it cannot make a request less safe.
`result.refiner_reports` records status, elapsed time and suppression count per refiner.

### MergeEngine (`dlp_core/merge.py`)

- **Unions overlaps** — never drops a span (no partial-overlap leak)
- **Strictest action wins** — `REDACT > FAKER > KEEP`
- **Evidence ranks** — `VALIDATED > CONTEXT > MODEL`, then score, then length
- **Word-boundary snapping** — widens partial detections to whole tokens
- **Fuzz-tested** — 300 random inputs prove the coverage invariant

### OffsetMasker (`dlp_core/masker.py`)

Masks by **character offset**, never by `str.replace`:
- Right-to-left replacement in one pass
- "John" never corrupts "Johnson"
- FAKER spans without a collision-free fake degrade to REDACT
- Vault stores real values Fernet-encrypted with HMAC-keyed reverse index

### ResidualScanner (`dlp_core/residual_scanner.py`)

Independent last gate — shares **no patterns** with Tier 1. Only checks entities with hard checksums:
- Luhn-valid credit cards (with issuer prefix check)
- mod-97 valid IBANs
- JWT structure (3 segments + `alg` field)
- API key prefixes (AKIA, sk-, ghp_, AIza, xox)
- PEM blocks (private keys)

Does NOT scan for emails/phones — Faker surrogates also match those. If any finding is returned, `safe_to_send = False` (fail-closed).

---

## File Masking

Files are processed per-segment (page, paragraph, cell) with offset-based edits — **no `str.replace` anywhere**.

| Format | Handler | How it masks | Fails closed on |
|--------|---------|-------------|-----------------|
| Text | `handlers/text.py` | Offset edits, preserves BOM + encoding | n/a |
| Word | `handlers/word.py` | Paragraph→run mapping (headers, tables with column-header context, text boxes, hyperlinks, alt text) | Tracked deletions, comments, embedded objects, charts, SmartArt, glossary documents, custom XML text |
| Excel | `handlers/excel.py` | String and numeric cells (with column-header context, e.g. an "SSN" column), formula literals, comments, hidden sheets | Sheet names with PII, charts, custom XML text |
| PDF | `handlers/pdf.py` | Character-level glyph redaction via PyMuPDF | Scans, image-only pages, encrypted files |

File type is decided by **content**, not the extension (a zip holding `word/document.xml` is Word; a renamed file is not trusted).

Word and Excel output is also **scrubbed of metadata**: thumbnails, reviewer lists, custom and application properties, and author names are removed or blanked. Images cannot be read while `DLP_OCR_ENABLED` is off, so `DLP_IMAGE_POLICY` decides what happens to them (blocked by default); F3's OCR path is behind the flag. Parts the scanner cannot read (charts, SmartArt) are blocked unless `DLP_OOXML_PARTS=warn`, and even then a raw scan of every package part still blocks card numbers, keys and similar hard evidence.

**Fail-closed rules:**
- Scanned/image-only PDFs and standalone images → rejected while `DLP_OCR_ENABLED` is off. Flag on: scanned PDF pages are OCR'd, redacted on the raster and replaced by an image-only page; a page that is unreadable (`ocr_low_confidence`, `ocr_no_text_found`), whose text OCR largely skipped (`ocr_low_text_coverage`), too large, one of too many, or not finished in time (`ocr_timeout`) is blocked. The output is OCR'd again and is released only if verification completed (no re-read blocker), every page was read or is blank, no text-like region went unread, and nothing is found under the same detector-coverage rules as masking ([ADR 0002](docs/adr/0002-ocr-engine-and-scanned-pdf-redaction.md))
- Failed critical detector → no output file
- Masked file re-read and residual-scanned
- `strict=True` blocks when coverage is incomplete; for files this is on by default (`DLP_FILE_STRICT`), so a file is never returned while Tier 2 was down

---

## API Endpoints

### Local backend

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/api/mask` | POST | Detect + mask PII. Returns `masked_text`, `entity_types`, `safe_to_send`, `degraded`, `coverage_complete`, `uncovered_labels`. |
| `/api/demask` | POST | Restore real values in a text using the vault (audited, rate-limited). |
| `/api/mapping` | POST | Versioned fake→real entries of one conversation, used by the extension to restore replies in the page (audited, rate-limited). |
| `/api/detect` | POST | Detect PII only (no masking). Returns spans with offsets. |
| `/api/process_file` | POST | Process a file upload (extract → mask → reconstruct → re-read and verify). 50 MB cap. Refusals are 4xx with the reason and blocker codes. |
| `/api/policies/active`, `/apply`, `/reset` | GET / POST | Inspect or change the live label → action table (critical secrets can never be set to `keep`). |
| `/health` | GET | Health check + tier status (`tier1`, `tier2`). No auth. |
| `/token` | GET | Get per-install token. Loopback only. |

### `/mask` response

```json
{
  "masked_text": "My name is [FAKE NAME], card [REDACTED:CREDIT_CARD]",
  "entities_found": 2,
  "entity_types": ["CREDIT_CARD", "PERSON"],
  "leaks": [],
  "safe_to_send": true,
  "degraded": false,
  "blocked": false,
  "coverage_complete": true,
  "uncovered_labels": [],
  "degraded_reasons": [],
  "strict": false
}
```

- `degraded: true` → Tier 2 failed/timed out; names not detected. Send with warning.
- `blocked: true` → Tier 1 (critical) failed. Do NOT send.

---

## Security Model

- Binds to `127.0.0.1`; the `Host` header must be a loopback name (blocks DNS rebinding).
- CORS and the Origin check allow only the Doppel extension's pinned ID (`efcejekkbkbbknfpjgbpkojgnoomggbi`, set by the `key` in `extension/manifest.json`); other extensions, web pages and dev servers are rejected. Extra IDs: `DLP_EXTENSION_IDS`.
- Every `/api/*` call, including `/api/policies/*` (which change what gets masked), needs `Authorization: Bearer <per-install token>`. The token lives in
  `~/.pii_gateway_token.json` (mode `0600`); an empty/missing token never authenticates.

---

## Cloud Backend

FastAPI service for Doppel. Distributes masking policies to local backends and
collects audit events from them. **Carries metadata only — never prompt content.**

This is the cloud component that each customer deploys on their own server. The
Doppel admin dashboard talks to this service. Local backends (running on each
employee's device) pull policy updates from here and push audit events to here.

### What this service does

Three responsibilities, nothing else:

1. **Policy distribution** — store per-org `entity_type → action` rules.
   Local backends pull these on startup and re-pull on policy updates.
2. **Audit collection** — receive metadata-only events from local backends
   (counts, types, timing). Never prompt content.
3. **Dashboard API** — serve aggregated stats and event lists to the admin
   console.

This service does **not**:
- See, store, or transmit prompt content (masked or unmasked)
- Run PII detection itself — that happens on the local backend
- Send anything to OpenAI, Google, or any other AI provider
- Need internet egress in production (it only listens on a port)

### Architecture

```
┌────────────────────────────────────────────────────────────────┐
│  Employee device                                                │
│                                                                 │
│  Browser  ──►  Chrome extension  ──►  Local backend             │
│                                          (port 8765)             │
│                                          - Detects PII           │
│                                          - Masks values          │
│                                          - Residual scan         │
│                                                  │               │
└──────────────────────────────────────────────────┼───────────────┘
                                                   │
                                       (metadata only:
                                        entity types,
                                        counts, timing)
                                                   │
                                                   ▼
┌────────────────────────────────────────────────────────────────┐
│  Customer's server (this repo)                                  │
│                                                                 │
│  ┌──────────────────────┐         ┌─────────────────────┐       │
│  │   Cloud backend       │ ◄────── │  Admin dashboard    │       │
│  │   (FastAPI, port 8000)│         │  (port 5173 dev /   │       │
│  │                       │ ──────► │   any static host   │       │
│  │   - SQLite DB         │         │   for prod)         │       │
│  │   - /api/policies     │         └─────────────────────┘       │
│  │   - /api/audit        │                                       │
│  │   - /health           │                                       │
│  └──────────────────────┘                                       │
│                                                                 │
└────────────────────────────────────────────────────────────────┘
```

The cloud backend runs entirely on the customer's infrastructure. Doppel
(the vendor) never sees any of it.

### API endpoints

All endpoints return JSON. Three credentials, each with the least power it needs; missing/invalid
ones get `401`:

| Credential | Header | Can do |
|---|---|---|
| Admin key | `X-API-Key` (or `Authorization: Bearer`) | everything: policies, audit read/delete, endpoint list/deactivate, admin log, rotate enrollment key |
| Enrollment key | `X-Enroll-Key` | `POST /api/endpoints/enroll` only (registers a device, returns its token) |
| Device token | `X-Endpoint-Token` | heartbeat, write audit events *as itself*, read `/api/policies/export` |

Audit deletions and every admin write (`policy.*`, `audit.delete`, endpoint deactivation, key rotation)
are recorded in the admin log (`GET /api/admin/log`).
The organization is derived from the key, so one org can never see or change another's
data. Only a SHA-256 digest of each key is stored. Only `/health` and `/` are public.

#### Health

| Method | Path | Description |
|--------|------|-------------|
| `GET` | `/health` | Liveness check — `{"status":"ok","service":"cloud-control-plane","version":"1.0.0"}` |
| `GET` | `/` | Redirects to `/health` for convenience |

#### Policies — `app/api/policy.py`

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `GET` | `/api/policies?org_id=1` | — | List all policies for an org |
| `GET` | `/api/policies/{entity_type}?org_id=1` | — | Get the policy for a specific entity type |
| `POST` | `/api/policies` | `{org_id?, entity_type, action}` | Create a new policy (409 if exists) |
| `PUT` | `/api/policies/{id}` | `{action?, entity_type?}` | Update a policy (bumps `version`) |
| `DELETE` | `/api/policies/{id}` | — | Delete a non-default policy |
| `GET` | `/api/policies/export?org_id=1` | — | All policies as `{entity_type: action}` JSON (for local backend pull) |

`action` is one of: `"faker"` (replace with realistic stand-in), `"redact"`
(replace with `[[REDACTED]]`), `"keep"` (leave untouched).

#### Audit — `app/api/audit.py`

| Method | Path | Body | Description |
|--------|------|------|-------------|
| `GET` | `/api/audit?org_id=1&event_type=&limit=` | — | List events, optionally filtered by type |
| `GET` | `/api/audit/stats?hours=24&org_id=1` | — | Aggregated stats for the dashboard |
| `POST` | `/api/audit` | `{org_id, event_type, entity_types, entity_count, latency_ms, conversation_id}` | Submit a metadata-only event |
| `DELETE` | `/api/audit/{id}` | — | Delete an event (GDPR right to erasure) |

`event_type` is one of: `"mask"`, `"detect"`, `"file"`, `"fail_closed"`.

`entity_types` is a JSON object like `{"PERSON": 3, "EMAIL": 2}` — counts only,
**never** the actual values.

Newer endpoints: `GET /api/audit/timeseries?hours=24&bucket=hour|day` (activity chart, gaps filled with zeros) and
`GET /api/policies/history` (who changed which policy from what to what).

#### Tenant config

`GET /api/tenant-config` (admin key or device token) and `PUT /api/tenant-config` (admin key only) hold the
org's `deny_terms` (2-100 chars each, max 500) and `tenant_domains` (hostnames, max 200). Local backends pull
them with the policies. Deny terms are never written to the admin log; it records only the counts.

### Database schema

SQLite by default (file: `cloud_backend.db`, created on first boot). Four
tables, all owned by this service:

#### `organizations`

| Column | Type | Notes |
|--------|------|-------|
| `id` | int PK | Auto-increment |
| `name` | string(255) | Unique |
| `api_key` | string(64) | Unique, indexed — authenticates local backends |
| `is_active` | bool | Default `true` |
| `created_at` | datetime | Auto |

#### `policies`

| Column | Type | Notes |
|--------|------|-------|
| `id` | int PK | Auto-increment |
| `org_id` | int FK | → `organizations.id` |
| `entity_type` | string(64) | e.g. `"PERSON"`, `"CREDIT_CARD"`, `"JWT"` |
| `action` | string(32) | `"faker"`, `"redact"`, or `"keep"` |
| `is_default` | bool | Seeded by `seed_defaults()` — locked from delete |
| `version` | int | Bumped on each `PUT` |
| `created_at` / `updated_at` | datetime | Auto |

#### `endpoints`

| Column | Type | Notes |
|--------|------|-------|
| `id` | int PK | Auto-increment |
| `org_id` | int FK | → `organizations.id` |
| `hostname` | string(255) | Machine hostname of the local backend |
| `token_hash` | string(64) | SHA-256 of the device token (the token itself is shown once, at enrollment) |
| `last_seen` | datetime | Heartbeat timestamp |
| `version` | string(32) | Local backend version |
| `is_active` | bool | Default `true` |
| `created_at` | datetime | Auto |

#### `audit_events`

| Column | Type | Notes |
|--------|------|-------|
| `id` | int PK | Auto-increment |
| `org_id` | int FK | → `organizations.id` |
| `endpoint_id` | int FK | → `endpoints.id` (nullable) |
| `event_type` | string(64) | `"mask"`, `"detect"`, `"file"`, `"fail_closed"` |
| `entity_types` | JSON | `{"PERSON": 3, "EMAIL": 2}` — counts only |
| `entity_count` | int | Total entities touched |
| `latency_ms` | int | P95 latency for the operation |
| `conversation_id` | string(64) | For grouping related events |
| `timestamp` | datetime | Indexed — when the event was received |

**No prompt content is ever stored.** No `text`, no `prompt`, no `response`,
no `value` columns anywhere. The schema is auditable by anyone — the
guarantee is structural.

Constraints and indexes: one policy per `(org_id, entity_type)`, and an `(org_id, timestamp)` index on audit events.
Statistics are computed in SQL.

### Local development

**Requirements:** Python 3.12+, [uv](https://docs.astral.sh/uv/)

```powershell
# From the cloud-backend/ folder
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt

# Run the server
.venv/bin/uvicorn app.main:app --port 8000 --reload
```

Open `http://localhost:8000/health` to verify.

The SQLite DB file (`cloud_backend.db`) is auto-created on first boot, the
default organization (`Acme`, `org_id=1`) is seeded, and 15 default policies
are inserted:

| Entity types | Default action |
|---|---|
| `PERSON`, `EMAIL`, `PHONE_NUMBER`, `ORGANIZATION`, `ADDRESS`, `USERNAME` | `faker` |
| `CREDIT_CARD`, `API_KEY`, `JWT`, `PEM_BLOCK`, `IBAN`, `SSN` | `redact` |
| `URL`, `IPV4`, `IPV6` | `keep` |

### Deploy on a customer's server

This is the deployment recipe for any company that wants to run Doppel on
their own infrastructure. The cloud backend is intentionally self-contained:
no external services, no SaaS dependencies, no telemetry back to the vendor.

#### Step 1 — Provision a server

Minimum: any Linux VM with 1 vCPU + 1 GB RAM + 10 GB disk. Tested on
Ubuntu 22.04 / Debian 12 / Amazon Linux 2023.

For high-volume deployments (10k+ audit events per minute), upgrade to 2 vCPU
+ 4 GB RAM and switch from SQLite to Postgres (see
[Configuration](#configuration)).

#### Step 2 — Install dependencies on the server

```bash
# Install uv (one-line installer)
curl -LsSf https://astral.sh/uv/install.sh | sh

# Clone the repo
git clone https://github.com/FarahElshenawi/AI_Privacy_Gateway.git
cd AI_Privacy_Gateway/cloud-backend
```

#### Step 3 — Set up the Python environment

```bash
# Create a virtualenv and install deps (there is no pyproject.toml/lockfile here)
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

#### Step 4 — Configure for production

Create a `.env` file at `cloud-backend/.env`:

```bash
# Use Postgres in production (SQLite is fine for small deployments)
DATABASE_URL=postgresql+psycopg://doppel:doppel@localhost:5432/doppel   # then: alembic upgrade head

# Restrict CORS to the dashboard's domain only
CORS_ORIGINS=https://doppel-dashboard.acme.io,https://doppel-cloud.internal.acme.io

# Optional: bind to a specific interface (default 0.0.0.0 = all)
HOST=0.0.0.0
PORT=8000
```

#### Step 5 — Run it behind a reverse proxy (recommended)

Use nginx or Caddy as a TLS-terminating reverse proxy in front of uvicorn:

**nginx example:**

```nginx
server {
  listen 443 ssl http2;
  server_name doppel-cloud.acme.io;

  ssl_certificate /etc/letsencrypt/live/doppel-cloud.acme.io/fullchain.pem;
  ssl_certificate_key /etc/letsencrypt/live/doppel-cloud.acme.io/privkey.pem;

  location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
  }
}
```

**Run uvicorn on localhost only (behind the proxy):**

```bash
.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4
```

Use `--workers 4` (or `--workers $(nproc)`) for production. The default SQLite
DB supports concurrent reads; for high-volume writes, switch to Postgres.

#### Step 6 — Run as a systemd service

Create `/etc/systemd/system/doppel-cloud.service`:

```ini
[Unit]
Description=Doppel Cloud Control Plane
After=network.target postgresql.service

[Service]
Type=simple
User=doppel
WorkingDirectory=/opt/doppel/cloud-backend
EnvironmentFile=/opt/doppel/cloud-backend/.env
ExecStart=/opt/doppel/cloud-backend/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 4
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
```

Enable + start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now doppel-cloud
sudo systemctl status doppel-cloud
```

#### Step 7 — Verify

```bash
curl https://doppel-cloud.acme.io/health
# → {"status":"ok","service":"cloud-control-plane","version":"1.0.0"}

curl https://doppel-cloud.acme.io/api/policies
# → 15 default policies
```

### Production database (PostgreSQL) and migrations

SQLite is created and upgraded automatically (fine for a pilot on one box). For production use PostgreSQL:

```bash
export DATABASE_URL=postgresql+psycopg://user:pass@host/doppel
alembic upgrade head          # once per release, before starting the app
uvicorn app.main:app --host 0.0.0.0 --port 8000
```

On any non-SQLite database the app refuses to start unless the schema is at the latest Alembic revision.
Add a schema change with `alembic revision -m "..."`; a test fails if the migrations and the models drift apart.

### Integrating with a new company

When a new customer wants to deploy Doppel, here's the integration playbook.
The whole thing takes 30-60 minutes.

#### 1. Provision their org record

Once the cloud backend is running on their server, create their organization:

```bash
python -m app.cli create-org "NewCompany Inc."
# organization id=2 name='NewCompany Inc.'
# API key (shown once): <key>
```

The key is shown once; only its hash is stored. For a single-org deployment, set
`CLOUD_ADMIN_API_KEY` (>= 24 chars) before first boot — or leave it unset and a key is
generated and printed once in the server log. Setting it later rotates the default org's key.

#### 2. Distribute their enrollment key

Local backends get the **enrollment key**, never the admin key. It can only register a device;
each device then receives its own token, which is revocable (deactivate it in the dashboard).
Set `CLOUD_ENROLL_KEY` (>= 24 chars, different from the admin key) before first boot, or let it be
generated and printed once; rotate with `POST /api/admin/rotate-enroll-key`.
Hand it over via a secure channel — never commit it, never email it.

The customer adds it to each employee's local backend `.env`:

```
CLOUD_ENROLL_KEY=<enrollment key>
CLOUD_URL=https://doppel-cloud.NEWCOMPANY.com
```

Their local backends will use it to authenticate when pulling policies and
pushing audit events. The cloud backend enforces this key on every API call.

#### 3. Configure their policies

By default, the 15 seeded policies (PERSON→faker, CREDIT_CARD→redact, etc.)
are inherited. If the customer wants different rules:

- **Easy way:** Use the dashboard at `https://doppel-dashboard.NEWCOMPANY.com/policies`
  and toggle the chips inline.
- **Reproducible way:** Use the API directly:

```bash
# Override PERSON → redact (instead of faker) for NewCompany
curl -X PUT https://doppel-cloud.NEWCOMPANY.com/api/policies/1 \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <your key>" \
  -d '{"action": "redact"}'

# Add a custom policy for a customer-specific entity type
curl -X POST https://doppel-cloud.NEWCOMPANY.com/api/policies \
  -H "Content-Type: application/json" \
  -H "X-API-Key: <your key>" \
  -d '{"entity_type": "INTERNAL_EMPLOYEE_ID", "action": "redact"}'
```

#### 4. Point their local backends at this cloud

Each employee's `local-backend/.env` should point at the customer's cloud
backend URL (not Doppel's, not localhost):

```
CLOUD_URL=https://doppel-cloud.NEWCOMPANY.com
CLOUD_ENROLL_KEY=<enrollment key>
PULL_POLICY_INTERVAL=300    # seconds between policy pulls
PUSH_AUDIT_INTERVAL=10      # seconds between audit pushes
```

On startup, the local backend pulls the policy set and begins pushing audit
events as the user sends prompts to AI tools.

#### 5. Point their dashboard at this cloud

The dashboard runs as a separate static site (build with `npm run build`,
serve `dist/` from any static host). It reads `VITE_CLOUD_BACKEND_URL` at
build time. For each customer:

```bash
# In their dashboard/ folder
echo "VITE_CLOUD_BACKEND_URL=https://doppel-cloud.NEWCOMPANY.com" > .env
npm run build
# Deploy dist/ to https://doppel-dashboard.NEWCOMPANY.com
```

#### 6. Verify end-to-end

Once a few employees are running the local backend + extension, the dashboard
at `https://doppel-dashboard.NEWCOMPANY.com` should start showing:

- **Overview**: KPI cards incrementing, masked-vs-held donut filling in,
  entity-type bar chart populated
- **Audit log**: streaming rows appearing every few seconds
- **Policies**: their custom rules (if any) appear alongside the defaults

If the dashboard shows "Cloud backend offline" or zero events after 10
minutes, check the [Troubleshooting](#troubleshooting) section below.

#### Integration checklist (for each new customer)

- [ ] Cloud backend deployed on their server (systemd + nginx + TLS)
- [ ] `organizations` row created with their name + generated `api_key`
- [ ] `api_key` delivered to their IT/security team via secure channel
- [ ] Their policies reviewed (defaults OK? any overrides needed?)
- [ ] Dashboard built with `VITE_CLOUD_BACKEND_URL` pointed at their cloud
- [ ] Dashboard deployed to their internal domain
- [ ] Local backends installed on employee devices with the correct `CLOUD_URL`
- [ ] Chrome extension loaded on employee browsers
- [ ] Smoke test: a test prompt with PII shows up in the audit log within 60s

### Cloud security model

#### What this service stores

- Org names, API keys, endpoint enrollment tokens
- Per-org policy rules (entity_type → action)
- Audit event metadata: types, counts, latency, timestamps, conversation IDs

#### What this service does NOT store

- Prompt content (the actual text the user typed)
- Response content (the AI's reply)
- Real PII values (names, emails, cards, etc.)
- Masked values
- The (real → fake) mapping vault
- Anything from the user's file uploads (PDFs, Word, Excel)

The mapping vault lives on the employee's device in the local backend — it
never leaves that machine. The cloud backend sees only the metadata envelope
("we masked 2 PERSONs, 1 EMAIL, 1 CREDIT_CARD in conversation abc123, took
23ms").

#### Network exposure

In production, only the dashboard and the local backends should be able to
reach this service. Restrict via:

1. **CORS** — `CORS_ORIGINS=https://doppel-dashboard.acme.io` (whitelist the
   dashboard's domain)
2. **Firewall** — only allow traffic from the dashboard's IP and the VPN
   range used by employee devices
3. **API key auth** — three separate credentials with least privilege (see
   [API endpoints](#api-endpoints))

#### TLS

Always terminate TLS at the reverse proxy (nginx, Caddy, AWS ALB). The cloud
backend itself speaks HTTP — it should never be exposed directly to the
internet without TLS.

### Data retention

Audit events accumulate forever unless explicitly deleted. The dashboard
exposes a per-event delete button that calls `DELETE /api/audit/{id}` — useful
for GDPR right-to-erasure requests.

For automatic retention, add a daily cron job:

```bash
# Delete audit events older than 90 days
0 3 * * * sqlite3 /opt/doppel/cloud-backend/cloud_backend.db \
  "DELETE FROM audit_events WHERE timestamp < datetime('now', '-90 days')"
```

For Postgres:

```sql
DELETE FROM audit_events WHERE timestamp < NOW() - INTERVAL '90 days';
```

For high-volume deployments, partition the `audit_events` table by timestamp
and drop old partitions.

### Troubleshooting

#### `ModuleNotFoundError: No module named 'app.db'`

The `app/` folder isn't a proper Python package. Add empty `__init__.py`
files:

```powershell
New-Item app\__init__.py -ItemType File -Force
New-Item app\api\__init__.py -ItemType File -Force
```

#### `ERR_ADDRESS_INVALID` when visiting `http://0.0.0.0:8000/` in a browser

Windows doesn't allow connecting to `0.0.0.0`. Use `http://localhost:8000/`
or `http://127.0.0.1:8000/` instead. The `--host 0.0.0.0` flag is for the bind
address (which interfaces to listen on), not the URL to visit.

#### `{"detail":"Not Found"}` at the root URL

Visit `/health` directly. The root path redirects to `/health` — if your
client doesn't follow redirects (like `curl` without `-L`), you'll see the
404 from the redirect response.

#### Dashboard shows "Cloud backend offline" but `/health` works

Check `CORS_ORIGINS` — the dashboard's URL must be in the allowed list. For
local dev, leave it as `*`. For production, list the dashboard's domain
explicitly.

#### Policies list is empty

The seed defaults didn't run. Restart the server — `seed_defaults()` runs
on the `startup` event. If you're using a fresh DB file, it should populate
15 rows automatically.

---

## Admin Dashboard

The customer-facing admin console for Doppel. A Vite + React + TypeScript
SPA that talks to the Doppel cloud backend over a small, typed API.

This section is the **specification** of what the dashboard tracks and logs —
the data contract between the dashboard, the cloud backend, and the local
backends. Read it before deploying in any environment where compliance
matters.

### What this dashboard is

A read-and-control surface for one Doppel organization. It shows what the
local backends in your org have been doing (audit view) and lets you
configure the rules they follow (policy view).

The dashboard itself **stores nothing**. It's a thin client over the cloud
backend. Every byte of data shown comes from a `GET` to the cloud backend,
every change you make is a `PUT`/`POST`/`DELETE` to it. There's no local
storage, no IndexedDB, no offline cache.

### What we track

The dashboard displays these metrics, all derived from audit events in the
cloud backend. **None of them contain prompt content or PII values.**

#### KPI cards (Overview page)

| Metric | Source endpoint | Field | What it means |
|--------|----------------|-------|---------------|
| Total events | `GET /api/audit/stats?hours=24` | `total_events` | Count of audit events in the last 24h, across all local backends |
| Entities masked | same | `total_entities_masked` | Sum of `entity_count` across all `mask` events in the window |
| Fail-closed events | same | `fail_closed_events` | Count of events where the local backend blocked the request (residual leak, backend down, exception) |
| Avg latency | same | `avg_latency_ms` | Mean `latency_ms` across `mask` events in the window — proxy for end-to-end overhead added by the gateway |

#### Charts (Overview page)

| Chart | Source | What it shows |
|-------|--------|---------------|
| Activity line chart | `GET /api/audit?limit=50` (bucketed by hour client-side) | Number of `mask` events per hour, last 12 hours |
| Outcome split donut | `GET /api/audit/stats` → `by_event_type` + `fail_closed_events` | Masked vs fail-closed vs other, by count |
| Entity types bar chart | `GET /api/audit/stats` → `entity_type_breakdown` | Top 8 entity types (PERSON, EMAIL, etc.) by total masked count |

#### Live indicators

| Indicator | Source | Refresh | What it shows |
|-----------|--------|---------|---------------|
| Top bar status | `GET /health` | every 10s | Green dot if cloud backend responds 200, muted dot otherwise |
| Audit log stream | `GET /api/audit` | every 2s when "Live" toggle is on | Newest 50 events, sortable/filterable |
| Overview KPIs + charts | `GET /api/audit/stats` + `GET /api/audit?limit=50` | every 5s | Live updates as new events arrive |

### What we log

This is the complete set of fields the dashboard renders. Every field
comes from the cloud backend's `audit_events` table — the dashboard adds
nothing, computes a few derived things (relative time, hour buckets,
totals).

#### Audit event fields (per row)

| Field | Type | Source | Example | What it means |
|-------|------|--------|---------|---------------|
| `id` | int | cloud backend auto-generated | `42` | Stable event ID |
| `event_type` | string | local backend reports | `"mask"` | What happened: `mask`, `detect`, `file`, `fail_closed` |
| `entity_types` | JSON object | local backend reports | `{"PERSON": 3, "EMAIL": 2}` | Per-type count of entities touched. Counts only — never values. |
| `entity_count` | int | local backend reports | `5` | Sum of all values in `entity_types` |
| `latency_ms` | int or null | local backend reports | `23` | P95 latency for the operation in milliseconds. `null` for `fail_closed` events. |
| `timestamp` | ISO 8601 | cloud backend on receipt | `"2026-10-05T09:53:50.086348"` | When the cloud backend received the event (UTC) |

#### Event types — full semantics

| `event_type` | Triggered when | `entity_types` populated? | `latency_ms` populated? |
|---|---|---|---|
| `"mask"` | The local backend successfully masked a prompt or file | Yes — counts of each entity type found | Yes — end-to-end mask latency |
| `"detect"` | The local backend ran a detect-only operation (no masking) | Yes | Yes |
| `"file"` | A file upload was processed (PDF / Word / Excel / text) | Yes — entity types found in the file's text layer | Yes — includes parse + mask + reconstruct time |
| `"fail_closed"` | The request was held (residual leak, backend down, exception) | Usually empty `{}` | Usually `null` |

#### Derived display values (computed client-side, not stored)

| Display | Derived from | Computation |
|---------|--------------|------------|
| `formatTime(timestamp)` | `timestamp` | `HH:MM:SS` local time, computed via `Date.toLocaleTimeString` |
| `formatRelative(timestamp)` | `timestamp` | "just now" / "5m ago" / "2h ago" / "3d ago" |
| Hour bucket for line chart | `timestamp` | `new Date(timestamp).getHours()` |
| Donut percentages | `total_events`, `by_event_type`, `fail_closed_events` | Client-side division |
| Bar chart widths | `entity_type_breakdown` | Per-row `(count / max) * 100` |
| KPI numbers | `total_events`, `total_entities_masked`, `fail_closed_events`, `avg_latency_ms` | Direct display, formatted with thousands separators |

#### Policy fields (per row, on the Policies page)

| Field | Type | Source | Example | What it means |
|-------|------|--------|---------|---------------|
| `id` | int | cloud backend | `1` | Stable policy ID |
| `org_id` | int | cloud backend | from the API key | Which org owns this policy (set by the server, never by the client) |
| `entity_type` | string | admin-set | `"PERSON"` | The type of entity this policy applies to |
| `action` | string | admin-set (toggle) | `"faker"` | What to do: `faker` (replace with stand-in), `redact` (replace with `[[REDACTED]]`), `keep` (leave alone) |
| `is_default` | bool | cloud backend | `true` | True if seeded on first boot — locked from delete |
| `version` | int | cloud backend | `2` | Bumped on each `PUT` — for audit trail |

### What we do NOT track or log

This is the explicit list. None of these ever appear in the dashboard, the
cloud backend's database, or any network request the dashboard makes.

| Field | Why not |
|-------|---------|
| Prompt text (the user's typed input) | Never leaves the local backend's memory |
| AI response text | Never sent to the cloud |
| Real PII values (names, emails, cards, addresses, etc.) | Stay on the user's device, in the local backend's vault |
| Masked surrogate values | Stay on the user's device |
| The (real → fake) mapping vault | On-device only, per conversation. Persisted by default in an encrypted SQLite file (24 h TTL, owner-only file permissions); set `DLP_VAULT_PERSIST=false` for memory-only. Never sent to the cloud. |
| File contents (PDF text, Word paragraphs, Excel cells) | Processed locally, only the metadata envelope is sent |
| User identity (which employee) | The dashboard doesn't show employee names — only `event_type`, `entity_types`, `latency_ms` |
| Browser history / URLs visited | The dashboard has no awareness of which AI tool was used |
| IP addresses of users | Not collected |
| Geolocation | Not collected |

The dashboard renders entity **types** (PERSON, EMAIL, CREDIT_CARD, etc.) and
**counts** (×3, ×1, ×2). It cannot tell you *which* names were sent, *which*
card numbers were masked, or *who* sent them. This is by design.

### Per-screen breakdown

For each of the four screens, here's exactly what's displayed and where it
comes from:

#### Overview (`/`)

```
URL: http://localhost:5173/

Polls every 5 seconds:
  - GET /api/audit/stats?hours=24&org_id=1
  - GET /api/audit?limit=8

Displays:
  1. Page header (eyebrow + "Last 24 hours" + subline)
  2. 4 KPI cards (total events, entities masked, fail-closed, avg latency)
  3. Activity line chart — mask events per hour, last 12 hours
  4. Outcome split donut — masked / fail-closed / other
  5. Top entity types bar chart — top 8 types by masked count
  6. Recent events feed — 6 most recent events with timestamp, type, entity chips, latency
  7. "View all →" link to the Audit page
```

#### Policies (`/policies`)

```
URL: http://localhost:5173/policies

Loads on mount (no polling):
  - GET /api/policies

Actions:
  - Click faker / redact / keep chip → PUT /api/policies/{id} with {action: "..."}
  - Click "New policy" → form with entity_type input + action dropdown
    - Save → POST /api/policies with {entity_type, action}
  - Click × on a non-default policy → DELETE /api/policies/{id}
  - Default policies show a lock icon and have disabled chips

Displays:
  1. Page header (eyebrow + "Entity-type rules" + subline)
  2. New policy button (emerald)
  3. Inline add form (when expanded)
  4. Sortable table: entity_type | action chips (faker/redact/keep) | version + delete
  5. Help text below explaining defaults are locked
```

#### Audit log (`/audit`)

```
URL: http://localhost:5173/audit

Polls every 2 seconds (when "Live" toggle is on):
  - GET /api/audit?limit=50&event_type={filter}

Filter chips:
  - All → no event_type param
  - Masked → event_type=mask
  - Detected → event_type=detect
  - File upload → event_type=file
  - Fail-closed → event_type=fail_closed

Actions:
  - Click × on a row → DELETE /api/audit/{id} (GDPR erasure)

Displays:
  1. Page header (eyebrow + "Intercepted events" + subline)
  2. Live/Paused toggle (top right)
  3. Filter chip row
  4. Event table: time | type | entity chips + relative time | latency | delete button
  5. Footer count (X of last 50 events shown)
```

#### Settings (`/settings`)

```
URL: http://localhost:5173/settings

Loads on mount:
  - GET /health (then every 10s)
  - GET /api/policies/export

Displays (read-only):
  1. Page header (eyebrow + "Organization" + subline)
  2. Org card — name (Acme Inc.), org ID (1), endpoints enrolled (1)
  3. Cloud backend connection — URL, health status, how to change URL
  4. Per-org API key — password input, stored for the tab session only
  5. Exported policy snapshot — the live JSON the cloud backend would serve
     to a local backend pulling from /api/policies/export
```

### Tech stack

- **Framework:** Vite 5 + React 18
- **Language:** TypeScript 5
- **Routing:** React Router 6 (4 routes)
- **Styling:** Tailwind CSS 4 (CSS-based config via `@theme inline`)
- **Charts:** Recharts 2 (line, donut, bar)
- **Icons:** Lucide React
- **Animations:** Framer Motion (subtle scroll-reveal + chip transitions only)
- **Fonts:** Fraunces (serif headlines) + Inter (body) + JetBrains Mono (code)
  — loaded from Google Fonts via `index.html`

### Setup

#### Prerequisites

- Node.js 18+ (or Bun 1.0+)
- The cloud backend running on `http://localhost:8000` (or your customer's
  server URL — see below)

#### Install

```bash
cd dashboard
npm install   # or: bun install
cp .env.example .env
```

#### Configure the backend URL

Edit `.env`:

```
# For local dev (cloud backend running on your machine)
VITE_CLOUD_BACKEND_URL=http://localhost:8000

# For customer deployment (their cloud backend URL)
VITE_CLOUD_BACKEND_URL=https://doppel-cloud.acme.io
```

The dashboard makes all requests with CORS, so the cloud backend must list
your dashboard's origin in its `CORS_ORIGINS` env var. For local dev, leave
the cloud backend's `CORS_ORIGINS=*` (the default).

#### Run

```bash
npm run dev
# → http://localhost:5173
```

#### Build for production

```bash
npm run build
# Output: dist/ (static files — deploy anywhere)
```

Deploy `dist/` to any static host (nginx, S3 + CloudFront, Vercel, Netlify).
No server-side runtime needed — it's just HTML + JS + CSS.

### Dashboard configuration

| Env var | Default | Required | Notes |
|---------|---------|----------|-------|
| `VITE_CLOUD_BACKEND_URL` | `http://localhost:8000` | Yes | The cloud backend's URL. The dashboard makes all API calls relative to this. |

To change env vars after building, rebuild — Vite inlines them at build time.

### Data sources

The dashboard's data layer is `src/api/client.ts` — a single file with one
typed function per cloud backend endpoint. Read it to see exactly what's
called, what's sent, and what's returned.

```
src/api/client.ts → fetch(`VITE_CLOUD_BACKEND_URL${path}`)
  ├── health()
  ├── listPolicies(orgId)
  ├── getPolicy(entityType, orgId)
  ├── createPolicy(body)
  ├── updatePolicy(id, body)
  ├── deletePolicy(id)
  ├── exportPolicies(orgId)
  ├── listAudit(params)
  ├── auditStats(hours, orgId)
  ├── submitAudit(body)   # not used by the dashboard — for completeness
  └── deleteAudit(id)
```

Every function makes exactly one HTTP request. No batching, no caching, no
background sync beyond the polling intervals listed in [What we track](#what-we-track).

### Compliance notes

#### GDPR

- **Right to access:** an admin can export the full audit log via
  `GET /api/audit?limit=...` and the policy set via
  `GET /api/policies/export`. Both are JSON.
- **Right to erasure:** the Audit page exposes a per-event delete button that
  calls `DELETE /api/audit/{id}`. Bulk delete via the API directly.
- **Data minimization:** the dashboard only collects what it needs for
  operational metrics — entity types + counts + timing. No user identity.

#### EU AI Act

The dashboard surfaces audit metadata suitable for the transparency and
logging requirements of high-risk AI systems. The per-event entity-type
breakdown supports the "adequate logging" requirement.

#### HIPAA

The dashboard does not store Protected Health Information (PHI). If a local
backend detects PHI (e.g., medical record numbers — add a `MEDICAL_RECORD`
entity type to the policies), the audit event will record only the count
("1 MEDICAL_RECORD entity masked") — never the value.

#### SOC 2

The audit log provides the immutable record of security-relevant events
required for SOC 2 Type II. Pair with the cloud backend's TLS termination.
Admin key auth is implemented: every request carries `X-API-Key`. Local gateways use separate enrollment/device credentials (see the cloud backend section).

### What's NOT in the dashboard (intentionally)

- **Auth:** The dashboard sends the organization's API key (`X-API-Key`) on every request.
  Enter it in **Settings**; it's kept in `sessionStorage` (cleared when the tab closes). The
  organization is derived from the key server-side. There is no per-user login yet — anyone
  with the key has admin access to that org. Create keys with
  `python -m app.cli create-org "<name>"` on the cloud backend.
- **Multi-org switcher:** Not needed — the key selects the org. Add a dropdown when you
  have multiple orgs.
- **WebSocket:** Audit log polls every 2s. Switch to WS when you need
  real-time push (the cloud backend doesn't expose WS yet).
- **Mobile-specific tuning:** Desktop-first. The sidebar hides below `lg`
  but the main content stays usable.

### Dashboard troubleshooting

#### "Can't reach the cloud backend"

The cloud backend is offline or unreachable. Check:
1. The cloud backend is running — `curl $VITE_CLOUD_BACKEND_URL/health`
2. The URL in `.env` is correct — `cat .env`
3. CORS is configured — the cloud backend's `CORS_ORIGINS` env var includes
   your dashboard's origin

#### KPIs show 0 but audit log has events

The stats endpoint uses `?hours=24` by default. If your events are older
than 24 hours, they won't show in the KPIs but will still appear in the audit
log (which lists everything, no time filter).

#### Policies chips are disabled / locked

Default policies (seeded on first boot of the cloud backend) cannot be
deleted — they show a lock icon. You can still toggle their action
(faker/redact/keep) — the version bumps on each save.

#### Audit log shows no new events

The dashboard polls every 2s when "Live" is on. If events aren't appearing:
1. Local backends aren't running on any employee device
2. Local backends are running but pointing at a different cloud backend URL
3. Cloud backend's audit endpoint isn't accepting POSTs — check the cloud
   backend logs for errors

To generate test events for the demo, POST to the cloud backend directly:

```bash
curl -X POST http://localhost:8000/api/audit \
  -H "Content-Type: application/json" \
  -d '{"event_type":"mask","entity_types":{"PERSON":2},"entity_count":2,"latency_ms":23}'
```

The event will appear in the dashboard within 2 seconds.

---

## Configuration

All configuration is via environment variables.

### Feature flags (all default off)

Every new capability is registered in `packages/dlp_core/features.py` and ships disabled. Set a
flag to `1`/`true`/`yes`/`on` to enable it; an unrecognised value stays off. The flag is read at
process start (or in `create_app()` for the cloud), so it cannot change mid-request.

| Flag | Feature | Owner |
|---|---|---|
| `DLP_TIER3_ENABLED` | F1: local contextual judge (post-merge refiner) | Engineer A |
| `DLP_REWRITE_ENABLED` | F2: safe-rewrite suggestions in `/api/mask` | Engineer A |
| `DLP_OCR_ENABLED` | F3: OCR and visual PII | Engineer B |
| `DLP_GATEWAY_ENABLED` | F6: OpenAI-compatible / MCP gateway | Engineer D |
| `DLP_OTEL_ENABLED` | F8: OpenTelemetry tracing and `/metrics` | Engineer D |
| `CLOUD_COPILOT_ENABLED` | F4: policy copilot | Engineer C |
| `CLOUD_INSIGHTS_ENABLED` | F5: audit insights | Engineer C |

### Local backend

| Variable | Default | Description |
|----------|---------|-------------|
| `DLP_TIER1_TIMEOUT_S` / `DLP_TIER2_TIMEOUT_S` | 2.0 / 3.0 | Base time budget per tier. Tier 1 is critical (exceeding blocks); Tier 2 degrades. Big inputs get more time per 1000 characters (`DLP_TIERn_PER_KCHAR_S`), up to `DLP_TIERn_MAX_S` for prompts and `DLP_TIERn_FILE_MAX_S` for files. |
| `DLP_TIER2_ENABLED` | true | Enable/disable GLiNER2 |
| `DLP_TIER2_MODEL` | `Hager290/gliner2_FT` | Model id or a local directory. Unset = the fine-tune, fetched from the Hub on first run; production should use the pinned snapshot from `python scripts/fetch_model.py --name tier2` and point this at `local-backend/models/gliner2-pii`. |
| `DLP_WARM_TIER2` | true | Pre-load model at startup in background thread |
| `DLP_TIER3_ENABLED` | false | F1: enable the post-merge Tier 3 contextual judge. The scaffold judge reports `unavailable` and removes nothing until the model lands. |
| `DLP_TIER3_MODEL` | unset | Tier 3 model directory. Required for a real judge; missing means the refiner is unavailable (never blocks). |
| `DLP_TIER3_TIMEOUT_S` / `DLP_TIER3_PER_KCHAR_S` | `1.0` / `0.2` | Tier 3 base budget and per-1000-character budget. Caps: `DLP_TIER3_MAX_S` (prompts, 5) and `DLP_TIER3_FILE_MAX_S` (files, 30). |
| `DLP_TIER3_MIN_SCORE` / `DLP_TIER3_MAX_SCORE` | `0.3` / `0.75` | Only Tier 2 spans in this score band are reviewed. |
| `DLP_TIER3_CUES` | `confidential,internal only,do not share,unreleased,under nda,secret` | Comma-separated case-insensitive phrases that mark a sentence worth reviewing. |
| `DLP_REWRITE_ENABLED` | false | F2: populate `suggested_rewrite` in `/api/mask`. The scaffold returns no suggestion; a real suggestion is re-masked before it is returned. |
| `DLP_STRICT` | false | Block prompts when coverage is incomplete (production: set true) |
| `DLP_FILE_STRICT` | `true` | `/process_file` returns 422 instead of a file when any detector tier was degraded (e.g. Tier 2 down: names would go out unmasked). Set `false` to allow degraded files with the `X-DLP-Degraded` header. |
| `DLP_MAX_TEXT_CHARS` | 200000 | Max text length for `/mask` and `/detect` |
| `DLP_IMAGE_POLICY` | `default` | Standalone images and images embedded in Word/Excel cannot be read while OCR is off, so they are blocked by default. `warn` lets them through with the `image_not_inspected` warning; `block` also refuses documents that contain images. A cloud tenant setting can override it. |
| `DLP_OCR_ENABLED` | false | F3: enable OCR and visual PII. With the flag off, images and scanned pages keep their existing fail-closed rejections. The OCR engine is an optional extra (`local-backend/requirements-ocr.txt` + the `tesseract` binary with `eng`/`ara`) and is imported lazily. |
| `DLP_OCR_ENGINE` / `DLP_OCR_LANGS` | `tesseract` / `eng+ara` | OCR engine and Tesseract languages. `tesseract` is the only production engine; `rapidocr`, `paddleocr` and `doctr` are benchmark-only (they fail the Arabic requirement) and are refused (`ocr_engine_not_validated`) unless `DLP_OCR_ALLOW_EXPERIMENTAL` is on. Choice and evidence: ADR 0002, `local-backend/ocr_bench/`. |
| `DLP_OCR_ALLOW_EXPERIMENTAL` | false | Allow an experimental OCR engine. Results carry `ocr_engine_experimental`, and strict mode (`DLP_FILE_STRICT`) still refuses them. For evaluation only. |
| `DLP_OCR_TESSERACT_CMD` | `tesseract` on `PATH` | Path to the Tesseract binary (bundled installs). The page is passed over stdin/stdout; no image file is written. |
| `DLP_OCR_PAGE_TIMEOUT_S` / `DLP_OCR_DOC_TIMEOUT_S` | `60` / `600` | Wall-clock limit for one OCR call (the Tesseract process is killed) and for all OCR of one file, masking and verification together. Over either: `ocr_timeout`, nothing is released. |
| `DLP_OCR_INK_THRESHOLD` / `DLP_OCR_MIN_TEXT_COVERAGE` | `160` / `0.85` | Ink-coverage check for text OCR skipped: grey level below which a pixel is ink, and the share of text-like ink recognised words must explain. Below it the page is blocked (`ocr_low_text_coverage`); smaller unexplained regions are re-read, then blacked out. |
| `DLP_OCR_DPI` / `DLP_OCR_MAX_PIXELS` / `DLP_OCR_MAX_PAGES` | `300` / `40000000` / `50` | Render resolution for OCR and the redacted page; pixel cap per page (big pages render at a lower dpi, under 100 dpi is blocked); scanned pages per file before `ocr_too_many_pages`. |
| `DLP_OCR_MIN_WORD_CONFIDENCE` / `DLP_OCR_MAX_LOW_CONFIDENCE_RATIO` / `DLP_OCR_MIN_MEAN_CONFIDENCE` | `0.5` / `0.15` / `0.6` | Words under the first are blacked out; a page with more unreadable words than the ratio, or a lower mean, is blocked (`ocr_low_confidence`). |
| `DLP_OCR_DIGIT_GUARD` | `9` | On OCR pages, black out every digit run of at least this many digits even when no detector fired (OCR misreads break card/IBAN checksums). `0` turns it off. |
| `DLP_OCR_DENOISE_SIGMA` | `3.0` | Tesseract: apply a 3×3 median filter when the page's noise estimate is above this (fax-quality scans). |
| `DLP_OCR_VERIFY_VIEWS` | `standard,denoised` | How the redacted output is re-read before it is released. `standard` alone halves verification time. |
| `DLP_GATEWAY_ENABLED` | false | F6: enable the OpenAI-compatible `/v1/chat/completions` gateway. With the flag off the route returns 501 before reading credentials; the F6 scaffold still returns 501 (not implemented) when on. |
| `DLP_OTEL_ENABLED` | false | F8: install JSON logging and tracing, and mount `/metrics`. Off means no SDK import, no exporter, no log-handler change and no metrics route. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | unset | OTLP endpoint used only when `DLP_OTEL_ENABLED` is on and the optional SDK is installed. Unset uses the SDK default (`localhost:4317`). |
| `DLP_OOXML_PARTS` | `block` | Word charts, SmartArt, glossary documents and custom XML text are not scanned, so files containing them are blocked. `warn` sends them with a warning (hard evidence such as card numbers inside them is still caught by the raw package scan). |
| `DLP_EXTENSION_IDS` | unset | Extra extension IDs the backend accepts (the pinned ID is always allowed) |
| `DLP_VAULT_PERSIST` | `true` | Keep fake↔real mappings across restarts (encrypted SQLite). `false` = memory only. |
| `DLP_VAULT_DB_PATH` | `~/.pii_gateway_vault.db` | Vault database (mode 0600). Expiry uses wall-clock time (24 h TTL). |
| `DLP_VAULT_KEY` | OS keystore | Fernet key. By default the key and the vault's index key are kept in the OS credential store (Windows Credential Locker, macOS Keychain, Linux Secret Service) via the optional `keyring` package, so a copy of the home folder does not carry them. Without a keystore (headless Linux, `DLP_KEYSTORE=file`) they fall back to owner-only files and the DB, which protects against copying the DB alone but not against someone with access to your account. An old key file is moved into the keystore on first start. Set `DLP_VAULT_KEY` from a secret store for stronger control. |
| `DLP_TIER1_PER_KCHAR_S` / `DLP_TIER2_PER_KCHAR_S` | `0.05` / `0.5` | Extra time budget per 1000 characters on top of `DLP_TIERn_TIMEOUT_S`, so big inputs are not judged like chat prompts. Caps: `DLP_TIERn_MAX_S` (prompts, 10 / 20) and `DLP_TIERn_FILE_MAX_S` (file batches, 60 / 300). Measure your hardware with `python benchmark_tier2.py`. |
| `DLP_MIN_SCORES_FILE` | unset | JSON of per-label minimum scores from the bake-off (`{"PERSON": 0.35}` or a report with `min_scores`). Non-validated spans below their label's floor are dropped; validated spans and critical secrets are never affected. A bad file stops startup. |
| `CLOUD_URL` / `CLOUD_ENROLL_KEY` | unset | Enable cloud sync: enroll once with the enrollment key, then use the per-device token (saved 0600 in `~/.pii_gateway_cloud_endpoint.json`, override with `DLP_CLOUD_TOKEN_FILE`) for heartbeat, audit metadata and policy pull. The org admin key is never used here. `CLOUD_URL` must be `https://` (or localhost). |

Pulled policies change live masking, except that critical secrets (cards, keys, SSN, …) can never be set to `keep`.
Audit events that can't be delivered are retried (bounded buffer), and demask calls are audited as `demask` events.

With cloud sync enabled, the org's **deny terms** (project/client names that must never leave) and
**internal domains** (`corp.acme.com`: every `*.corp.acme.com` host is internal) are pulled from the cloud
with the policies and applied live to Tier 1. Edit them with `PUT /api/tenant-config` (admin key).

### Gateway and observability (F6/F8 scaffold)

`POST /v1/chat/completions` always exists so an OpenAI-compatible client gets a clear answer.
While `DLP_GATEWAY_ENABLED` is off it returns 501 `gateway disabled` before reading the token;
when the flag is on it requires the install token and still returns 501 until F6 implements
masking and upstream forwarding. The request body is never logged or echoed.

When `DLP_OTEL_ENABLED` is on, the app installs the JSON log formatter (timestamp, level, logger,
message, `trace_id`, allow-listed metadata, exception class only) and tries to configure an OTLP
tracer; a missing optional SDK logs a warning and leaves masking untouched. Install it only where
you want tracing: `pip install opentelemetry-sdk opentelemetry-exporter-otlp-proto-grpc`.
`/metrics` is mounted only in that mode and requires both a loopback peer and
`Authorization: Bearer <install token>`. The local Collector/Prometheus/Grafana stack is
`infra/docker-compose.yml`; see `docs/observability.md` for the metric/span names and the no-PII
rules.

### Cloud backend

| Variable | Default | Description |
|---|---|---|
| `DB_URL` | `sqlite:///./cloud_backend.db` | SQLAlchemy database URL. Use `postgresql+psycopg://user:pass@host/db` for Postgres. |
| `CORS_ORIGINS` | `*` | Comma-separated list of allowed origins for the dashboard. Restrict in production. |
| `HOST` | `0.0.0.0` | Bind address. Use `127.0.0.1` behind a reverse proxy. |
| `PORT` | `8000` | Listen port. |
| `LOG_LEVEL` | `info` | `debug` / `info` / `warning` / `error` |
| `CLOUD_ADMIN_API_KEY` | generated | Admin key for the dashboard (>= 24 chars). Unset = generated and printed once in the server log. |
| `CLOUD_ENROLL_KEY` | generated | Enrollment key for local backends (>= 24 chars, different from admin key). Rotate with `POST /api/admin/rotate-enroll-key`. |
| `CLOUD_COPILOT_ENABLED` | false | F4: mount `/api/copilot/*`. Off means the routes do not exist (404). |
| `CLOUD_INSIGHTS_ENABLED` | false | F5: mount `/api/insights/*`. Off means the routes do not exist (404). |
| `ANTHROPIC_API_KEY` | unset | Enables the agents when set. Absent = the routes report `available: false` and return 503; it never blocks policy or audit work. |

### Agentic admin (F4/F5 scaffold)

The two agent route families are mounted only when their flag is on, and every route requires the
**admin** API key (an enrollment or endpoint token is rejected). The organization comes from the
key, never from the body or query string, so proposals, anomaly scores and weekly summaries are
tenant-isolated. `ANTHROPIC_API_KEY` is read when an agent is constructed; the SDK import lives
inside the agent and is never executed by import, status or a flag-off deployment.

| Route | Purpose |
|---|---|
| `GET /api/copilot/status` | Flag/key/tool status; never returns the key |
| `GET /api/copilot/proposals` | This org's proposals, newest first |
| `POST /api/copilot/propose` | Validate a proposed action; 503 until F4 implements the agent |
| `GET /api/insights/status` | Flag/key/tool status |
| `GET /api/insights/weekly` | Stored weekly summaries for this org |
| `GET /api/insights/anomalies` | Stored anomaly scores for this org |
| `POST /api/insights/query` | Bounded aggregate query over `audit_events_v`; 503 until F5 |
| `POST /api/insights/summarize` | Ask the insights agent for a week; 503 until F5 |

Migration `0004_agentic_admin.py` adds `copilot_proposals`, `anomaly_scores` and
`weekly_summaries` (each `org_id`-indexed) plus the read-only `audit_events_v` view. The view
omits `conversation_id`; none of the tables stores prompt text, model transcripts or entity
values. The scaffold agents and services fail explicitly (`503`) instead of returning fabricated
results.

### Dashboard

| Env var | Default | Required | Notes |
|---------|---------|----------|-------|
| `VITE_CLOUD_BACKEND_URL` | `http://localhost:8000` | Yes | The cloud backend's URL. Inlined at build time. |

---

## Tests

```bash
cd local-backend
.venv/bin/pytest -v
```

Tests that need the real gliner2 model are skipped when it is not installed.

Extension: `cd extension && npm test` (mocked `chrome.*` and CDP, the real service worker). Dashboard: `cd dashboard && npx tsc --noEmit && npm run build`. Website: `cd website && npx tsc --noEmit && npm run build`. Cloud: `cd cloud-backend && pytest` (PostgreSQL tests run when `TEST_POSTGRES_URL` is set). Run everything at once with `scripts/run_all_tests.sh`. GitHub Actions runs these suites and additional security/integration checks; see [CI/CD](#cicd) and the [CI guide](docs/ci/README.md).

Areas covered: merge/masking/vault invariants, Tier 1 and Tier 2, the detection pipeline, the evaluation harness and
frozen hold-out hash, the API, security (token, origin, pinned extension ID), multimodal files, cloud sync and audit events.
`tests/test_no_pii_in_logs.py` runs representative `/api/mask`, `/api/detect`, `/api/process_file` and
`/api/mapping` requests with synthetic secrets and asserts none appears in captured JSON logs; extend it
whenever a feature adds a log field. The red-team command used by the testing gate
(`python -m dlp_core.eval.redteam --fail-above 0.0`) prints an explicit skip and writes no report until
F7 supplies the campaign runner and corpus; it never fabricates a clean run.
`pytest.ini` in each backend collects the whole suite (`local-backend` covers `tests/` and `../packages/dlp_core/`; `packages/dlp_core/pytest.ini` collects the package when run from its own directory); per-file counts are not listed here because they drift.

---

## CI/CD

GitHub Actions runs Fast CI, Integration CI, and a non-required Testing gate. The [CI guide](docs/ci/README.md) is the single reference for jobs, local reproduction, troubleshooting, security policy, branch protection, and current status.

| Workflow | Triggers | Required aggregate check |
|---|---|---|
| Fast CI (`.github/workflows/ci.yml`) | PR/push to `development`, `testing`, `main`; merge queue; manual dispatch | `required-checks` |
| Integration CI (`.github/workflows/integration.yml`) | Push to `development`, `testing`, `main`; PR to `testing`, `main`; merge queue; manual dispatch | `integration-required` |
| Testing gate (`.github/workflows/testing-gate.yml`) | PR to `testing`, `main`; manual dispatch | None (placeholder, not required) |

PRs to `development` run Fast CI only. Queued entries in the active `development` merge queue run Fast CI and Integration CI through their `merge_group` triggers. Both required workflows use read-only permissions, ref-scoped concurrency with cancellation, job timeouts, and fail-closed aggregate gates: missing, skipped, cancelled, failed, or malformed upstream results fail.

**Security and quality:** tests, lint/typecheck/build, workflow validation, integration/container checks, and unapproved Gitleaks findings are blocking. Valid findings from `pip-audit`, `npm audit`, Bandit, Hadolint, Trivy, Ruff format, and mypy are report-only, but any scanner/install/checksum/database/network failure is blocking. Report-only is not a waiver. Known findings and the dated enforcement plan (2027-01-15 for new Critical/High dependency/container findings with fixes; 2027-02-15 for Bandit/Hadolint) are in the [security policy](docs/ci/README.md#security-and-quality-policy).

**Branch protection:** the repository ruleset `development` is active: 1 approval, code-owner review, last-push approval, review-thread resolution, linear history, no force-push/deletion, `code_quality` errors, Copilot review, and a rebase merge queue. No required status checks are configured yet, so add `required-checks` (and `integration-required` on `testing`/`main`) there; no repository ruleset currently covers `testing` or `main`. Inherited organization rulesets and `.github/CODEOWNERS` placeholders still need owner action. See [Branch protection](docs/ci/README.md#branch-protection).

**Current limits:** hosted Fast CI passed all eight jobs, including `required-checks`, on `2f148d8` (run `50934858622`, 2026-12-22) and failed the website build on `63ee9de` (run `50940092815`); earlier validation passed at `e6d7a2f` and `1f4d359`, while Integration CI last passed on `1166d0d` and later branch changes still need a fresh hosted run. Raw hosted logs were inaccessible. Website fonts are now self-hosted with `next/font/local` to remove the build-time Google Fonts network dependency behind the intermittent website build failures (hosted revalidation pending). Local containers use CPU-only Torch; production GPU support, existing-data migration safety, external testing activation, security remediation, and enforcement of required status checks remain pending. See [Current status and limits](docs/ci/README.md#current-status-and-limits).

---

## Deployment

Models are pinned in `scripts/models.json` (full 40-character commit SHAs) and downloaded once by `scripts/fetch_model.py` (`--list`, `--name tier2`, or `--all`), then loaded from disk, so a model cannot change underneath a deployment. The current manifest has the Tier 2 entry only; F1 and F3 add their entries when they choose an engine. The extension is force-installed by Chrome policy, which can also lock protection on (`protectionLocked`). The extension ID is pinned (`efcejekkbkbbknfpjgbpkojgnoomggbi`); keep `doppel-extension.pem` secret, because whoever holds it can publish an update Chrome will accept as Doppel.

---

## Evaluation

### Tier 1 baseline (frozen hold-out, 298 cases)

> Numbers are from the last full evaluation run. The hold-out file itself is not committed (it contains synthetic secrets that GitHub push protection rejects); regenerate it with `python -m dlp_core.eval.make_holdout`, which is checked against `holdout_v1.sha256` by a test.

| Metric | Value |
|--------|-------|
| Character-level leak recall | 0.974 |
| Strict F1 | 0.975 |
| Benign false positives | 1/40 |
| P95 latency | 0.45ms |

### Tier 2 bake-off (461 cases, 6 models)

GLiNER2-PII-multi selected. All labels met target threshold — no fine-tuning needed.

### Bake-off tool

```bash
python -m dlp_core.eval.bakeoff --candidates <your-candidates.json> --out eval/bakeoff --device cuda
```

The candidates file is a `{"candidates": [...]}` list; its fields are the `Candidate` dataclass in
`packages/dlp_core/eval/bakeoff.py`. Each candidate runs in its own subprocess (crash isolation). Thresholds swept offline. Usage and options are in the docstring of `packages/dlp_core/eval/bakeoff.py`.

---

## Project Structure

```
AI_Privacy_Gateway/
├── packages/
│   └── dlp_core/                # Shared pure Python detection engine (package `dlp-core`)
│       ├── span.py              # Span contract (start, end, label, score, source, validated)
│       ├── policy.py            # Label → Action (unknown = REDACT, fail-closed)
│       ├── merge.py             # MergeEngine (union overlaps, strictest wins)
│       ├── masker.py            # OffsetMasker (offset-based, no str.replace) + Demasker
│       ├── vault.py             # Vault (Fernet-sealed, HMAC-keyed); PersistentVault = encrypted SQLite
│       ├── keystore.py          # OS credential store for the vault keys (file fallback)
│       ├── detection.py         # DetectionPipeline (parallel tiers, refiners, timeouts, degraded)
│       ├── features.py          # Feature-flag registry (all default off)
│       ├── rewrite.py           # F2 safe-rewrite generator seam (unavailable stub)
│       ├── segments.py          # SegmentMasker (per-segment offset edits for files)
│       ├── residual_scanner.py # Independent last-gate (checksums only, fail-closed)
│       ├── tier1/               # Deterministic (regex + validators) — 24 entity types
│       ├── tier2/               # Semantic (GLiNER2-PII) — 17 labels
│       ├── tier3/               # F1 contextual judge seam (config + unavailable refiner)
│       └── eval/                # Eval harness + bake-off + hold-outs + case format + red-team skeleton
├── local-backend/               # FastAPI backend (installs dlp-core editable)
│   ├── requirements.txt         # Service dependencies + `-e ../packages/dlp_core`
│   ├── app/                     # FastAPI layer (thin wrappers)
│   │   ├── api/                 # mask, demask, mapping, detect, process_file, policies, proxy
│   │   ├── pipeline/engine.py   # Shared singleton wiring
│   │   ├── cloud_sync.py        # Enroll, heartbeat, audit events, policy + tenant config pull
│   │   ├── gateway/             # F6 OpenAI/MCP seams (no network call in the scaffold)
│   │   ├── observability/       # F8 JSON logs, metrics registry, lazy OTel seam
│   │   ├── multimodal/          # File pipeline, content-based type detection, OOXML scrubbing
│   │   │   ├── handlers/        # Per-format handlers (PDF, Word, Excel, text, image)
│   │   │   ├── ocr/             # F3 OCR protocol + offset-to-box adapter (unavailable stub)
│   │   │   └── visual/          # Shared VisualRegion/OcrWord geometry (F3/F6 contract)
│   │   └── security/            # Token, origin check
│   └── tests/                   # Integration tests
├── extension/                   # Chrome extension (Manifest V3, chrome.debugger)
│   ├── manifest.json            # debugger permission, host_permissions
│   ├── managed_schema.json      # Enterprise policy: protectionLocked
│   ├── src/background/          # CDP interception, file/text masking calls, state.js
│   ├── src/content/             # file-interceptor, demask (display only)
│   ├── tests/                   # node --test (mock chrome/CDP)
│   └── src/popup/               # Popup UI (stats, attach status)
├── cloud-backend/               # Cloud control plane: policies, audit, tenant config, devices (Alembic, PostgreSQL-ready)
│   ├── app/agents/              # F4/F5 typed tool schemas + lazy, unavailable agent stubs
│   ├── app/services/            # F4/F5 simulation, anomaly and audit-query stubs (metadata only)
│   ├── app/api/                 # policy/audit/tenant/admin + opt-in copilot/insights routers
│   └── alembic/                 # Schema migrations (tenant-scoped, indexed by org_id)
├── dashboard/                   # Admin dashboard: activity, policies + history, devices, detection settings, admin log
├── docs/                        # ADRs, observability naming guide, and CI documentation
├── infra/                       # Collector/Prometheus/Grafana compose stack (F8 scaffold)
├── scripts/                     # fetch_model.py (pinned model manifest), dev setup, run_all_tests.sh
└── website/                     # Next.js marketing site
```

---

## Key Design Decisions

1. **chrome.debugger over MAIN-world fetch override.** CDP `Fetch.enable` intercepts at the network layer — below page SW, page workers, and page CSP. Survives ChatGPT bundle changes. ~150 LOC vs ~600 LOC.
2. **Offset-based masking, never str.replace.** Eliminates cascading replacement, substring corruption, and "John" in "Johnson" bugs.
3. **Fail-closed.** If any step fails, the request is blocked. No raw PII ever leaves the device.
4. **Per-conversation vault.** Same real value → same fake within a chat. Cross-conversation → different fakes (no fingerprinting). Fernet-encrypted at rest.
5. **Independent residual scanner.** Last gate, shares no code with primary detector. Checksums only (Luhn, mod-97, JWT structure, API key prefixes).
6. **Honest degradation.** `degraded`, `uncovered_labels`, `coverage_complete` in every response. Client always knows what wasn't checked.
7. **Faker over anchors.** Descriptive anchors rejected after empirical eval (76% re-identifiability vs 14% chance baseline).

-----

## Team

Graduation project — 5-person team, 4-week development window.

| Role | Responsibility |
|------|---------------|
| Detection engine + evaluation | Tier 1 + Tier 2 + bake-off |
| Vault, security, API | Fernet vault, token auth, endpoints |
| Browser extension | CDP interception, popup UI |
| Routing table + policy | Per-label actions, cloud policy sync |
| Cloud backend + infrastructure | Control plane (policies, audit, tenant config, devices) and dashboard |

---

## License

See the parent repo's LICENSE.
