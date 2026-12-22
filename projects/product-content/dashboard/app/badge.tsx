import type { ProposalState } from "../lib/api.ts";

const LABELS: Record<ProposalState, string> = {
  pending: "Ready to review",
  needs_input: "Needs data",
  applying: "Publishing",
  approved: "Approved",
  rejected: "Rejected",
  superseded: "Replaced",
};

export function ProposalBadge({ state, issues = 0 }: { state?: ProposalState; issues?: number }) {
  if (!state) return <span className="mute">Not written</span>;
  const problems = state === "pending" && issues > 0;
  return (
    <span className="badge" data-state={problems ? "problems" : state}>
      {problems ? "Problems found" : LABELS[state]}
    </span>
  );
}
