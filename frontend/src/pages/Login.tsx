import { useEffect, useState, type FormEvent } from "react";
import { api, setToken } from "../lib/api";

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
      <form onSubmit={submit}>
        <h1>
          cloudstack<span style={{ color: "var(--c-net)" }}>-dc</span>
        </h1>
        <p className="lead">Draw the infrastructure you need. Review the plan. Get it on the lab cluster.</p>
        {error && (
          <p className="notice" style={{ marginBottom: 14 }}>
            {error}
          </p>
        )}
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
        <button className="btn primary" disabled={busy || !username || !password} style={{ width: "100%" }}>
          {busy ? "Signing in" : "Sign in"}
        </button>

        {dryRun && (
          <div className="demo-users">
            <p className="silk" style={{ marginBottom: 8 }}>
              Dry run: no cluster attached. Try a demo account
            </p>
            <div className="row wrap">
              {[
                ["alice", "student"],
                ["bob", "student"],
                ["prof", "instructor"],
              ].map(([user, role]) => (
                <button key={user} type="button" className="btn small" disabled={busy} onClick={() => signIn(user, user)}>
                  {user} <span className="dim">({role})</span>
                </button>
              ))}
            </div>
          </div>
        )}
      </form>
    </main>
  );
}
