/** Words and numbers shown on more than one page. */

import type { FactValue, Product, ProductRow, ProposalSummary } from "./api.ts";

export const FILTERS = {
  all: "All",
  review: "To review",
  data: "Needs data",
  approved: "Approved",
  rejected: "Rejected",
  none: "Not written",
} as const;

export type Filter = keyof typeof FILTERS;

export function group(proposal: ProposalSummary | null): Exclude<Filter, "all"> {
  switch (proposal?.state) {
    case undefined:
      return "none";
    case "needs_input":
      return "data";
    case "approved":
    case "rejected":
      return proposal!.state as "approved" | "rejected";
    default:
      return "review";
  }
}

export function toFilter(value: unknown): Filter {
  return typeof value === "string" && Object.hasOwn(FILTERS, value) ? (value as Filter) : "all";
}

export function nextToReview(rows: ProductRow[], currentId: number): ProductRow | undefined {
  return rows.find((row) => row.proposal?.state === "pending" && row.proposal.id !== currentId);
}

export const usd = (amount: number) => `$${amount.toFixed(4)}`;

export const count = (n: number, noun: string) => `${n} ${noun}${n === 1 ? "" : "s"}`;

/** What a claim may point to, as in `product_facts` in `prompts.py`. */
export function productFacts(product: Product): Record<string, FactValue> {
  return {
    title: product.title,
    product_type: product.product_type,
    ...(product.variants.length > 1 && { options: product.variants.map((v) => v.title) }),
    ...product.attributes,
  };
}

export function showFact(value: FactValue | undefined): string {
  if (value === undefined) return "not in the product data";
  if (typeof value === "boolean") return value ? "yes" : "no";
  return Array.isArray(value) ? value.join(", ") : String(value);
}
