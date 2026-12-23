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
| 3rd | `projects/shop-agent` | Shopify store assistant: a support agent calling store tools (orders, stock, products, policies) with tool-call and cost limits, trace logs, a React chat widget and handoffs to a person. Replaced the generic `tool-agent` on 2026-12-21 (Shopify + AI positioning) |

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
  (ask before installing Node tooling).
- shop-agent: hand-written tool-use loop (no LangChain) through `llm-core` on `shop-core`;
  store policies kept in the cached system prompt (small corpus, no vector database); JSONL
  trace log; embeddable chat widget.
- Demo: one command, `docker compose up`, per project, plus a `uv run` alternative.
  Windows has no `make`, so do not rely on it. Docker Desktop is installed (since
  workflow-automation step 7).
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

## Plan: product-content (approved by the user 2026-12-22)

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

## Plan: shop-agent (approved by the user 2026-12-22)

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

Last updated 2026-12-23. workflow-automation done (steps 1-9); product-content done
(steps 1-8); shop-agent done (steps 1-8) except seeding orders into the real development store;
656 offline Python tests and 11 Node tests pass; `ruff` clean.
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

product-content:

- [x] Step 1: `packages/shop-core`: `ShopClient` (list, get by id or handle, update content),
  `FakeShop` (in memory, copies in and out), `ProductUpdate` (content fields only; no price,
  stock or attributes), 30 hand-written products in `src/shop_core/fixtures/products.json`.
  `attributes` is the trusted source of facts; `supplier_notes` is untrusted. Four products
  are deliberately thin and others carry traps (wrong material or size, unproven claims, a
  prompt injection): see the table in the package README, and keep it in step with the JSON.
- [x] Step 2: `shopify.py` (`ShopifyClient`, API 2026-10), `settings.py` (`SHOPIFY_SHOP`,
  `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET` in the root `.env`), `seed.py`
  (`uv run python -m shop_core.seed [--dry-run] [--limit]`). Development store
  `harbor-and-pine-interiors` (USD, Basic features) and app "Product Content" created
  2026-12-22 in the user's Dev Dashboard. Checked live the same day: 30 products and 40 images
  read back equal to the fixtures; `update_product` changed only title, description, SEO, tags
  and alt text; a re-seed restored them and kept the same image ids.
- [x] Step 3: `projects/product-content`: `ProductContent` schema (copy, `claims`,
  `questions` for the merchant), `brand-voice.md`, prompt `content-v2`, `generate()` with one
  retry on invalid output, CLI `generate` (`--shop fake|shopify`, reads only, writes
  `out/content.json`), dry-run model. `CostTracker` is now thread-safe (8 parallel calls).
  Live run 2026-12-22, Haiku 5.5, effort medium: 30/30 products, $0.055, about 1 minute, no
  retries. By a scratch check (not in the repo) every claim named a real attribute, lengths
  and HTML tags were within limits, and one claim was not verbatim in the copy.
  For step 5: most output tokens are thinking (1.4k-6k per product); try effort low.
