# AI Portfolio

Three small, production-style demos of LLM integration, workflow automation and backend
engineering. Each project runs locally in minutes, uses only synthetic sample data, and logs
token usage and API cost for every LLM call.

| Project | Business problem | Status |
|---|---|---|
| [workflow-automation](projects/workflow-automation) | Triage incoming emails and forms: classify, summarize and extract key fields, write them to a CRM or Google Sheets, and notify the team on Telegram. FastAPI webhooks, n8n, Docker. 18/18 on its labeled samples at about USD 0.0004 per message. | Done |
| product-content | Write SEO titles, descriptions, tags and image alt text for a Shopify store in its brand voice, check every claim against the product data, and let a person approve each change in a review dashboard before it reaches the store. | Planned |
| shop-agent | An assistant for a Shopify store: answers order, stock and policy questions from the store's own data with hard limits on tool calls and cost, hands risky requests to a human, and drafts product descriptions checked against product data. | Planned |

## Shared foundation

`packages/llm-core` is a small library used by all three projects:

- a provider-agnostic `LLMClient` interface (Anthropic by default),
- per-call token and USD cost tracking, written to the logs,
- a `FakeLLM` so the test suites run offline, with no API key.

## Tech stack

Python 3.12 · uv · FastAPI · Pydantic · pytest · Docker Compose · n8n · Claude (Anthropic API)

## Repository layout

```
packages/llm-core/        shared LLM client and cost tracking
site/index.html           one-page portfolio (static, no build step)
projects/<name>/          each project is self-contained: own README, .env.example, tests, compose file
```
