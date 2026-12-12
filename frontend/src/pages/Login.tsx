import { useEffect, useState, type FormEvent } from "react";
import Thumb from "../components/Thumb";
import { api, setToken } from "../lib/api";
import type { Layout, Topology } from "../types/topology";

/** The two-tier starter, drawn on the sign-in page as what the portal is for. */
const SAMPLE: Topology = {
  nodes: [
    { id: "inet", kind: "internet", name: "internet" },
    { id: "front", kind: "network", name: "frontend", cidr: "10.1.1.0/24" },
    { id: "back", kind: "network", name: "backend", cidr: "10.1.2.0/24" },
    { id: "web", kind: "vm", name: "web" },
    { id: "db", kind: "vm", name: "db" },
  ],
  edges: [
    { id: "e1", source: "front", target: "inet" },
    { id: "e2", source: "web", target: "front" },
    { id: "e3", source: "web", target: "back" },
    { id: "e4", source: "db", target: "back" },
  ],
};
const SAMPLE_LAYOUT: Layout = {
  inet: { x: 0, y: 70 },
  front: { x: 250, y: 56 },
  back: { x: 250, y: 300 },
  web: { x: 540, y: 20 },
  db: { x: 540, y: 300 },
};

export default function Login({ onSignedIn }: { onSignedIn: () => void }) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [dryRun, setDryRun] = useState(false);

  useEffect(() => {
    api
      .health()
      .then((h) => setDryRun(h.dry_run))
      .catch((e) => setError(e.message));
  }, []);

  const signIn = async (user: string, pass: string) => {
    setBusy(true);
    setError(null);
    try {
      const { token } = await api.login(user, pass);
      setToken(token);
      onSignedIn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void signIn(username, password);
  };

  return (
    <main className="signin">
      <section className="signin-story" aria-hidden="true">
        <Thumb topology={SAMPLE} layout={SAMPLE_LAYOUT} labels className="signin-drawing" />
        <ol className="steps">
          <li>
            <span className="step-n">1</span>Draw the networks and machines you need
          </li>
          <li>
            <span className="step-n">2</span>Read the Terraform plan it turns into
          </li>
          <li>
            <span className="step-n">3</span>Approve it, and it lands on the lab cluster
          </li>
        </ol>
      </section>

      <form onSubmit={submit}>
        <h1 className="brand">
          cloudstack<b>-dc</b>
        </h1>
        <p className="lead">Self-service machines and networks on the lab's CloudStack cluster.</p>
        {error && <p className="notice">{error}</p>}
        <div className="field">
          <label htmlFor="username">Username</label>
          <input id="username" className="input" autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} />
        </div>
        <div className="field">
          <label htmlFor="password">Password</label>
          <input
            id="password"
            className="input"
            type="password"
            autoComplete="current-password"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </div>
        <button className="btn primary block" disabled={busy || !username || !password}>
          {busy ? "Signing in" : "Sign in"}
        </button>

        {dryRun && (
          <div className="demo-users">
            <p className="hint">Dry run, no cluster attached. Try a demo account</p>
            <div className="row wrap">
              {[
                ["alice", "student"],
                ["bob", "student"],
                ["prof", "instructor"],
              ].map(([user, role]) => (
                <button key={user} type="button" className="btn small" disabled={busy} onClick={() => signIn(user, user)}>
                  {user} <span className="dim">{role}</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </form>
    </main>
  );
}
