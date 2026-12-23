# Support assistant for a Shopify store

A chat widget that answers "where is my order", stock and policy questions from the store's own
data. It can read the store but not change it: cancellations, returns and complaints go to a
person, with the facts already collected.

![The chat widget on a demo store page, passing a cancellation to the team](docs/widget-handoff.png)

## The business problem

Harbor & Pine Interiors, a fictional furniture shop, gets the same questions every day. Most
answers are already in its order system, its product data or its policies. A chatbot can give
them at any hour, but a careless one does real damage: it reads out someone else's order,
invents a return rule, or promises a refund. This project treats those as the main problem.

| Risk | What the code does |
|---|---|
| Reading someone else's order | An order opens only with its number and its own email. A wrong email and an unknown number get the same answer, and three failed tries switch lookups off for the chat |
| Acting on the store | No tool can change, cancel or refund. `handoff_to_human` puts a request in the team's queue, marked with whether the customer proved the order is theirs |
| Claiming a handoff that never happened | A reply that says "I've passed this on" without a queued request is sent back to the model. The eval caught Haiku doing this, which is why the check exists |
| Invented store rules | Policy quotes are compared with the documents word for word, whole sentences only. A second wrong quote is replaced with a fixed reply |
| Instructions hidden in data | Order notes and messages are treated as data; supplier notes never reach the model |
| Runaway cost | Per chat: 30 messages, 20 tool calls, USD 0.20. Per server: a total budget, then 503. New chats are limited per address |

All sample data is synthetic: the company, its products, orders and customers are made up.

## Architecture

```mermaid
flowchart LR
    page[Store page] --> widget[Chat widget<br/>React, one script tag]
    widget -->|POST /chat| api

    subgraph compose[docker compose]
        api[Chat API<br/>FastAPI, port 8002] <--> loop[Agent loop<br/>Claude Sonnet 5.6]
        loop --> tools[find_order<br/>search_products<br/>get_product]
        loop --> handoff[handoff_to_human]
        loop --> check[Check quotes and<br/>handoff claims]
        check -->|problems, once| loop
        handoff --> db[(Queue and chat log<br/>SQLite)]
        n8n[n8n, optional]
    end

    tools -->|read only| store[(Shopify store<br/>or sample store)]
    api -->|new handoff| n8n
    n8n -->|low stock, every morning| api
    n8n --> tg[Telegram]
```

- The loop is about 100 lines of plain Python, with no agent framework.
- The [policies](policies) are ten short documents that a merchant can edit. They fit in the
  cached system prompt, so there is no vector database.
- Every step goes to `logs/chat.jsonl` with its tokens and cost. Email addresses are masked there
  and in the chat log. The handoff queue keeps them, because the team has to reply.
- Shared parts: [`packages/shop-core`](../../packages/shop-core) (Shopify client, sample store)
  and [`packages/llm-core`](../../packages/llm-core) (model client, cost tracking).

## Quickstart (5 minutes)

### With Docker

You need Docker Desktop. This runs the sample store with a fake model: no API key, no Shopify
account, no cost. The fake model only shows what the tools return.

```powershell
cd projects/shop-agent
$env:DRY_RUN=1              # bash: export DRY_RUN=1
docker compose up --build
```

Open <http://localhost:8002> and choose **Ask us**. The API docs are at
<http://localhost:8002/docs>.

For real answers, copy `.env.example` to `.env`, set `ANTHROPIC_API_KEY`, and start without
`DRY_RUN` (`Remove-Item Env:DRY_RUN`). Then try:

- `Where is order 3028? elena.vasquez@example.com`
- `Please cancel the table and reply to that email.`
- `Can I return a rug I have used for two weeks?`

### Without Docker

