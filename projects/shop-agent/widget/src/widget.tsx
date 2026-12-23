import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";

import { EMPTY, MAX_CHARS, load, save, send, type Entry, type State } from "./chat.ts";

const EXAMPLES = ["Where is my order?", "Can I return a rug?", "Do you have an oak dining table?"];

export function Widget({ url, title }: { url: string; title: string }) {
  const [open, setOpen] = useState(false);
  const [state, setState] = useState<State>(() => load(sessionStorage));
  const [draft, setDraft] = useState("");
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLTextAreaElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  const log = useRef<HTMLDivElement>(null);

  useEffect(() => save(sessionStorage, state), [state]);
  useEffect(() => {
    if (open) input.current?.focus();
  }, [open]);
  useEffect(() => {
    // Show the start of a new answer, which can be taller than the panel.
    const last = log.current?.lastElementChild;
    if (open) last?.scrollIntoView({ block: busy ? "end" : "nearest" });
  }, [open, busy, state.entries.length]);

  async function submit(text: string) {
    const message = text.trim();
    if (!message || busy || state.ended) return;
    const asked: State = {
      ...state,
      entries: [...state.entries, { from: "customer", text: message }],
    };
    setState(asked);
    setDraft("");
    setBusy(true);
    const result = await send(url, asked, message);
    setState(result.state);
    if (result.failed) setDraft((typed) => typed || message);
    setBusy(false);
    input.current?.focus();
  }

  function close() {
    setOpen(false);
    launcher.current?.focus();
  }

  function restart() {
    setState(EMPTY);
    input.current?.focus();
  }

  function onKeyDown(event: KeyboardEvent<HTMLTextAreaElement>) {
    // isComposing: Enter picks a word in Chinese, Japanese and Vietnamese input methods.
    if (event.key !== "Enter" || event.shiftKey || event.nativeEvent.isComposing) return;
    event.preventDefault();
    void submit(draft);
  }

  return (
    <>
      <section
        className="panel"
        role="dialog"
        aria-label={title}
        hidden={!open}
        onKeyDown={(event) => event.key === "Escape" && close()}
      >
        <header>
          <div>
            <h2>{title}</h2>
            <p>AI assistant. Our team takes over when needed.</p>
          </div>
          <button type="button" className="icon" aria-label="Close chat" onClick={close}>
            <Cross />
          </button>
        </header>

        <div className="log" role="log" aria-live="polite" tabIndex={0} ref={log}>
          {state.entries.length === 0 && (
            <div className="intro">
              <p>Ask about an order, a product or our store policies.</p>
              {EXAMPLES.map((example) => (
                <button type="button" key={example} onClick={() => void submit(example)}>
                  {example}
                </button>
              ))}
            </div>
          )}
          {state.entries.map((entry, index) => (
            <Bubble key={index} entry={entry} />
          ))}
          {busy && (
            <p className="typing">
              <span className="hidden">The assistant is writing</span>
              <i />
              <i />
              <i />
            </p>
          )}
        </div>

        {state.ended ? (
          <div className="composer">
            <button type="button" className="restart" onClick={restart}>
              Start a new chat
            </button>
          </div>
        ) : (
          <form
            className="composer"
            onSubmit={(event: FormEvent) => {
              event.preventDefault();
              void submit(draft);
            }}
          >
            <textarea
              ref={input}
              rows={2}
              maxLength={MAX_CHARS}
              aria-label="Your message"
              placeholder="Write a message"
              value={draft}
              onChange={(event) => setDraft(event.target.value)}
              onKeyDown={onKeyDown}
            />
            <button type="submit" disabled={busy || !draft.trim()}>
              Send
            </button>
          </form>
        )}
      </section>

      <button
        type="button"
        className="launcher"
        ref={launcher}
        aria-expanded={open}
        onClick={() => (open ? close() : setOpen(true))}
      >
        {open ? "Close" : "Ask us"}
      </button>
    </>
  );
}

function Bubble({ entry }: { entry: Entry }) {
  if (entry.from !== "assistant") return <p className={entry.from}>{entry.text}</p>;
  return (
    <div className="assistant">
      <p>{entry.text}</p>
      {entry.handedOff && <p className="passed">Passed to our team</p>}
      {entry.sources.length > 0 && (
        <details>
          <summary>From our policies</summary>
          {entry.sources.map((source, index) => (
            <blockquote key={index}>
              {source.quote}
              <cite>{source.title}</cite>
            </blockquote>
          ))}
        </details>
      )}
    </div>
  );
}

function Cross() {
  return (
    <svg viewBox="0 0 16 16" width="16" height="16" aria-hidden="true">
      <path d="M3 3l10 10M13 3L3 13" stroke="currentColor" strokeWidth="1.75" />
    </svg>
  );
}
