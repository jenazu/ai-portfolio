/** Server-side client for the proposal API. The types mirror `src/product_content/api.py`. */

export type ProposalState =
  | "pending"
  | "needs_input"
  | "applying"
  | "approved"
  | "rejected"
  | "superseded";

export type ProposalSummary = {
  id: number;
  state: ProposalState;
  issues: number;
  questions: number;
  missing: string[];
  cost_usd: number;
};

export type ProductRow = {
  id: string;
  handle: string;
  title: string;
  product_type: string;
  proposal: ProposalSummary | null;
};

export type FactValue = string | number | boolean | string[];

export type Product = {
  handle: string;
  title: string;
  product_type: string;
  description_html: string;
  seo: { title: string; description: string };
  tags: string[];
  variants: { title: string }[];
  images: { id: string; alt: string }[];
  attributes: Record<string, FactValue>;
};

export type Claim = { text: string; source: string };

export type Proposal = {
  id: number;
  state: ProposalState;
  product: Product;
  result: {
    content: { claims: Claim[]; questions: string[] } | null;
    issues: { field: string; message: string }[];
    missing: string[];
    model: string | null;
    cost_usd: number;
    attempts: number;
  };
  update: {
    description_html: string;
    seo: { title: string; description: string };
    tags: string[];
    image_alts: Record<string, string>;
  } | null;
  created_at: string;
  decided_at: string | null;
  reason: string | null;
};

export type Health = { spent_usd: number | null; budget_usd: number | null };

export class ApiError extends Error {
  status: number;

  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

export async function api<T>(path: string, post?: object): Promise<T> {
  const base = process.env.API_URL || "http://127.0.0.1:8001";
  let response: Response;
  try {
    response = await fetch(base + path, {
      method: post ? "POST" : "GET",
      headers: {
        "Content-Type": "application/json",
        "X-API-Key": process.env.PRODUCT_CONTENT_API_KEY ?? "",
      },
      body: post && JSON.stringify(post),
      cache: "no-store",
    });
  } catch {
    throw new ApiError(`The proposal API does not answer at ${base}. Is it running?`, 0);
  }
  const body = await response.json().catch(() => null);
  if (!response.ok) {
    const detail = body?.detail;
    throw new ApiError(
      typeof detail === "string" ? detail : `The API answered ${response.status}`,
      response.status,
    );
  }
  return body as T;
}

/** The value, or the error to show in its place. */
export async function attempt<T>(work: Promise<T>): Promise<T | ApiError> {
  try {
    return await work;
  } catch (error) {
    if (error instanceof ApiError) return error;
    throw error;
  }
}
