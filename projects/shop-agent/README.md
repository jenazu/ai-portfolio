# Shopify store assistant

**In progress.** So far: the sample orders, the store policies and the check on quotes from
them. There is no assistant yet.

It will answer customers' questions about orders, stock and store policies from the store's own
data. The store is read-only to it; refunds, order changes and anything risky go to a person.

```
uv run python -m shop_agent orders          # the 40 sample orders
uv run python -m shop_agent orders 3028     # one in full
uv run python -m shop_agent policies        # the 10 store policies
uv run python -m shop_agent policies returns
```

Run them from the repo root. The orders and customers are invented; the cases they cover are
listed in [shop-core](../../packages/shop-core/README.md#sample-data).

## Policies

The [policies](policies) are short documents a merchant can edit: a `# Title` line, then plain
sentences and lists. The file name is the id. They all go into the system prompt, so no vector
database is needed.

The assistant has to quote the rule it relies on, and plain code compares the quote with the
document. Only whole sentences pass, because a fragment such as "The original shipping fee is
not refunded" can hide the "unless" that follows. The check proves that the store wrote the
sentence. It does not prove that the sentence answers the question; that is for the eval.