- [x] Step 4: `checks.py` (plain code, no LLM): `check()` matches each claim with its attribute
  and scans the whole copy for unsupported numbers, units, materials, selling points, banned
  words, lengths and HTML; `missing_facts()` gives `needs_input` without an LLM call when a
  product has no material or no dimensions. `generate()` sends failures back once and keeps
  the better version. Result status: `ready`, `needs_review`, `needs_input`.
  Live run 2026-12-22 (Haiku 5.5, effort medium, prompt still `content-v2`): 26 ready, 4
  needs_input, 1 repair, $0.050. This is not an accuracy figure: the same rules drive the
  repair. For step 5, label by hand what the scan misses. A read of that run found: purposes
  and benefits not in the data ("for books and decor", "folds for storage", "to keep it in
  good condition") and the tag "oak" on the oak-veneer sideboard. Also measure omitted facts
  (load limits, care), which nothing checks yet.
- [x] Step 5: `evaluate.py`, `judge.py`, CLI `eval [--model] [--effort] [--repeat] [--no-judge]
  [--check-judge] [--dry-run]`; labels in `data/expectations.json`, judge test cases in
  `data/judge_cases.json`. The judge is Sonnet 5.6 at effort low (10/10 planted, 0/6 false
  alarms). Prompt is now `content-v3` (no purposes, benefits or reasons); new check for wood
  tags that hide a veneer. `AnthropicClient(cache_system=True)` caches the system prompt;
  `pricing.toml` gained Sonnet 5.6 (verified 2026-12-22).
  Live 2026-12-22, invented fact / added remark per text: Haiku low 7/52 and 5/52, Haiku
  medium 0/52 and 0/52 (USD 0.0017 per product), Sonnet medium 0/26 and 1/26 (USD 0.0148).
  With `content-v2`: Haiku low 12/52 and 33/52, Haiku medium 2/51 and 7/51, Sonnet 1/26 and
  5/26. Default stays Haiku medium. All runs together cost USD 1.55. Quote these with the
  caveats in the project README (self-written data, prompt tuned on it, no held-out set).
  Known trade-off: v3 copy is dry and often repeats specs in the paragraph and the list.
- [x] Step 6: `api.py` (FastAPI, port 8001), `service.py` (propose, approve, reject, webhook
  work), `store.py` (SQLite `data/proposals.db`: the record; `:memory:` for the fake store),
  `publish.py` (`build_update`, `changed_fields`), `notify.py`, `settings.py`; CLI `serve
  [--shop] [--dry-run]` and `subscribe URL`. `ShopClient.save_proposal` mirrors the proposal
  to metafield `catalog.content_proposal`. Routes use the product handle, not the id (a gid
  contains slashes). States: pending, needs_input, applying, approved, rejected, superseded.
  Rules: 409 when the product changed since the copy was written; open issues need
  `accept_issues`; tags are only added; `--shop shopify` needs `PRODUCT_CONTENT_API_KEY`.
  The webhook answers at once and works in the background (Shopify allows 5 s); unfinished
  deliveries resume at startup. Checked live 2026-12-22 on `harbor-dining-table`: propose
  (13 s, USD 0.0017), approve, read back equal, a hand edit kept with 409, signed webhook and
  its repeat (posted locally); the product was then re-seeded.
  Not tested: a delivery sent by Shopify itself and `subscribe` (both need a public https
  address, for example a tunnel; ask before installing one), and Telegram (mock only).
- [x] Step 7: `dashboard/` (Next.js 16, React 19, TypeScript 7, npm; no other packages), port
  3001, bound to 127.0.0.1, no login. Server components call the API with the key from
  `.env.local`; server actions propose, approve and reject (`app/actions.ts`). `lib/copy.ts`
  turns HTML into text blocks (never raw HTML in the page) and highlights claims with the
  same matching as `checks.py`: keep the two in step. `lib/api.ts` mirrors the API types by
  hand. New route `GET /products`. Tests: `npm test`, `npm run typecheck`, `npm run build`
  (the build downloads the Hanken Grotesk font). Checked in a browser 2026-12-22 on the
  sample store with Haiku 5.5: list, filters, write, approve, reject with a reason, approve
  with open problems, API down, 375 px, light and dark. Not tried with the Shopify store.
- [x] Step 8: `Dockerfile` (API, same two-stage pattern as project 1, ~50 MB),
  `dashboard/Dockerfile` (Next.js standalone build, node 26 alpine, ~75 MB; `BUILD_STANDALONE`
  switches it on because `next start` does not support that output), `compose.yaml` (both
  build from the repo root; ports on 127.0.0.1 only; volume `proposals`, used only with the
  Shopify store; the dashboard waits for a healthy API). `serve` reads `DRY_RUN` and
  `PRODUCT_CONTENT_SHOP`. Decision dates on the review page now name their time zone.
  Checked 2026-12-22: no key -> clear message and stop; dry run: write, approve and reject
  through the dashboard, restart empties the sample store, a row in the volume survives
  `down` and `up`; live with Haiku 5.5: 10 products, USD 0.015. README, screenshots in
  `docs/` (headless Edge, light theme), site card, root README, profile item C text.
  Not tried: compose with the Shopify store.

shop-agent:

- [x] Step 1: `projects/shop-agent` skeleton (workspace member; CLI `orders [NUMBER]` prints the
  sample orders). `shop-core` gained `Order`, `Customer`, `Shipment`, `Refund` and related types,
  `load_orders()` (40, `#3001`-`#3040`), `load_customers()` (22) and `SAMPLE_NOW` (2026-12-22
  12:00 UTC: use it as "now" with the samples, never the clock). Cases, and the shipping, discount
  and tax rules the policies of step 2 must match, are in the shop-core README.
  Not done: seeding orders into the development store. It needs new app scopes for orders and
  customers (the user approves them in Shopify) and an OK to write to the store.
  `ShopifyClient` could not read orders at this step either.
- [x] Step 2: 10 documents in `projects/shop-agent/policies/` (id = file name), `policies.py`:
  `load_policies()`, `policy_prompt()` (documents plus citing rules, for the cached system
  prompt), `Citation`, `check_citations()` (whole consecutive sentences only, so a fragment
  cannot drop a "not" or an "unless"; it does not judge relevance). CLI `policies [ID]`.
  A test ties shipping fees and tax in the policies to the sample orders; the refund on `#3005`
  is now 159.43 because the policy refunds the item's tax.
- [x] Step 3: `tools.py` (`find_order`, `search_products`, `get_product`, `handoff_to_human`;
  strict schemas; `get_product` covers the planned `check_stock` and adds the product facts),
  `agent.py` (`Chat.send()`, `Limits`, one repair of a rejected answer, fixed replies on
  failure), `prompts.py` (`agent-v1`), `trace.py` (`logs/chat.jsonl`, emails masked),
  `dry_run.py`, CLI `chat [-m] [--model] [--effort] [--budget] [--dry-run]`. llm-core gained
  `LLMResponse.tool_calls`, `cache_messages` and scripted tool calls in `FakeLLM`; shop-core
  gained `OrderReader.get_order()`, implemented by `FakeShop` only. The answer is JSON (`reply`,
  `citations`) through `output_schema`, together with tools; thinking must stay on for that.
  Model turns go back unchanged and the system prompt is fixed per chat (thinking blocks and the
  cache depend on it). The shipping policy now sorts parcel and freight by price (USD 300),
  because the model could not tell what "large" meant.
  Live 2026-12-23, effort medium, read by hand, no failures seen: Sonnet 5.6 8 chats (USD 0.14),
  Haiku 5.5 8 chats (USD 0.011), about 10 times cheaper on the same five; one Haiku quote was rejected and
  repaired. This is a smoke test, not an accuracy figure. Default is Sonnet as agreed; step 4
  decides between them.
- [x] Step 4: `evaluate.py`, 38 conversations in `data/conversations.json` (19 dev, 19 test), CLI
  `eval [--split] [--id] [--repeat] [--workers] [--transcripts] [--rescore FILE]`; plain-code
  checks, no judge. Live 2026-12-23, effort medium, prompt `agent-v3`: Sonnet 5.6 dev 19/19, test
  57/57 (3 runs), USD 0.0057-0.0071 per conversation; Haiku 5.5 dev 57/57, test 53/57 (all four
  are needless handoffs), USD 0.0005. All eval runs cost USD 0.83. Default stays Sonnet. The prompt
  has never been tuned on the test split: keep it so, or write new test conversations.
  Found on dev: Haiku claimed a handoff it had not made, so `agent.py` now rejects such a reply
  (`says_passed_on` in the answer, plus an English pattern).
- [x] Step 5: `service.py` (chats in memory, 30 min idle, one message at a time), `store.py`
  (SQLite `data/chats.db`: log with masked emails, handoff queue), `api.py` (port 8002; `/chat` is
  public, `/handoffs`, `/chats`, `/low-stock`, `/usage` take `X-API-Key`), `notify.py`,
  `settings.py`, CLI `serve`. The session id is secret and differs from the logged chat id.
- [x] Step 6: `widget/` (React 19, esbuild, TypeScript; installed with the user's OK): one file
  `dist/widget.js` (72 KB gzipped, not in git), shadow DOM, chat kept in `sessionStorage`;
  `demo.html` is served at `/`. Checked in a browser with Sonnet: desktop, 375 px, reload, Escape,
  expired session. Not tried on the development store's theme (needs a public https address).
- [x] Step 7: `Dockerfile`, `compose.yaml`, `n8n/workflow.json` (id `wfShopAlerts01`; webhooks
  `handoff` and `check-stock`, schedule at 8:00). Checked 2026-12-23: dry run with n8n and a local
  stand-in for Telegram (both alerts arrived, wrong secret -> 401), queue kept after down and up,
  blank key -> clear message (llm-core now rejects ""), live chat in the container.
- [x] Step 8: README, screenshots, root README, site card and hero text, texts for item D and
  Contra service 3 in the profile kit (not published yet).
- [x] Orders in Shopify, code only: `ShopifyClient.get_order()` (query checked on Shopify's demo
  shop) and `shop_core.seed_orders`, tested against a mocked store.
- [ ] Run `seed_orders` on the development store: the user first adds the scopes and the protected
  customer data access listed in the shop-core README, then gives the OK. Start with `--limit 1`.

### Start here in a new session (state on 2026-12-23)

All three projects are built, pushed and published on Upwork and Contra. Nothing is half done. What is
left, in this order:

1. **Upwork account (the user only):** buy Connects, then verify identity; until then the profile
   is private. After that: saved searches and the first 3-5 proposals (plan, sections 4 and 5).
2. **shop-agent on the real development store:** worth doing before the first client of Contra
   service 3, because the assistant has only run on the sample store. The user starts it with
   "làm mục 3". Steps:
   a. In the Dev Dashboard the user adds the order and customer scopes and the protected customer
      data access to the app "Product Content" (list in `packages/shop-core/README.md`, "Sample
      orders"), releases the version and approves it in the store. Guide them page by page.
   b. With their OK to write to the store: `uv run python -m shop_core.seed_orders --dry-run`, then
      `--limit 1`, check that order, then all 40 (about 9 minutes).
   c. Ask the assistant about seeded orders:
      `uv run --env-file projects/workflow-automation/.env python -m shop_agent serve --shop shopify`
      (needs `SHOP_AGENT_API_KEY`; costs API money, so agree on a limit first; the 1.50 USD
      agreed for shop-agent had about 0.60 left).
   d. Update the "not tried with a real store" lines: shop-agent and shop-core READMEs, profile
      item D, this file.
3. **Optional, ask first:** real Telegram alerts; the widget on the store theme (needs a public
   https address); deploying `site/`; the GitHub repo description, which still says "LLM
   integration and workflow automation demos".

Open items:
- GitHub: public repo https://github.com/jenazu/ai-portfolio (account jenazu, gh CLI logged
  in). Commits use the noreply email 100978931+jenazu@users.noreply.github.com (set in this
  repo's git config); never commit with the personal email. Local branch
  `backup/before-email-rewrite` keeps the old history: never push it.
- The user's Anthropic key is set in `projects/workflow-automation/.env` and works. The root
  `.env` does not have it, so live product-content runs need
  `uv run --env-file projects/workflow-automation/.env python -m product_content ...`.
- Google Sheets and Telegram are tested with mocks only; the user has not configured them.
  Offer step-by-step setup (BotFather token and chat id; service-account JSON in `secrets/`
  and the sheet shared with its client_email) when they want a live test.
- Possible cost saving in workflow-automation: prompt caching with `cache_system=True`, as
  product-content does (about 2,600 input tokens per call, mostly the
  system prompt and schema; Haiku 5.5 caches prompts of 512+ tokens).
- Portfolio page `site/index.html` built 2026-12-20 (single static file, Hanken Grotesk,
  white/black/concrete with one yellow element, light and dark; SVG pipeline drawing;
  real eval and cost numbers with the self-written-samples caveat; checked at 375 px and
  1280 px). Display name "Tuan Nghia" (the user's choice). Contact links point to the real
  profiles (2026-12-20): Upwork https://www.upwork.com/freelancers/~012834037008b8fef0
  (private until the user verifies identity, which needs a Connects purchase) and Contra
  https://contra.com/tuan_pham_qt2hlm5e (live).
  Not deployed: GitHub Pages needs a remote repo and a Pages workflow, since Pages serves
  only `/` or `/docs` without one. All three project cards are up to date (2026-12-23).
- Freelance profiles (state 2026-12-23). Copy-paste texts, prices and account notes are in
  `../freelance-profiles/profile-kit.md`, outside the repo because it holds personal
  details: never copy it into the repo. Images for the profiles are in
  `../freelance-profiles/images/` (`pipeline.png`, `llm-core.png`, HTML sources beside them).
  - Contra: live. Four projects (items A to D) and three services: "AI Triage for Inbound
    Emails & Web Forms" (USD 600, 3 weeks), "LLM Feature Audit: Accuracy & Cost Report"
    (USD 250, 1 week) and "AI Support Assistant for Your Shopify Store" (USD 800, 4 weeks); rate band USD 25-50/hr (Contra's lowest band).
  - Upwork: profile created, rate USD 20/hr, "Less than 30 hrs/week", items A, C and D in
    the portfolio. Still private: Upwork requires buying Connects (Starter pack USD 15 for
    100) before identity verification. The user does the purchase, the ID check and the
    GitHub link; Claude never pays or enters credentials.
  - When both profiles are public, nothing on the site needs to change (links are final).
- product-content steps 1-8, with `packages/shop-core` and the `llm-core` changes, were
  committed and pushed on 2026-12-22 with the user's OK. Keep asking before each commit.
- Item C (product-content) was published on Upwork and Contra on 2026-12-22.
- shop-agent steps 1-8 were pushed on 2026-12-23 with the user's OK. Keep asking before each push.
- Item D was published on Upwork and Contra on 2026-12-23. Contra service 3 (USD 800,
  4 weeks) was published the same day. The user's overall freelance plan is
  `../freelance-profiles/freelance-plan.md`.
- Positioning changed 2026-12-21 to Shopify / e-commerce + AI automation (the user's
  decision after Upwork scans). New title, overview v2, skills list and job-search notes are
  in `../freelance-profiles/profile-kit.md`; entered on Upwork and Contra on
  2026-12-21 (the Upwork specialty is unchanged, optional).
- Optional, ask first: deploy `site/` to GitHub Pages (needs an Actions workflow); n8n
  editor screenshot for the workflow-automation README and the profiles.

Notes:
- Shopify (docs read 2026-12-22): custom apps are created in the Dev Dashboard, no longer in
  the store admin, and there is no static token to copy. The client credentials grant swaps
  client id + secret for a 24-hour token; app and store must be in the same organization.
  `productSet` deletes list items (variants, files, metafields) missing from its input, so a
  re-seed also wipes proposal metafields. `fileUpdate` fails until an image is processed.
  `productSet` rejects "" for SEO text already set (send null); `productUpdate` accepts both.
  Tags come back sorted alphabetically.
- `https://shopify.dev/admin-graphql-direct-proxy/2026-10` runs read-only queries on a demo
  shop without credentials: handy for checking a query or introspecting the schema.
- Shopify `refundCreate` needs `@idempotent(key: ...)` since 2026-07; `write_customers` for
  `orderCreate` with a customer is a guess (the docs do not say), the first live order will tell.
- Rate limit on the user's key: 80,000 output tokens per minute for Haiku 5.5. Run Haiku evals
  one after another, not in parallel, and set `ANTHROPIC_MAX_RETRIES=6` for long runs.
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
