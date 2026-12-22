"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";

import { ApiError, api, attempt, type Proposal } from "../lib/api.ts";

/** The message to show when an action failed, or null. */
export type ActionResult = string | null;

export async function propose(handle: string): Promise<ActionResult> {
  const proposal = await attempt(
    api<Proposal>(`/products/${encodeURIComponent(handle)}/proposals`, {}),
  );
  if (proposal instanceof ApiError) return proposal.message;
  revalidatePath("/", "layout");
  redirect(`/proposals/${proposal.id}`);
}

export async function approve(id: number, _: ActionResult, form: FormData): Promise<ActionResult> {
  return decide(id, "approve", { accept_issues: form.get("accept_issues") === "on" });
}

export async function reject(id: number, _: ActionResult, form: FormData): Promise<ActionResult> {
  return decide(id, "reject", { reason: String(form.get("reason") ?? "").trim() || null });
}

async function decide(id: number, verb: string, body: object): Promise<ActionResult> {
  // Server actions can be called with any arguments, so the id must not shape the URL.
  if (!Number.isSafeInteger(id)) return "Unknown proposal";
  const result = await attempt(api<Proposal>(`/proposals/${id}/${verb}`, body));
  revalidatePath("/", "layout");
  return result instanceof ApiError ? result.message : null;
}
