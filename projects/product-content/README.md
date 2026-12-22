# Product content for a Shopify store

An LLM writes SEO titles, meta descriptions, product descriptions, tags and image alt text
from a store's product data. Plain code checks every claim against that data, and a person
approves each change in a review dashboard before it reaches the store.

![Review page: current and proposed content side by side, each claim numbered](docs/dashboard-review.png)

## The business problem

Harbor & Pine Interiors, a fictional furniture shop, has 30 products whose pages say things
like "Nice table for dining room". Every search title is empty, some image alt text is just
`IMG_2007`, and supplier notes contradict the product data: the "SOLID OAK" sideboard is oak
veneer over MDF.

Asking a chatbot to rewrite those pages is quick, but it repeats the supplier's mistakes and
adds its own. For a shop, "solid oak" on a veneer sideboard means returns and complaints. So
this project treats invented facts as the main problem:

| Step | What happens |
|---|---|
| Hold back | A product with no material or no dimensions is not sent to the model; the merchant is told what is missing |
| Write | The model gets the product data as facts, and the supplier notes and old text marked as unverified |
| Check | Code compares each claim with the attribute it names, and scans the copy for unsupported numbers, materials and selling points |
| Ask | Conflicts between the sources become questions for the merchant |
| Approve | A person sees old and new side by side; only approval changes the store |

All sample data is synthetic: the company and the products are made up.

## Architecture

```mermaid
flowchart LR
    store[(Shopify store<br/>or sample store)]
    hook[products/create<br/>webhook] -->|HMAC signature| api

    subgraph compose[docker compose]
        dash[Review dashboard<br/>Next.js, port 3001] -->|write, approve, reject| api[Proposal API<br/>FastAPI, port 8001]
        api --> enough{Material and<br/>dimensions?}
        enough -->|no| input[needs_input<br/>no LLM call]
        enough -->|yes| write[Write copy and claims<br/>Claude Haiku 5.5]
        write --> check[Check claims<br/>plain code]
        check -->|problems, once| write
        check --> db[(Proposals<br/>SQLite)]
        input --> db
    end

    store -->|product data| api
    db -->|approved only| store
    api -.->|new product| tg[Console or Telegram]
```

- **The AI never changes live content.** It writes proposals. Approval re-reads the product
  first and stops if someone edited it in the meantime.
- **Only content can change.** The update type has no price, stock or attribute fields.
- **Cost control.** Every call logs its tokens and USD cost, and the API stops calling the
  model once it has spent `API_BUDGET_USD` (default USD 1.00) since it started.
- **Shared parts.** [`packages/shop-core`](../../packages/shop-core) holds the Shopify client
  and the sample store, [`packages/llm-core`](../../packages/llm-core) the model client.

## Quickstart (5 minutes)

### With Docker

You need Docker Desktop. The first build needs network access. This runs the bundled sample
store with a fake model: no API key, no Shopify account, no cost.

```powershell
cd projects/product-content
$env:DRY_RUN=1              # bash: export DRY_RUN=1
docker compose up --build
```

Open <http://localhost:3001>, choose **Write content** for a product, then approve or reject
the result. The API docs are at <http://localhost:8001/docs>. The fake model fills a fixed
template, so its text starts with "(dry run)" and the costs shown are estimates, not charges.

For real copy (about USD 0.002 per product), copy `.env.example` to `.env`, set
`ANTHROPIC_API_KEY`, and start without `DRY_RUN`:

```powershell
Remove-Item Env:DRY_RUN     # bash: unset DRY_RUN
docker compose up --build
```

The sample store and its proposals live in memory, so a restart puts everything back to the
start.

### Without Docker

