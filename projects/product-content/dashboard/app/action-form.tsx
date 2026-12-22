"use client";

import { type ReactNode, useActionState } from "react";

import type { ActionResult } from "./actions.ts";

type Props = {
  action: (previous: ActionResult, form: FormData) => Promise<ActionResult>;
  label: string;
  busyLabel: string;
  /** Tells apart buttons with the same label, for screen readers. */
  about?: string;
  primary?: boolean;
  children?: ReactNode;
};

/** A form with one button, which shows that it is working and what went wrong. */
export function ActionForm({ action, label, busyLabel, about, primary, children }: Props) {
  const [error, submit, busy] = useActionState(action, null);
  return (
    <form action={submit} className="action">
      {children}
      <button className={primary ? "primary" : undefined} disabled={busy}>
        {busy ? busyLabel : label}
        {about && <span className="sr"> {about}</span>}
      </button>
      {error && !busy && (
        <p className="error" role="alert">
          {error}
        </p>
      )}
    </form>
  );
}
