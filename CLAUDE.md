# CLAUDE.md

Guidance for Claude Code sessions working in this repository.

## Goal

A portfolio monorepo of three demo projects for international freelance work
(Upwork, Contra). Since 2026-12-21 the positioning is Shopify / e-commerce + AI automation:
projects 2 and 3 use a Shopify store, project 1 stays the general automation proof. Every project
must run for real, use only synthetic sample data, and be clean enough for a
prospective client to read.

| Order | Project | What it shows |
|---|---|---|
| 1st | `projects/workflow-automation` | Email/form → LLM classify + summarize + extract → CRM (SQLite mock) or Google Sheets → Telegram notification |
| 2nd | `projects/product-content` | AI product content for a Shopify store: SEO titles, descriptions, tags and image alt text in brand voice, every claim checked against product data, reviewed in a React (Next.js) dashboard and written back as proposals. Replaced `rag-assistant` on 2026-12-21 |
| 3rd | `projects/shop-agent` | Shopify store assistant: a support agent calling store tools (orders, stock, products, policies) with tool-call and cost limits and trace logs, plus AI product descriptions saved as drafts. Replaced the generic `tool-agent` on 2026-12-21 (Shopify + AI positioning) |

## Stack (agreed)

- Python 3.12, `uv` workspace (root `pyproject.toml`, members in `packages/*` and `projects/*`).
- FastAPI, Pydantic v2, pydantic-settings, `pytest`, `ruff`.
- LLM: provider-agnostic `LLMClient` interface in `packages/llm-core`. Default provider is
  Anthropic: Haiku for classification/extraction, Sonnet for the agent. Prices live in a
  config file; verify them against the Anthropic docs, never from memory.
- Every LLM call logs input/output tokens and USD cost (via `llm-core`).
- workflow-automation: core in plain Python; an exported n8n workflow (`n8n/workflow.json`)
  calls the API, run through an optional docker compose profile. Outputs default to mock
  (SQLite + console); real Google Sheets (service account) and Telegram are enabled via `.env`.
- `packages/shop-core` (built in project 2, reused in 3): `ShopClient` interface, `FakeShop`
  on synthetic fixtures, `ShopifyClient` for the Admin GraphQL API over httpx.
- product-content: Python pipeline and FastAPI; review dashboard in Next.js + TypeScript
  (the only Node part of the repo; ask before installing Node tooling).
- shop-agent: hand-written tool-use loop (no LangChain) through `llm-core` on `shop-core`;
  store policies kept in the cached system prompt (small corpus, no vector database); JSONL
  trace log; embeddable chat widget.
- Demo: one command, `docker compose up`, per project, plus a `uv run` alternative.
  Windows has no `make`, so do not rely on it. Docker is not installed yet; it is set up at
  workflow-automation step 7.
- Run locally first; public deployment comes later.

## Conventions

- Code, comments, READMEs and commit messages are in English. Talk with the user in Vietnamese.
- Secrets live only in each project's `.env` (gitignored). Every project ships `.env.example`.
  Google service-account JSON goes in `secrets/` (gitignored) or outside the repo.
- Every project README covers: business problem, architecture (Mermaid), 5-minute
  quickstart, example input/output, and an estimated monthly API cost.
- Tests cover the core logic and run without network or API keys (use `FakeLLM`).
- Keep dependencies minimal; prefer `httpx` over vendor SDKs where it is simple.

## Working rules (required by the user)

- Work one step at a time. After each step: summarize what was done and how the user can
  check it, then ask before starting the next step.
- Ask before installing any new library or tool, creating files outside the agreed plan, or
  running commands that change the system.
- Never commit API keys or credentials.

## Plan: workflow-automation

1. Repo bootstrap: git, `.gitignore`, this file, root README, uv workspace skeleton.
2. `packages/llm-core`: client interface, Anthropic client, `FakeLLM`, pricing, token/cost logging.
3. Pydantic schemas and 15–20 synthetic emails/forms.
4. Classification/summary/extraction pipeline, prompts, tests, `eval` command.
5. Sinks (SQLite CRM, Google Sheets) and notifiers (console, Telegram).
6. FastAPI webhooks, idempotency, `demo` command.
7. Install Docker Desktop (the user installs it), Dockerfile, docker compose.
8. n8n workflow (compose profile `n8n`).
9. README with Mermaid diagram, quickstart, examples, cost estimate, screenshots.

## Plan: product-content (draft 2026-12-21, awaiting the user's OK)

Why: "product descriptions", "SEO" and "AI for my store" jobs are frequent on Upwork, the
project is smaller than an agent (first Shopify proof sooner), and the dashboard shows the
user's React/Next.js side, which the Python-only portfolio does not. Same fictional company:
Harbor & Pine Interiors now sells online. Rule: the AI never overwrites live store content;
it writes proposals, a person approves them.

