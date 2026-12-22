# Shopify store assistant

**In progress.** The assistant works on the command line with the sample store. Still to come: a
measured eval, the API, the chat widget and Docker.

It answers customers' questions about orders, stock and store policies from the store's own data. The store is read-only to it; refunds, order changes and anything risky go to a person.

```
uv run python -m shop_agent chat --dry-run  # fake model that only shows tool results, no key
uv run python -m shop_agent chat            # needs ANTHROPIC_API_KEY
uv run python -m shop_agent chat -m "Where is order 3028? elena.vasquez@example.com"
uv run python -m shop_agent orders          # the 40 sample orders
uv run python -m shop_agent orders 3028     # one in full
uv run python -m shop_agent policies        # the 10 store policies
uv run python -m shop_agent policies returns
```

Run them from the repo root. The orders and customers are invented; the cases they cover are
listed in [shop-core](../../packages/shop-core/README.md#sample-data).

## What keeps it safe

These rules are in code, not only in the prompt:

| Risk | Rule |
|---|---|
| Reading someone else's order | `find_order` needs the number and the order's own email. A wrong email and an unknown number give the same answer, and three failed lookups switch it off for the chat. |
| Acting on the store | No tool can change, cancel or refund. `handoff_to_human` only leaves a request for the team, marked with whether the customer proved the order is theirs. |
| Invented rules | Quotes from the policies are checked word for word. A wrong one goes back to the model once; a second one is replaced with a fixed reply. |
| Runaway cost | Per chat: 30 messages, 20 tool calls and a USD budget (default 0.20, checked before each call). Per message: 6 model calls. |
| Bad store data | Supplier notes and old descriptions are never shown to the model. |

Every step goes to `logs/chat.jsonl`, with email addresses masked. The model can still misread a
tool result or state a rule without a quote; the eval has to measure how often.

## Policies

The [policies](policies) are short documents a merchant can edit: a `# Title` line, then plain
sentences and lists. The file name is the id. They all go into the system prompt, so no vector
database is needed.

The assistant has to quote the rule it relies on, and plain code compares the quote with the
document. Only whole sentences pass, because a fragment such as "The original shipping fee is
not refunded" can hide the "unless" that follows. The check proves that the store wrote the
sentence. It does not prove that the sentence answers the question; that is for the eval.
