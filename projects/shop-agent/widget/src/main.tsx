// Embed with one tag; the API is the server this script came from:
//   <script src="https://assistant.example.com/widget.js" defer
//           data-title="Harbor & Pine help" data-accent="#24483b"></script>

import { createRoot } from "react-dom/client";

import styles from "./widget.css";
import { Widget } from "./widget.tsx";

const script = document.currentScript as HTMLScriptElement | null;

function start() {
  if (!script || document.getElementById("store-assistant")) return;
  const host = document.createElement("div");
  host.id = "store-assistant";
  if (script.dataset.accent) host.style.setProperty("--accent", script.dataset.accent);
  // A shadow root keeps the store theme's CSS out of the widget, and the widget's out of it.
  const root = host.attachShadow({ mode: "open" });
  const style = document.createElement("style");
  style.textContent = styles;
  const mount = document.createElement("div");
  root.append(style, mount);
  document.body.append(host);
  createRoot(mount).render(
    <Widget
      url={new URL("chat", script.src).href}
      title={script.dataset.title ?? "Store assistant"}
    />,
  );
}

if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
else start();
