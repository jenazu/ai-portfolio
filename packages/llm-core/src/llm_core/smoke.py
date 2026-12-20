"""One real call to check the API key and cost logging: `uv run python -m llm_core.smoke`."""

import logging
import sys

from . import AnthropicClient, CostTracker, LLMError


def main() -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    tracker = CostTracker()
    try:
        client = AnthropicClient(tracker=tracker)
        reply = client.complete("Reply with exactly: pong", max_tokens=16, tag="smoke")
    except LLMError as exc:
        print(f"FAILED: {exc}", file=sys.stderr)
        return 1
    print(f"reply={reply.text!r} model={reply.model} cost_usd={tracker.cost_usd:.6f}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
