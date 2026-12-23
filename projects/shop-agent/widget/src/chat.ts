// The conversation without any UI: calling the API, and what the page remembers.

export type Source = { title: string; quote: string };

export type Entry =
  | { from: "customer"; text: string }
  | { from: "assistant"; text: string; sources: Source[]; handedOff: boolean }
  | { from: "notice"; text: string };

export type State = { session: string | null; ended: boolean; entries: Entry[] };

type Reply = {
  session: string;
  reply: string;
  sources: Source[];
  handed_off: boolean;
  ended: boolean;
};

export const EMPTY: State = { session: null, ended: false, entries: [] };
export const MAX_CHARS = 2000;

const FAILED = "That did not go through. Please check your connection and send it again.";
const RESTARTED = "The earlier chat has expired, so the assistant no longer sees it.";

/** Send one message. Returns the entries to add; `failed` means the customer should send again. */
export async function send(
  url: string,
  state: State,
  text: string,
  post: typeof fetch = fetch,
): Promise<{ state: State; failed: boolean }> {
  const call = (session: string | null) =>
    post(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ session, message: text }),
    });
  const notice = (message: string) => ({
    state: { ...state, entries: [...state.entries, { from: "notice", text: message } as const] },
    failed: true,
  });

  let entries = state.entries;
  try {
    let response = await call(state.session);
    if (response.status === 404 && state.session) {
      // The server forgets quiet chats. Go on in a new one, and say so.
      entries = [...entries, { from: "notice", text: RESTARTED }];
      response = await call(null);
    }
    if (!response.ok) return notice(await problem(response));
    const reply = (await response.json()) as Reply;
    return {
      state: {
        session: reply.session,
        ended: reply.ended,
        entries: [
          ...entries,
          {
            from: "assistant",
            text: reply.reply,
            sources: reply.sources,
            handedOff: reply.handed_off,
          },
        ],
      },
      failed: false,
    };
  } catch {
    return notice(FAILED);
  }
}

async function problem(response: Response): Promise<string> {
  try {
    const { detail } = (await response.json()) as { detail?: unknown };
    return typeof detail === "string" ? detail : FAILED;
  } catch {
    return FAILED;
  }
}

const KEY = "store-assistant";

/** The chat survives a page change, and ends with the browser tab. */
export function load(storage: Pick<Storage, "getItem">): State {
  try {
    const saved = JSON.parse(storage.getItem(KEY) ?? "null") as State | null;
    return saved && Array.isArray(saved.entries) ? saved : EMPTY;
  } catch {
    return EMPTY;
  }
}

export function save(storage: Pick<Storage, "setItem">, state: State): void {
  try {
    storage.setItem(KEY, JSON.stringify(state));
  } catch {
    // Storage is full or switched off: the chat still works on this page.
  }
}
