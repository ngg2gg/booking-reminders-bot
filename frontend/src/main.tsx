import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import "@fontsource-variable/dm-sans";
import "@fontsource-variable/manrope";
import { api, preview, type Config } from "./api";
import { Admin } from "./admin";
import { Book, Manage } from "./public";
import { Brand, ErrorMessage } from "./ui";
import "./style.css";

function App() {
  const [config, setConfig] = useState<Config | null>(null);
  const [error, setError] = useState("");
  useEffect(() => {
    api<Config>("/config").then(setConfig).catch((failure: Error) => setError(failure.message));
  }, []);
  if (!config) return <main className="login"><div className="card booking-panel"><Brand />
    {error ? <ErrorMessage message={error} /> : <p className="muted" role="status">Loading Slotwise…</p>}
    {error && <button className="button subtle" onClick={() => window.location.reload()}>Try again</button>}
  </div></main>;
  const route = preview ? "/" + new URLSearchParams(location.search).get("page") : location.pathname;
  switch (route.replace(/\/$/, "")) {
    case "/book": return <Book config={config} />;
    case "/manage": return <Manage config={config} />;
    default: return <Admin config={config} />;
  }
}

createRoot(document.getElementById("root")!).render(<App />);