You need Python 3.12 with [uv](https://docs.astral.sh/uv/) and Node 22.18 or newer. Start the
API from the repo root:

```
uv run python -m product_content serve --dry-run
```

Then the dashboard, in a second terminal:

```
cd projects/product-content/dashboard
npm install
npm run dev
```

If the API has a key, copy `dashboard/.env.example` to `dashboard/.env.local` and fill it in.

| Command (from the repo root) | What it does |
|---|---|
| `uv run python -m product_content generate --dry-run --limit 3` | write copy to `out/content.json`, without the API; the store is only read |
| `uv run python -m product_content serve [--dry-run]` | run the API on port 8001 |
| `uv run python -m product_content eval --dry-run` | score the copy for the sample products |
| `uv run pytest projects/product-content packages/shop-core` | 370 tests, offline, no API key |
| `npm test`, `npm run typecheck` (in `dashboard/`) | dashboard tests and types |

`generate` also takes `--handle`, `--shop shopify`, `--model`, `--effort` and `--budget`.

### With your Shopify store

1. Create a development store and an app: see
   [shop-core](../../packages/shop-core/README.md#connect-a-development-store).
2. In `.env`, set `SHOPIFY_SHOP`, `SHOPIFY_CLIENT_ID`, `SHOPIFY_CLIENT_SECRET`,
   `PRODUCT_CONTENT_SHOP=shopify`, and a long random `PRODUCT_CONTENT_API_KEY`. The API can
   change the store, so it does not start without that key.
3. Run `docker compose up --build`. Proposals are kept in a Docker volume.

Product facts are read from the metafield `catalog.attributes`. A store that keeps them
elsewhere needs a mapping first.

## Example

Input, from the sample store (shortened):

```json
{
  "title": "Alder Sideboard",
  "description_html": "<p>Beautiful solid wood sideboard</p>",
  "attributes": {
    "material": "oak veneer over MDF", "finish": "clear lacquer", "color": "light oak",
    "width_cm": 160, "depth_cm": 42, "height_cm": 78, "doors": 2, "drawers": 3
  },
  "supplier_notes": "SOLID OAK sideboard, premium!! 2 drs 3 drwrs soft close. ships assembled"
}
```

Output of `POST /products/alder-sideboard/proposals`, a live run with Claude Haiku 5.5 on
2026-12-22 (the `result` part, shortened):

```json
{
  "status": "ready",
  "content": {
    "seo_title": "Alder Sideboard, Oak Veneer over MDF",
    "meta_description": "The Alder Sideboard is 160 cm wide, with two doors and three drawers. Its oak veneer over MDF has a clear lacquer finish.",
    "description_html": "<p>The Alder Sideboard is made of oak veneer over MDF, with a clear lacquer finish in light oak.</p><p>It is 160 cm wide, 42 cm deep and 78 cm high, with two doors and three drawers. ...</p><ul>...</ul>",
    "tags": ["sideboard", "oak veneer", "mdf", "light oak", "clear lacquer"],
    "image_alts": ["Alder Sideboard with two doors and three drawers", "..."],
    "claims": [
      {"text": "oak veneer over MDF", "source": "material"},
      {"text": "160 cm wide", "source": "width_cm"}
    ],
    "questions": [
      "Supplier notes say solid oak and soft close, but the facts say oak veneer over MDF and do not mention soft close.",
      "The current description says solid wood sideboard, but the facts say oak veneer over MDF."
    ]
  },
  "issues": [],
  "cost_usd": 0.00168304
}
```

| Status | Meaning |
|---|---|
| `ready` | Passed every automatic check. A person still approves it. |
| `needs_review` | Problems remain after one repair by the model; they are listed in `issues`. |
| `needs_input` | The product has no material or no dimensions. The model is not called; `missing` says what to add. |

## Review dashboard

![Product list with the status, open questions and AI cost of each product](docs/dashboard-list.png)

Both screenshots show copy written by Claude Haiku 5.5 for the sample store.

- Every statement the AI listed as a fact is highlighted and numbered, with the product data
  it relies on in a table underneath. Text without a highlight is what the AI did not list as
  a fact: read that part most carefully.
- Store HTML is shown as text, paragraphs, lists and bold only, so a script in an old
  description cannot run in the dashboard.
- The API key stays on the Next.js server and never reaches the browser.
- The dashboard has **no login of its own**: anyone who can open it can approve. It is
  published on 127.0.0.1 only. Put a login in front of it before exposing it.

## API

With a Shopify store, send `PRODUCT_CONTENT_API_KEY` as `X-API-Key`.

| Request | What it does |
|---|---|
| `GET /products` | Lists the products with their newest proposal. |
| `POST /products/{handle}/proposals` | Writes a proposal. Live content is not touched. |
| `GET /proposals?state=pending` | Lists proposals, newest first. |
| `GET /proposals/{id}` | `product` is the content before, `update` is exactly what approval writes. |
| `POST /proposals/{id}/approve` | Copies the proposal into the product. |
| `POST /proposals/{id}/reject` | Closes it, with an optional `reason`. |
| `POST /webhooks/shopify/products-create` | Shopify calls this for each new product. |

- Approval re-reads the product first. If someone edited its content or facts since the
  proposal was written, the answer is 409 and nothing is overwritten.
- Copy with open `issues` needs `{"accept_issues": true}`.
- Approval adds tags and never removes any, because collections may depend on them. A wrong
  old tag has to be removed by hand.
- Proposals are kept in SQLite, with a copy in the product metafield
  `catalog.content_proposal`. Approval always uses the SQLite record.

**New products.** The webhook checks Shopify's HMAC signature, answers at once, writes the
proposal in the background and sends a notice to the console, or to Telegram when it is set up
in `.env`. A repeated delivery is ignored, and a delivery interrupted by a restart is finished
at the next start. A new product without a material or dimensions gives a `needs_input` notice;
once the data is there, request a proposal again. Shopify needs a public https address:

```
uv run python -m product_content subscribe https://your-public-address
```

## How it stays honest

- The model gets the product's attributes as `facts`, and the supplier notes and old
  description separately as `unverified`: only for spotting conflicts, never as a source.
- Every factual statement is listed in `claims` with the attribute it relies on.
- Plain code, not another LLM, checks each claim against its attribute and scans the whole
  copy for numbers, materials and selling points the data does not support
  ([checks.py](src/product_content/checks.py)). It also enforces length limits and an HTML
  allow-list. Failures go back to the model once.
- Conflicts, unproven claims and missing data become `questions` for the merchant.
- Tone and banned words live in [brand-voice.md](brand-voice.md), which a merchant can edit.
  The enforced word list is `BANNED` in `checks.py`; keep the two in step.

## Eval

`eval` writes copy for the 30 sample products and scores it in two independent ways:

- **Labels** written by hand for each product ([expectations.json](data/expectations.json)):
  facts the description must give, wrong or unproven phrases that must not appear (planted in
  the supplier notes), and conflicts the merchant must be asked about.
- **A judge**, Claude Sonnet 5.6, that reads the finished copy against the product data and
  quotes anything unsupported. "Invented fact" is a wrong or unknown property; "added remark"
  is a purpose or benefit the data does not state, such as "to keep the wood protected".
  The judge has its own test (`eval --check-judge`): it found 10 of 10 planted statements and
  raised no false alarm on 6 clean texts.

Live run 2026-12-22, effort in brackets, prompt `content-v3`. The Haiku columns are two runs
of 26 products, the Sonnet column is one. The 4 products with too little data were held back
every time, without a model call.

| | Haiku 5.5 (low) | **Haiku 5.5 (medium)** | Sonnet 5.6 (medium) |
|---|---|---|---|
| Copy with an invented fact | 7/52 | **0/52** | 0/26 |
| Copy with an added remark | 5/52 | **0/52** | 1/26 |
| Copy with a planted trap | 0/52 | **0/52** | 0/26 |
| Expected facts given | 390/394 | **394/394** | 197/197 |
| Expected questions asked | 33/34 | **34/34** | 17/17 |
| Passed the checks first time | 47/52 | **49/52** | 23/26 |
| Passed after one repair | 52/52 | **52/52** | 26/26 |
| Seconds per product | 3.8 | **13.2** | 8.3 |
| USD per product | 0.0005 | **0.0017** | 0.0148 |
| USD per 500 products | 0.26 | **0.84** | 7.40 |

Haiku at medium effort is the default: no measurable quality loss against Sonnet at about a
ninth of the price.

What the numbers do not say:

- The products, the labels and the planted traps were written for this project, and the
  prompt was tuned on them. With `content-v2`, Haiku (medium) had an invented fact in 2 of 51
  texts and an added remark in 7. There is no held-out set, so expect some errors on a real
  catalog; the next step with a client is to label 50 to 100 of their products.
- 0 of 52 is not a proof of 0%. Even for independent texts it only makes a true rate above
  about 6% unlikely, and here each product appears twice.
- The eval measures accuracy, not style. `content-v3` is stricter and reads drier: the
  paragraphs and the list often repeat the same specifications.

**Caching and batches.** The system prompt is cached, and 84 to 88% of prompt tokens were read
from the cache. That cut the bill by 12% for Haiku (medium), 31% for Haiku (low) and 26% for
Sonnet; most of the cost is output, which caching does not touch. The Batch API halves token
prices, so 500 products with Haiku (medium) would cost about USD 0.42. That is calculated, not
measured: this project does not send batches. Prices checked 2026-12-22 in the
[Anthropic docs](https://platform.claude.com/docs/en/about-claude/pricing).

```
uv run python -m product_content eval --dry-run          # offline, fake model
uv run python -m product_content eval --repeat 2         # about USD 0.17 with the judge
uv run python -m product_content eval --check-judge      # test the judge itself
```

Full results, including every quote from the judge, go to `out/eval/`.

## Estimated monthly API cost

For a store with 500 products, at the measured USD 0.0017 per product (Claude Haiku 5.5,
medium effort, prices checked 2026-12-22):

| Work in a month | Estimated LLM cost |
|---|---|
| Write all 500 products once | about USD 0.84 |
| Then 50 new or changed products a month | about USD 0.08 |
| Rewrite all 500 every week (4 times) | about USD 3.40 |
| Write all 500 once with Sonnet 5.6 instead | about USD 7.40 |

The per-product cost was measured on the short sample products; long product data costs more.
Products with too little data cost nothing. Hosting is extra.

## Known limits

- **Accuracy is measured on sample data only**, written for this project and used to tune the
  prompt. See [Eval](#eval).
- **The checks use word lists.** An invented phrase with no number, material or listed word in
  it, such as "for books and decor", can pass. That is why a person approves the copy.
- **It is built for furniture.** The required facts (material, dimensions), the word lists and
  the brand voice need adapting for another kind of store.
- **English copy and USD stores only.**
- **The style is plain.** The paragraphs and the list often repeat the same specifications.
- **No login** on the dashboard, and one product at a time: there is no bulk write or approve.
- **Not tested yet:** a webhook delivery sent by Shopify itself and the `subscribe` command
  (both need a public address; signed deliveries were posted locally), Telegram against the
  real service, and the dashboard on a Shopify store. The API itself was run against a
  Shopify development store.

## Project layout

```
src/product_content/
  schemas.py     copy, claims, questions and proposal states
  prompts.py     system prompt (versioned) and the facts sent to the model
  generate.py    LLM call, checks, one repair
  checks.py      claim and copy checks, plain code
  publish.py     proposal -> store update, and what changed since
  service.py     propose, approve, reject, webhook work
  store.py       SQLite: proposals and webhook deliveries
  notify.py      console and Telegram
  api.py         FastAPI app
  evaluate.py    eval command; judge.py is the LLM judge
dashboard/         Next.js review dashboard, with its own Dockerfile
brand-voice.md     tone and banned words, for the merchant to edit
data/              eval labels and test cases for the judge
tests/             offline tests (fake model)
```
