import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import type { ReactNode } from "react";

import { ApiError, api, attempt, type Claim, type ProductRow, type Proposal } from "../../../lib/api.ts";
import { type Block, claimPattern, decode, markClaims, parseHtml, type Run } from "../../../lib/copy.ts";
import { count, nextToReview, productFacts, showFact, usd } from "../../../lib/view.ts";
import { ActionForm } from "../../action-form.tsx";
import { approve, propose, reject } from "../../actions.ts";
import { ProposalBadge } from "../../badge.tsx";

export const metadata: Metadata = { title: "Review" };

export default async function ProposalPage({ params }: PageProps<"/proposals/[id]">) {
  const { id } = await params;
  if (!/^\d{1,15}$/.test(id)) notFound();
  const proposal = await attempt(api<Proposal>(`/proposals/${id}`));
  if (proposal instanceof ApiError) {
    if (proposal.status === 404) notFound();
    return (
      <p className="error" role="alert">
        {proposal.message}
      </p>
    );
  }

  const { product, result, update, state } = proposal;
  const claims = result.content?.claims ?? [];
  const questions = result.content?.questions ?? [];
  return (
    <>
      <p>
        <Link href="/">All products</Link>
      </p>
      <h1>{product.title}</h1>
      <p className="meta">
        <ProposalBadge state={state} issues={result.issues.length} />
        <span className="mute">
          {result.model
            ? `Written by ${result.model} for ${usd(result.cost_usd)}${result.attempts > 1 ? ", with one repair" : ""}`
            : "The AI was not called, so this cost nothing"}
        </span>
      </p>

      {result.missing.length > 0 && (
        <Notice title={`Missing from the product data: ${result.missing.join(", ")}`}>
          <p>Without this the copy would have to guess. Add it to the product, then write again.</p>
        </Notice>
      )}
      {result.issues.length > 0 && (
        <Notice title={`The automatic checks found ${count(result.issues.length, "problem")}`}>
          <ul>
            {result.issues.map((issue, i) => (
              <li key={i}>
                {issue.field}: {issue.message}
              </li>
            ))}
          </ul>
        </Notice>
      )}
      {questions.length > 0 && (
        <Notice title={count(questions.length, "question") + " for you"}>
          <ul>
            {questions.map((question, i) => (
              <li key={i}>{question}</li>
            ))}
          </ul>
        </Notice>
      )}

      {update && <Comparison proposal={proposal} update={update} claims={claims} />}
      {claims.length > 0 && <Evidence proposal={proposal} claims={claims} />}
      <Decision proposal={proposal} />
    </>
  );
}

function Notice({ title, children }: { title: string; children: ReactNode }) {
  return (
    <section className="notice">
      <h2>{title}</h2>
      {children}
    </section>
  );
}

function Comparison({
  proposal: { product, state },
  update,
  claims,
}: {
  proposal: Proposal;
  update: NonNullable<Proposal["update"]>;
  claims: Claim[];
}) {
  const old = new Set(product.tags);
  const marked = (text: string) => <Marked runs={[{ text, strong: false }]} claims={claims} />;
  const line = (text: string) => <p>{marked(text)}</p>;
  const rows: [string, ReactNode, ReactNode][] = [
    ["Search title", product.seo.title, line(update.seo.title)],
    ["Search description", product.seo.description, line(update.seo.description)],
    [
      "Product description",
      product.description_html && <Blocks blocks={parseHtml(product.description_html)} claims={[]} />,
      <Blocks key="new" blocks={parseHtml(update.description_html)} claims={claims} />,
    ],
    [
      "Tags",
      product.tags.join(", "),
      <ul key="new" className="tags">
        {update.tags.map((tag) => (
          <li key={tag}>
            {old.has(tag) ? tag : marked(tag)}
            {old.has(tag) && <span className="mute"> (kept)</span>}
          </li>
        ))}
      </ul>,
    ],
    ...product.images.map((image, i): [string, ReactNode, ReactNode] => [
      `Image ${i + 1} alt text`,
      image.alt,
      line(update.image_alts[image.id] ?? image.alt),
    ]),
  ];
  return (
    <section aria-label="Current and proposed content" className="compare">
      <div className="heads" aria-hidden="true">
        <span />
        <b>{state === "approved" ? "Before" : "In the store"}</b>
        <b>Proposed</b>
      </div>
      {rows.map(([label, before, after]) => (
        <div className="field" key={label}>
          <h2>{label}</h2>
          <div data-side={state === "approved" ? "Before" : "In the store"}>
            {before || <span className="mute">Empty</span>}
          </div>
          <div data-side="Proposed">{after}</div>
        </div>
      ))}
    </section>
  );
}

