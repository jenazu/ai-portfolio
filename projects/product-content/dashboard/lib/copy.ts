/**
 * Product HTML as plain blocks of text, with the claims found in it.
 *
 * Store HTML is never put into the page as HTML: only its text, paragraphs, list items and
 * bold survive, so a script in an old description cannot run in the dashboard.
 */

export type Run = { text: string; strong: boolean };
export type Block = { kind: "p" | "li"; runs: Run[] };
/** `claim` is the index of the claim this piece of text belongs to. */
export type Piece = Run & { claim: number | null };

const INLINE = new Set(["a", "abbr", "b", "em", "i", "small", "span", "strong", "sub", "sup", "u"]);
const ENTITIES: Record<string, string> = {
  amp: "&",
  lt: "<",
  gt: ">",
  quot: '"',
  apos: "'",
  nbsp: " ",
  ndash: "\u2013",
  mdash: "\u2014",
  rsquo: "\u2019",
  times: "\u00d7",
  deg: "\u00b0",
};

export function decode(text: string): string {
  return text.replace(/&(?:#(\d+)|#x([\da-f]+)|(\w+));/gi, (whole, dec, hex, name) => {
    if (name) return ENTITIES[name.toLowerCase()] ?? whole;
    const code = dec ? Number(dec) : Number.parseInt(hex, 16);
    return code > 0 && code <= 0x10ffff ? String.fromCodePoint(code) : whole;
  });
}

export function parseHtml(html: string): Block[] {
  const blocks: Block[] = [];
  let block: Block = { kind: "p", runs: [] };
  let strong = false;

  const close = (next: Block["kind"]) => {
    block.runs[0]!.text = block.runs[0]!.text.trimStart();
    block.runs.at(-1)!.text = block.runs.at(-1)!.text.trimEnd();
    if (block.runs.some((run) => run.text)) blocks.push(block);
    block = { kind: next, runs: [] };
  };
  const endBlock = (next: Block["kind"]) => {
    if (block.runs.length) close(next);
    else block.kind = next;
  };

  const source = html
    .replace(/<!--[\s\S]*?-->/g, "")
    .replace(/<(script|style)\b[\s\S]*?(?:<\/\1\s*>|$)/gi, "");
  for (const [token, slash, name] of source.matchAll(/<(\/?)([a-z][a-z0-9]*)\b[^>]*>|[^<]+|</gi)) {
    if (!name) {
      const text = decode(token).replace(/\s+/g, " ");
      block.runs.push({ text, strong });
      continue;
    }
    const tag = name.toLowerCase();
    if (tag === "strong" || tag === "b") strong = !slash;
    else if (!INLINE.has(tag)) endBlock(tag === "li" && !slash ? "li" : "p");
  }
  endBlock("p");
  return blocks;
}

/** Finds a claim the way the Python check does: any case, spacing or apostrophe style. */
export function claimPattern(text: string): RegExp | null {
  const words = decode(text).trim().replace(/\.$/, "");
  if (!words) return null;
  const pattern = words
    .replace(/[.*+?^${}()|[\]\\/]/g, "\\$&")
    .replace(/['\u2019]/g, "['\u2019]")
    .replace(/[-\u2011]/g, "[-\u2011]")
    .replace(/\s+/g, "\\s+");
  return new RegExp(`(?<![\\p{L}\\p{N}])${pattern}(?![\\p{L}\\p{N}])`, "giu");
}

/** Splits runs of text at the edges of each claim. Where claims overlap, the longest wins. */
export function markClaims(runs: Run[], claims: { text: string }[]): Piece[] {
  const text = runs.map((run) => run.text).join("");
  const owner = new Array<number | null>(text.length).fill(null);
  const longestFirst = claims
    .map((claim, index) => ({ index, text: claim.text }))
    .sort((a, b) => b.text.length - a.text.length);
  for (const { index, text: quote } of longestFirst) {
    const pattern = claimPattern(quote);
    if (!pattern) continue;
    for (const match of text.matchAll(pattern)) {
      const end = match.index + match[0].length;
      if (owner.slice(match.index, end).every((o) => o === null)) owner.fill(index, match.index, end);
    }
  }

  const pieces: Piece[] = [];
  let at = 0;
  for (const run of runs) {
    for (let start = 0; start < run.text.length; ) {
      const claim = owner[at + start] ?? null;
      let end = start + 1;
      while (end < run.text.length && (owner[at + end] ?? null) === claim) end++;
      pieces.push({ text: run.text.slice(start, end), strong: run.strong, claim });
      start = end;
    }
    at += run.text.length;
  }
  return pieces;
}
