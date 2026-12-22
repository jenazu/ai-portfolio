import Link from "next/link";

import { ApiError, api, attempt, type Health, type ProductRow } from "../lib/api.ts";
import { count, FILTERS, type Filter, group, toFilter, usd } from "../lib/view.ts";
import { ActionForm } from "./action-form.tsx";
import { propose } from "./actions.ts";
import { ProposalBadge } from "./badge.tsx";

export default async function ProductsPage({ searchParams }: PageProps<"/">) {
  const filter = toFilter((await searchParams).show);
  const [rows, health] = await Promise.all([
    attempt(api<ProductRow[]>("/products")),
    attempt(api<Health>("/health")),
  ]);
  if (rows instanceof ApiError) {
    return (
      <p className="error" role="alert">
        {rows.message}
      </p>
    );
  }

  const size = (key: Filter) =>
    key === "all" ? rows.length : rows.filter((row) => group(row.proposal) === key).length;
  const shown = rows.filter((row) => filter === "all" || group(row.proposal) === filter);
  const waiting = size("review");

  return (
    <>
      <h1>{waiting ? `${count(waiting, "product")} to review` : "Nothing to review"}</h1>
      <nav aria-label="Filter products">
        {(Object.keys(FILTERS) as Filter[]).map((key) => (
          <Link
            key={key}
            href={key === "all" ? "/" : `/?show=${key}`}
            aria-current={key === filter ? "page" : undefined}
          >
            {FILTERS[key]} <span>{size(key)}</span>
          </Link>
        ))}
      </nav>

      {shown.length === 0 ? (
        <p className="empty">No products here.</p>
      ) : (
        <table>
          <thead>
            <tr>
              <th>Product</th>
              <th>Status</th>
              <th>Notes</th>
              <th className="num">AI cost</th>
              <th>
                <span className="sr">Action</span>
              </th>
            </tr>
          </thead>
          <tbody>
            {shown.map((row) => (
              <Row key={row.id} row={row} />
            ))}
          </tbody>
        </table>
      )}

      {!(health instanceof ApiError) && health.spent_usd !== null && (
        <p className="mute foot">
          AI spend since the API started: {usd(health.spent_usd)}
          {health.budget_usd !== null && ` of a ${usd(health.budget_usd)} limit`}
        </p>
      )}
    </>
  );
}

function Row({ row }: { row: ProductRow }) {
  const { proposal } = row;
  const notes = proposal
    ? [
        proposal.missing.length > 0 && `Missing: ${proposal.missing.join(", ")}`,
        proposal.issues > 0 && count(proposal.issues, "problem"),
        proposal.questions > 0 && `${count(proposal.questions, "question")} for you`,
      ].filter(Boolean)
    : [];
  return (
    <tr>
      <td>
        {proposal ? (
          <Link href={`/proposals/${proposal.id}`}>{row.title}</Link>
        ) : (
          <strong>{row.title}</strong>
        )}
        <span className="mute">{row.product_type}</span>
      </td>
      <td>
        <ProposalBadge state={proposal?.state} issues={proposal?.issues} />
      </td>
      <td>{notes.join(". ")}</td>
      <td className="num">{proposal ? usd(proposal.cost_usd) : ""}</td>
      <td className="do">
        {proposal?.state === "pending" ? (
          <Link className="button" href={`/proposals/${proposal.id}`}>
            Review<span className="sr"> {row.title}</span>
          </Link>
        ) : (
          <ActionForm
            action={propose.bind(null, row.handle)}
            label={proposal ? "Write again" : "Write content"}
            busyLabel="Writing…"
            about={`for ${row.title}`}
          />
        )}
      </td>
    </tr>
  );
}