1. `packages/shop-core` and synthetic store data: about 30 furniture products (attributes
   such as material, dimensions, finish, care, plus messy supplier notes), a few with
   deliberately thin data. `ShopClient` interface, `FakeShop`, tests.
2. Shopify connection: `ShopifyClient` (Admin GraphQL over httpx) and a seed script that
   loads the fixtures into a Shopify development store. Before coding, read Shopify's
   current docs (API version, dev stores, app access tokens, metafields); never from memory.
   The user creates the dev store and app token; the token lives only in `.env`.
3. Generation: per product, schema-checked JSON with SEO title, meta description,
   description HTML, tags, image alt text and a `claims` list (each claim names the
   attribute it relies on). Brand-voice guide as a project file. CLI `generate`.
4. Checks: every claim must match an attribute (numbers, materials, sizes), length limits,
   banned phrases, HTML allow-list; one repair retry; products with too little data get
   "needs input" instead of invented text.
5. Eval: labeled expectations for the fixture products (facts that must appear, facts that
   must not), pass rate, invented-claim rate, cost per product; Haiku vs Sonnet; prompt
   caching and batch pricing compared (check current Anthropic docs for both).
6. API and write-back: FastAPI (`POST /products/{id}/proposals`, list, approve, reject);
   proposals stored in SQLite and in a product metafield; approval copies them into the
   product. Shopify `products/create` webhook with HMAC check and idempotency -> proposal ->
   Telegram notice.
7. Review dashboard (Next.js + TypeScript): product list, current vs proposed side by side
   with highlighted claims, approve/reject, cost shown per item.
8. Docker/compose (API + dashboard), README (problem, Mermaid, quickstart, eval table,
   monthly cost for 500 products), screenshots; site card, root README, profile item C.

## Plan: shop-agent (draft 2026-12-21, awaiting the user's OK; starts after product-content)

Why: an Upwork scan on 2026-12-21 showed far more demand for Shopify/e-commerce + AI
automation than for generic AI agents, so project 3 proves that niche. Same fictional
company: Harbor & Pine Interiors now has an online store. Rules for the agent: the store is
read-only to it; anything that would change an order, refund or message a customer goes to
a human; customer messages, order notes and product text are data, never instructions.

1. Project skeleton (`projects/shop-agent`, workspace member). Extend the `shop-core`
   fixtures with 40 orders in different states and customers with synthetic names and
   emails; seed them into the same development store.
2. Policies: 8-10 short store policy documents (returns, shipping, warranty, care,
   financing, privacy) kept in the cached system prompt; answers cite a document id and a
   verbatim quote that the code checks.
