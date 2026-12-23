# Workflow automation: inbound email and web-form triage

An LLM reads every incoming email and website form, decides what it is and how urgent it
is, writes a short summary, pulls out the key facts, files it in a CRM (or Google Sheets),
and pings the team on Telegram when something needs attention now.

## The business problem

Harbor & Pine Interiors, a fictional furniture and office fit-out studio, gets a few dozen
messages a day through one shared inbox and a contact form: big office projects, small
custom orders, damaged deliveries, invoice disputes, job applications, spam. Someone has to
read all of them, decide who handles each one, and copy names, order numbers and budgets
into the CRM. Urgent messages, such as a chargeback threat or a delivery that arrived
broken, wait in the same queue as newsletters.

This project does that first pass automatically:

| Step | What happens |
|---|---|
| Classify | one of 8 categories: sales lead, support, billing, complaint, partnership, recruiting, spam, other |
| Prioritize | urgent / high / normal / low, by written business rules (for example, a lead with a budget of USD 10,000 or more is high) |
| Summarize | one or two sentences the team can read at a glance |
| Extract | contact name, company, phone, order or invoice number, product, amount, deadline, city |
| Route | a ticket and contact in the CRM; a row in Google Sheets; a Telegram alert for high and urgent |

All sample data is synthetic: the company, people and messages are made up.

## Architecture

```mermaid
flowchart LR
    form[Website form] --> n8n
    mail[Inbound email<br/>e.g. Mailgun route] --> n8n
    n8n[n8n workflow<br/>optional] -->|POST + secret| api
    other[Any other tool<br/>Zapier, Make, a script] -->|POST + secret| api

    subgraph app[Triage API: FastAPI]
        api[Webhooks<br/>/webhooks/email<br/>/webhooks/form] --> dedupe{Seen this<br/>message id?}
        dedupe -->|yes| dup[Return duplicate<br/>no LLM call]
        dedupe -->|no| triage[Triage<br/>Claude Haiku 5.5<br/>structured JSON output]
        triage --> rules[Business rules<br/>e.g. spam is low priority]
        rules --> crm[(SQLite CRM<br/>system of record)]
    end

    crm --> sheets[Google Sheets<br/>optional]
    crm --> tg[Telegram alert<br/>optional, high and urgent]
    crm --> console[Console log]
```

Design choices worth knowing:

- **Idempotent by message id.** Webhook senders retry. A message whose id is already in the
  CRM is answered as `duplicate` without calling the LLM, so retries cost nothing and never
  create a second ticket. The id comes from the payload, else the `Idempotency-Key`
  header, else a hash of the content.
- **The CRM is the system of record.** Google Sheets and Telegram are best-effort: if one is
  down, the message is still stored and the failure is reported in the response.
- **Validated output.** The model must answer in a JSON schema (structured outputs); the
  result is validated with Pydantic, and an invalid answer is sent back once to be fixed.
- **Cost control.** Every LLM call logs its tokens and USD cost. The API stops calling the
  model once it has spent `API_BUDGET_USD` (default USD 1.00) since it started.
- **Provider-agnostic.** The pipeline talks to an `LLMClient` interface
  ([`packages/llm-core`](../../packages/llm-core)); Anthropic is the default, and tests use
  a fake model, so they run offline with no key.

## Quickstart (5 minutes)