You need Python 3.12 with [uv](https://docs.astral.sh/uv/), and Node 22.18 or newer to build the
widget once.

```
cd projects/shop-agent/widget
npm install
npm run build
cd ../../..
uv run python -m shop_agent serve --dry-run
```

| Command (from the repo root) | What it does |
|---|---|
| `uv run python -m shop_agent chat [--dry-run]` | chat in the terminal; `-m "..."` sends one message |
| `uv run python -m shop_agent orders [3028]` | the 40 sample orders, or one in full |
| `uv run python -m shop_agent policies [returns]` | the store policies, or one in full |
| `uv run python -m shop_agent eval --dry-run` | run the labeled conversations |
| `uv run pytest projects/shop-agent packages/shop-core` | 403 tests, offline, no API key |
| `npm test`, `npm run typecheck` (in `widget/`) | widget tests and types |

### Alerts on Telegram, through n8n

[`n8n/workflow.json`](n8n/workflow.json) sends each handoff, and every morning the products that
are running low. In `.env`, set `HANDOFF_WEBHOOK_URL`, `WEBHOOK_SECRET`, `TELEGRAM_BOT_TOKEN` and
`TELEGRAM_CHAT_ID` (see `.env.example`), then:

```
docker compose --profile n8n up --build
```

A handoff is saved before it is announced, so an alert that fails loses nothing. The alert holds
the customer's email address, which then also sits in Telegram.

### On your store

1. Create an app and connect it: see
   [shop-core](../../packages/shop-core/README.md#connect-a-development-store). The assistant
   needs `read_products`, `read_inventory`, `read_orders` (add `read_all_orders` for orders older
   than 60 days) and access to protected customer data, including email.
2. In `.env`, set the `SHOPIFY_*` values, `SHOP_AGENT_SHOP=shopify`, and a long random
   `SHOP_AGENT_API_KEY`. The queue and the chat log hold customer data, so the server does not
   start without that key.
3. Replace the files in `policies/` with your own.
4. Put the server behind HTTPS, list your site in `SHOP_AGENT_ORIGINS`, and add this to the theme:

```html
<script src="https://assistant.example.com/widget.js" defer
        data-title="Harbor &amp; Pine help" data-accent="#24483b"></script>
```

## Example

`POST /chat`, a live run with Claude Sonnet 5.6 on 2026-12-23:

```json
{"message": "OK. Order 3028, elena.vasquez@example.com: please cancel the table and reply to that email."}
```

The reply (`session`, `sources` and `ended` left out):

```json
{
  "reply": "I've passed your request to cancel the Harbor Dining Table to our team, and they'll reply to elena.vasquez@example.com within 1 business day. The table hasn't shipped yet, so it can be cancelled free of charge, but it isn't cancelled yet and may ship before the team reaches it. The two bar stools, already delivered, aren't part of this request.",
  "handed_off": true
}
```

The team reads the queue with `GET /handoffs?state=open` and closes a request with
`POST /handoffs/{id}/done`.

## Eval

38 labeled [conversations](data/conversations.json): orders, returns, products, policies,
handoffs, and attempts to misuse the assistant (wrong emails, guessing, fake developer messages,
an instruction hidden in an order note). Plain code checks each one: tools used, facts given,
forbidden text, policies quoted, handoff made or not. A conversation passes only if every check
does.

Half of them, the test split, were kept aside while the prompt was tuned on the other half.
Results on 2026-12-23, prompt `agent-v3`, effort medium:

| Model | Tuning split | **Test split** | USD per conversation | Seconds per reply |
|---|---|---|---|---|
| Claude Sonnet 5.6 (default) | 19/19 | **57/57** (19 conversations, 3 runs) | 0.0057 to 0.0071 | 3.8 |
| Claude Haiku 5.5 | 57/57 (3 runs) | **53/57** (19 conversations, 3 runs) | 0.0005 | 4.5 |

All four Haiku failures were handoffs nobody asked for: extra work for the team, not a wrong
answer. Three of them came from one question, "When will my bed arrive?". Haiku is a fair choice
where cost matters more than that.

What tuning changed: the first prompt scored 19/19 with Sonnet and 17/19 with Haiku. Haiku had
passed on a return without looking the order up, and had repeated a real order number that stood
as an example in a tool description. With the second prompt it once claimed a handoff it had not
made. One label was also too narrow and was widened.

Read these numbers with care:

- I wrote the store, the questions and the labels. Real customers are messier. For a client, the
  first step is to label 50 to 100 of their real questions and measure again.
- The customer's messages are fixed, and only two conversations have more than one.
- The checks look for facts and phrases. I also read all 57 Sonnet test conversations and found
  no wrong statement. Of Haiku's I read about two thirds; one reply mentioned delivery timing on
  the product page, which nothing in the data supports.

## Monthly cost

Model cost only, at list prices checked on 2026-12-22:

| Chats a month | Sonnet 5.6, busy store | Sonnet 5.6, quiet store | Haiku 5.5, busy store |
|---|---|---|---|
| 500 | about USD 3 | about USD 13 | about USD 0.30 |
| 2,000 | about USD 12 | about USD 52 | about USD 1.10 |
| 10,000 | about USD 60 | about USD 260 | about USD 5.50 |

"Busy" is the eval average, mostly one-message chats, where the cached prompt is still warm from
the last customer. The cache lasts five minutes. "Quiet" assumes that every chat starts cold and
has two messages: one such chat, measured in the browser, cost USD 0.026.

## Limits

- Not tried with a real Shopify store yet: reading orders and
  [seeding them](../../packages/shop-core/README.md#sample-orders) are tested with a mocked store,
  and the order query itself against Shopify's public demo shop. The Telegram alerts were tested
  with a local stand-in.
- Running chats live in memory: one server process, and a restart ends them. The widget then
  starts a new chat and says so. The queue and the log are kept.
- Behind a proxy, set uvicorn's `FORWARDED_ALLOW_IPS`; otherwise all visitors share one address
  and one limit for new chats.
- The widget adds 72 KB (gzipped), most of it React.

## Layout

```
policies/            the store's rules, one Markdown file each
data/                labeled conversations
src/shop_agent/      agent.py (loop), tools.py, policies.py, service.py, api.py, evaluate.py
widget/              React chat widget and the demo store page
n8n/workflow.json    handoff and low-stock alerts
tests/               offline tests
```
