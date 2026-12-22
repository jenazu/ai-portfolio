# llm-core

Shared LLM layer for the portfolio projects.

- `LLMClient`: one `complete()` call for every provider; subclasses implement `_call()`.
- `AnthropicClient`: Claude Messages API over `httpx`, with retries on 429/5xx/529.
- `FakeLLM`: scripted, offline replies for tests and key-less demos.
- Tools: pass `tools=[...]`, run `response.tool_calls`, and send `response.content` back
  unchanged with one `tool_result` per call. `cache_messages=True` caches a growing conversation.
- `PriceTable`: USD prices per model from [`pricing.toml`](src/llm_core/pricing.toml),
  including Haiku 5.5's higher rates for prompts over 100k tokens.
- `CostTracker`: running token/cost totals with an optional USD budget.

Every call logs a line to the `llm_core` logger:

```
llm_call tag=classify model=claude-haiku-5-5 input_tokens=812 output_tokens=96 cache_read_tokens=0 cache_write_tokens=0 cost_usd=0.000129 latency_ms=640
```

## Usage

```python
from llm_core import AnthropicClient, CostTracker

tracker = CostTracker(budget_usd=0.50)
llm = AnthropicClient(default_model="claude-haiku-5-5", tracker=tracker)
reply = llm.complete("Classify this email: ...", system="You are a triage assistant.")
print(reply.text, reply.cost_usd, tracker.cost_usd)
```

Configuration comes from environment variables or `.env` in the working directory:
`ANTHROPIC_API_KEY` (required), `ANTHROPIC_BASE_URL`, `ANTHROPIC_VERSION`,
`ANTHROPIC_TIMEOUT_S`, `ANTHROPIC_MAX_RETRIES`.

## Check a real key

```
uv run python -m llm_core.smoke
```