You need either Docker Desktop, or Python 3.12 with [uv](https://docs.astral.sh/uv/).
Without an Anthropic API key, add `DRY_RUN=1` to use a fake model that answers with the
sample labels; nothing leaves your machine.

### With Docker

```powershell
cd projects/workflow-automation
copy .env.example .env      # then set ANTHROPIC_API_KEY in .env (skip for a dry run)
docker compose up --build
```

Open <http://localhost:8000/docs> and try `POST /webhooks/form`. For a dry run, set
`DRY_RUN=1` in `.env`, or in PowerShell `$env:DRY_RUN=1` before `docker compose up`.

To see the whole loop in one command (it starts the API, posts six sample messages to its
webhooks, then posts the first one again):

```powershell
docker compose run --rm api demo --dry-run
```

To add n8n in front of the API (editor at <http://localhost:5678>; the workflow is imported
and published on start, and n8n asks you to create a local owner account on first visit):

```powershell
docker compose --profile n8n up --build
```

### With uv

From the repository root:

```powershell
uv sync
uv run python -m workflow_automation demo --dry-run
```

| Command | What it does |
|---|---|
| `uv run python -m workflow_automation serve [--dry-run]` | run the API on port 8000 |
| `uv run python -m workflow_automation demo [--dry-run]` | start the API, post samples to it, show the results |
| `uv run python -m workflow_automation process [--dry-run]` | run the 18 samples straight through the pipeline |
| `uv run python -m workflow_automation eval [--dry-run]` | score the model against the hand-written labels |
| `uv run pytest projects/workflow-automation packages/llm-core` | 96 tests, offline, no API key |

### Optional: Google Sheets and Telegram

Both are off until configured in `.env` (see [`.env.example`](.env.example)):

- **Telegram:** create a bot with @BotFather, then set `TELEGRAM_BOT_TOKEN` and
  `TELEGRAM_CHAT_ID`. By default only high and urgent messages are sent
  (`TELEGRAM_MIN_PRIORITY`).
- **Google Sheets:** create a service account, save its JSON key in `secrets/` (gitignored),
  share the sheet with the account's `client_email`, then set
  `GOOGLE_SERVICE_ACCOUNT_FILE` and `GOOGLE_SHEETS_SPREADSHEET_ID`.
- **Webhook secret:** set `WEBHOOK_SECRET` and every caller must send it in the
  `X-Webhook-Secret` header. The n8n workflow sends it automatically.

## Example

Request (an inbound email, as n8n or an email parser would post it):

```http
POST /webhooks/email
X-Webhook-Secret: ...
Content-Type: application/json

{
  "message_id": "em-001",
  "from_name": "Maya Fernandes",
  "from_email": "maya.fernandes@kestrel-analytics.example",
  "subject": "Office fit-out for our new space",
  "text": "Kestrel Analytics is moving into a new office on SE Water Ave in Portland and we need a full fit-out for 25 people ... Our budget is roughly $35,000-40,000 and we need everything installed by February 15, 2027 ... +1 503-555-0142"
}
```

Response from a live run with Claude Haiku 5.5 (through the n8n workflow, which adds the
`route` field):

```json
{
  "message_id": "em-001",
  "status": "processed",
  "category": "sales_lead",
  "priority": "high",
  "needs_reply": true,
  "summary": "Maya Fernandes of Kestrel Analytics wants a full office fit-out for 25 people in Portland (sit-stand desks, task chairs, two meeting rooms, lounge), budget about USD 35,000-40,000, installed by 2027-02-15. She asks for a proposal and a site visit next week.",
  "delivered": ["sqlite_crm", "console"],
  "failed": {},
  "cost_usd": 0.000399,
  "route": "escalate"
}
```

The CRM ticket also stores the extracted fields: contact name, company, phone, product,
amount (USD 40,000, the upper bound of the range), deadline (2027-02-15) and city.

Sending the same request again returns `"status": "duplicate"` and `"cost_usd": 0`.

Output of `demo` (live, 2026-12-20):

```
webhook         id       status     category     priority cost USD
/webhooks/email em-001   processed  sales_lead   high     0.00041
/webhooks/form  wf-002   processed  sales_lead   normal   0.00037
/webhooks/email em-003   processed  sales_lead   normal   0.00046
/webhooks/form  wf-004   processed  sales_lead   low      0.00035
/webhooks/email em-005   processed  support      high     0.00037
/webhooks/form  wf-006   processed  support      normal   0.00036
/webhooks/email em-001   duplicate  -            -        0.00000

7 requests answered, 0 failed. LLM calls: 6, spent $0.0023. The repeated id cost nothing.
```

![API docs at /docs](docs/api-docs.png)

## Accuracy

`eval` runs the 18 labeled samples in [`data/samples.json`](data/samples.json) (12 emails,
6 web forms, one in Spanish, every category covered) and compares the model with the
labels. Live run on 2026-12-20, Claude Haiku 5.5 at `effort=low`, prompt `triage-v2`:

| Metric | Result |
|---|---|
| Category | 18/18 |
| Priority (exact) | 18/18 |
| Needs a reply | 18/18 |
| Extracted fields | all correct |
| Average latency | 1.75 s per message |
| Total cost | USD 0.0069 (about USD 0.00038 per message) |

These samples were written for this project, and the prompt was tuned on them (`triage-v1`
missed one priority), so treat 100% as "works on the cases it was designed for", not as a
measured accuracy on real traffic. Before going live with a client, the next step is to
label 100-200 of their real messages and run the same `eval` on them.

## Estimated monthly API cost

Each message uses about 2,600 input tokens (mostly the fixed instructions and JSON schema)
and a few hundred output tokens. At Claude Haiku 5.5 prices (USD 0.10 per million input
tokens, USD 0.50 per million output tokens; [pricing](https://platform.claude.com/docs/en/about-claude/pricing),
checked 2026-12-20) that is about **USD 0.0004 per message**:

| Messages per month | Estimated LLM cost |
|---|---|
| 1,000 | about USD 0.40 |
| 10,000 | about USD 4 |
| 50,000 | about USD 20 |

Duplicates and webhook retries cost nothing. Prompt caching of the fixed instructions (not
enabled yet) would cut the input cost roughly in half at higher volumes. Hosting is extra:
the API runs in a 60 MB container and fits on the smallest VPS or container plan.

## Project layout

```
src/workflow_automation/
  schemas.py     message and triage-result models, categories and priority rules
  prompts.py     system prompt (versioned) and message rendering
  triage.py      LLM call with structured output, validation, one repair retry
  pipeline.py    dedupe -> triage -> CRM -> sheets and notifiers
  crm.py         SQLite CRM (contacts, tickets)
  sheets.py      Google Sheets sink (service account, httpx)
  notifiers.py   console and Telegram
  webhooks.py    webhook payloads and message ids
  api.py         FastAPI app
  evaluate.py    eval command
n8n/workflow.json  n8n workflow: form and email webhooks -> API -> escalation branch
data/samples.json  18 labeled synthetic messages
tests/             offline tests (fake model)
```