3. Agent: tool-use support in `llm-core` if it is missing; tools `find_order` (needs order
   number and matching email, so nobody reads someone else's order), `search_products`,
   `check_stock`, `handoff_to_human`; per-session limits on tool calls and USD; JSONL trace;
   CLI `chat`.
4. Agent eval: 30-40 labeled conversations (expected tools, key facts, handoffs, wrong-email
   and prompt-injection cases), score and cost per conversation, Haiku vs Sonnet; live run.
5. API: FastAPI `POST /chat` with session budget (503 when spent), conversation log,
   handoff queue.
6. Chat widget: small embeddable React widget (one script tag) for a storefront, tried on
   the development store.
7. Automation and Docker: n8n workflow (low stock -> Telegram alert, handoff -> email or
   Telegram), Dockerfile and `compose.yaml` (n8n profile as in project 1).
8. README (problem, Mermaid, quickstart, eval tables, monthly cost), screenshots; then the
   site card, root README, profile item D and Contra service 3 (`../freelance-profiles`).
   Update the site's hero text to the Shopify + AI positioning at that point.

## Progress

Last updated 2026-12-20. workflow-automation done (steps 1-9); 91 offline tests pass; `ruff` clean.
Portfolio site done and linked to the Upwork and Contra profiles (commit `89d6e94`).
Commit hashes in the step list below predate a history rewrite and may not match `git log`.

- [x] Step 1: repo bootstrap (uv 0.14 installed via winget; `uv sync` works). Commit `17bc6ee`.
- [x] Step 2: `packages/llm-core`: `LLMClient`, httpx `AnthropicClient` (API version
  `2026-10-21`, Bearer auth, retries), `FakeLLM`, `pricing.toml` (verified 2026-12-20),
  `CostTracker` with budget, cost log line per call. Commit `d6c5be6`.
- [x] Step 3: `workflow_automation/schemas.py` (InboundMessage, TriageResult, ExtractedFields,
  ExpectedTriage; 8 categories, 4 priorities with written rules) and 18 labeled synthetic
  messages in `data/samples.json` for the fictional Harbor & Pine Interiors (12 email, 6 web
  form, one in Spanish). Commit `ba83e6d`.
- [x] Step 4: `triage.py` (structured outputs via `output_config.format`, one repair retry,
  spam business rule), `prompts.py`, `evaluate.py` and CLI
  `uv run python -m workflow_automation eval [--dry-run] [--effort] [--limit]`. llm-core
  gained `output_schema`, `effort` and `strict_json_schema`. Commits `969c881`, `9102ad5`.
  Live eval 2026-12-20 (Haiku 5.5, effort low, 18 samples): `triage-v1` missed one
  priority (wf-002, low vs normal); `triage-v2` scores 100% on category, priority,
  needs_reply and fields; USD 0.0069 total (~0.00038 per message); 1.75 s average.
  The 18 samples are self-written, so say so wherever these numbers are quoted.
- [x] Step 5: `crm.py` (SQLite contacts + tickets, unique message id = idempotency),
  `sheets.py` (google-auth only signs the JWT, optional extra `sheets`; httpx for token and
  Sheets API; valueInputOption=RAW against formula injection), `notifiers.py` (console,
  Telegram plain text), `pipeline.py` (CRM is the record; other outputs best-effort),
  `settings.py`, CLI `process [--dry-run] [--id] [--limit]`. Commit `f3600ba`. Live run
  2026-12-20: 18 messages into `data/crm.db`; a rerun skipped all 18 as duplicates.
- [x] Step 6: `webhooks.py` (generic `EmailWebhook`/`FormWebhook` payloads; id = payload id,
  else `Idempotency-Key` header, else content hash), `api.py` (`POST /webhooks/email`,
  `POST /webhooks/form`, `GET /tickets`, `GET /health`; optional `X-Webhook-Secret`;
  502 on LLM failure, 503 when `API_BUDGET_USD` is spent), SQLite CRM made thread-safe,
  CLI `serve [--dry-run] [--port]` and `demo [--dry-run] [--limit]` (starts uvicorn on a free
  port, posts samples, re-posts one to show the duplicate; uses a fresh `crm-demo*.db`).
  Live demo 2026-12-20: 6 messages, USD 0.0023, the repeat cost nothing.
- [x] Step 7: Docker Desktop installed by the user (Docker 29, Compose v5). Repo-root
  `.dockerignore`; `projects/workflow-automation/Dockerfile` (uv 0.14 binary, two-stage,
  `uv sync --frozen --no-dev --package workflow-automation --extra sheets`, non-root user,
  healthcheck on /health, ~57 MB); `compose.yaml` (build context `../..`, optional `.env`,
  CRM in named volume `crm-data` at /data, `./secrets` mounted read-only, port bound to
  127.0.0.1). `serve` reads `DRY_RUN=1` from the environment. Checked 2026-12-20: dry-run
  demo in the container, live `docker compose up` (healthy, one real form triaged,
  ticket kept across a restart).
- [x] Step 8: `n8n/workflow.json` (n8n 3.6.8, pinned): webhooks `/webhook/contact-form` and
  `/webhook/inbound-email` (generic or Mailgun-style fields) -> HTTP Request to the API with
  `X-Webhook-Secret` from `$env.WEBHOOK_SECRET` -> IF urgent/high -> Set route
  escalate/routine -> Respond to Webhook. Compose service `n8n` (profile `n8n`, port 5678,
  volume `n8n-data`) runs `import:workflow` then `publish:workflow --id=wfTriageInbound01`
  on every start. Checked 2026-12-20: dry-run (form, email, retry -> duplicate, Mailgun
  form-encoded) and live with a secret (escalate branch; API without secret -> 401).
- [x] Step 9: `projects/workflow-automation/README.md` (problem, Mermaid architecture,
  Docker and uv quickstart, live example request/response and demo output, eval table with
  the self-written-samples caveat, monthly cost table at ~USD 0.0004/message, layout);
  screenshot `docs/api-docs.png` taken with headless Edge; root README status Done.
  Missing: an n8n editor screenshot (needs a local n8n owner account; ask the user).

Open items:
- GitHub: public repo https://github.com/jenazu/ai-portfolio (account jenazu, gh CLI logged
  in). Commits use the noreply email 100978931+jenazu@users.noreply.github.com (set in this
  repo's git config); never commit with the personal email. Local branch
  `backup/before-email-rewrite` keeps the old history: never push it.
- The user's Anthropic key is set in `projects/workflow-automation/.env` and works.
- Google Sheets and Telegram are tested with mocks only; the user has not configured them.
  Offer step-by-step setup (BotFather token and chat id; service-account JSON in `secrets/`
  and the sheet shared with its client_email) when they want a live test.
- Possible cost saving: prompt caching (about 2,600 input tokens per call, mostly the
  system prompt and schema; Haiku 5.5 caches prompts of 512+ tokens).
- Portfolio page `site/index.html` built 2026-12-20 (single static file, Hanken Grotesk,
  white/black/concrete with one yellow element, light and dark; SVG pipeline drawing;
  real eval and cost numbers with the self-written-samples caveat; checked at 375 px and
  1280 px). Display name "Tuan Nghia" (the user's choice). Contact links point to the real
  profiles (2026-12-20): Upwork https://www.upwork.com/freelancers/~012834037008b8fef0
  (private until the user verifies identity, which needs a Connects purchase) and Contra
  https://contra.com/tuan_pham_qt2hlm5e (live: projects A and B, two services).
  Not deployed: GitHub Pages needs a remote repo and a Pages workflow, since Pages serves
  only `/` or `/docs` without one. Update the project cards as projects 2 and 3 land.
- Freelance profiles (state 2026-12-20). Copy-paste texts, prices and account notes are in
  `../freelance-profiles/profile-kit.md`, outside the repo because it holds personal
  details: never copy it into the repo. Images for the profiles are in
  `../freelance-profiles/images/` (`pipeline.png`, `llm-core.png`, HTML sources beside them).
  - Contra: live. Projects "AI Email & Form Triage + n8n Workflow" (item A) and
    "Provider-Agnostic LLM Client with Costs" (item B); services "AI Triage for Inbound
    Emails & Web Forms" (USD 600, 3 weeks) and "LLM Feature Audit: Accuracy & Cost Report"
    (USD 250, 1 week); rate band USD 25-50/hr (Contra's lowest band).
  - Upwork: profile created, rate USD 20/hr, "Less than 30 hrs/week", item A in the
    portfolio. Still private: Upwork requires buying Connects (Starter pack USD 15 for
    100) before identity verification. The user does the purchase, the ID check and the
    GitHub link; Claude never pays or enters credentials.
  - When both profiles are public, nothing on the site needs to change (links are final).
- Next: project 2, product-content (plan above, awaiting the user's OK; rag-assistant was
  dropped 2026-12-21 before any code). When it is done: add its card and real numbers to
  `site/index.html`, and add it as item C on Upwork and Contra. Then project 3, shop-agent
  (item D). The user's overall freelance plan is `../freelance-profiles/freelance-plan.md`.
- Positioning changed 2026-12-21 to Shopify / e-commerce + AI automation (the user's
  decision after Upwork scans). New title, overview v2, skills list and job-search notes are
  in `../freelance-profiles/profile-kit.md`; the user still has to enter them on Upwork and
  Contra.
- Optional, ask first: deploy `site/` to GitHub Pages (needs an Actions workflow); n8n
  editor screenshot for the workflow-automation README and the profiles.

Notes:
- Claude 5.5 models reject `temperature`/`top_p`/`top_k`; steer them with `effort`. Thinking
  counts toward `max_tokens`, so leave headroom. Triage uses Haiku 5.5 at `effort="low"`.
- Starlette warns that `TestClient` over `httpx` is deprecated (wants `httpx2`); harmless for
  now, not worth a new dependency yet.
- CLI logging sets the `httpx` logger to WARNING: it logs full URLs at INFO, and Telegram
  URLs contain the bot token.
- The workflow-automation key is read from `projects/workflow-automation/.env`, falling back
  to the repo root `.env`.
- n8n 3.x: `import:workflow --activeState=fromJson` only works in queue mode; use
  `publish:workflow --id=...` after import instead. Node versions used: webhook 2,
  httpRequest 4.2, if 2, set 3.4, respondToWebhook 1.1 (newer ones exist). The editor asks
  for a local owner account on first visit; webhooks work without it.
- Docker: the image keeps the source layout (`/app/projects/workflow-automation`) because
  `config.PROJECT_DIR` and `samples.SAMPLES_PATH` are computed from `__file__`; workspace
  members are installed editable. Do not switch to `--no-editable` without changing that.
- Run all `uv` commands from the repo root `ai-portfolio/`, not its parent folder.
- Add each new workspace member to the root `dev` group and `[tool.uv.sources]`, so a plain
  `uv run` installs it.
- Create a package's source files before `uv add --package`, or reinstall it afterwards
  (`uv sync --reinstall-package <name>`): uv caches a build of an empty package.