function Blocks({ blocks, claims }: { blocks: Block[]; claims: Claim[] }) {
  const out: ReactNode[] = [];
  for (let i = 0; i < blocks.length; i++) {
    const block = blocks[i]!;
    if (block.kind === "p") {
      out.push(
        <p key={i}>
          <Marked runs={block.runs} claims={claims} />
        </p>,
      );
      continue;
    }
    const start = i;
    while (blocks[i + 1]?.kind === "li") i++;
    out.push(
      <ul key={start}>
        {blocks.slice(start, i + 1).map((item, n) => (
          <li key={n}>
            <Marked runs={item.runs} claims={claims} />
          </li>
        ))}
      </ul>,
    );
  }
  return out;
}

function Marked({ runs, claims }: { runs: Run[]; claims: Claim[] }) {
  const pieces = markClaims(runs, claims);
  return pieces.map((piece, i) => {
    const text = piece.strong ? <strong>{piece.text}</strong> : piece.text;
    if (piece.claim === null) return <span key={i}>{text}</span>;
    const last = pieces[i + 1]?.claim !== piece.claim;
    return (
      <mark key={i}>
        {text}
        {last && <sup>{piece.claim + 1}</sup>}
      </mark>
    );
  });
}

function Evidence({ proposal: { product, update }, claims }: { proposal: Proposal; claims: Claim[] }) {
  const facts = productFacts(product);
  const copy = update
    ? [
        update.seo.title,
        update.seo.description,
        ...parseHtml(update.description_html).map((b) => b.runs.map((run) => run.text).join("")),
        ...update.tags,
        ...Object.values(update.image_alts),
      ]
    : [];
  const quoted = (claim: Claim) => {
    const pattern = claimPattern(claim.text);
    return pattern !== null && copy.some((text) => text.search(pattern) >= 0);
  };
  return (
    <section>
      <h2>What each highlighted statement is based on</h2>
      <table className="evidence">
        <thead>
          <tr>
            <th className="num">No.</th>
            <th>In the copy</th>
            <th>Product data</th>
          </tr>
        </thead>
        <tbody>
          {claims.map((claim, i) => (
            <tr key={i}>
              <td className="num">{i + 1}</td>
              <td>
                {decode(claim.text)}
                {!quoted(claim) && <span className="mute">These exact words are not in the copy</span>}
              </td>
              <td>
                {claim.source.replaceAll("_", " ")}: <strong>{showFact(facts[claim.source])}</strong>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  );
}

async function Decision({ proposal: { id, state, product, result, decided_at, reason } }: { proposal: Proposal }) {
  const rows = await attempt(api<ProductRow[]>("/products"));
  const next = rows instanceof ApiError ? undefined : nextToReview(rows, id);
  const newer =
    state === "superseded" && !(rows instanceof ApiError)
      ? rows.find((row) => row.handle === product.handle)?.proposal
      : undefined;
  const again = (
    <ActionForm action={propose.bind(null, product.handle)} label="Write again" busyLabel="Writing…" />
  );
  const problems = result.issues.length;
  return (
    <section className="decision" aria-label="Decision">
      {state === "pending" && (
        <>
          <ActionForm
            primary
            action={approve.bind(null, id)}
            label="Approve and publish"
            busyLabel="Publishing…"
          >
            {problems > 0 && (
              <label>
                <input type="checkbox" name="accept_issues" required />
                Publish with {count(problems, "open problem")}
              </label>
            )}
          </ActionForm>
          <ActionForm action={reject.bind(null, id)} label="Reject" busyLabel="Rejecting…">
            <input name="reason" aria-label="Reason (optional)" placeholder="Reason (optional)" maxLength={500} />
          </ActionForm>
          {again}
        </>
      )}
      {state === "approved" && <p>Published {when(decided_at)}.</p>}
      {state === "rejected" && (
        <p>
          Rejected {when(decided_at)}
          {reason ? `: ${reason}` : "."}
        </p>
      )}
      {state === "superseded" && (
        <p>
          A newer version replaced this one.{" "}
          {newer && <Link href={`/proposals/${newer.id}`}>Open the newest</Link>}
        </p>
      )}
      {state === "applying" && <p>This is being published. Reload the page in a moment.</p>}
      {(state === "approved" || state === "rejected" || state === "needs_input") && again}
      {next && (
        <Link className="next" href={`/proposals/${next.proposal!.id}`}>
          Next to review: {next.title}
        </Link>
      )}
    </section>
  );
}

function when(iso: string | null): string {
  if (!iso) return "";
  // Rendered on the server, whose time zone may not be the reader's, so name the zone.
  const time = new Date(iso).toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "numeric",
    hour: "numeric",
    minute: "2-digit",
    timeZoneName: "short",
  });
  return `on ${time}`;
}
