import { KeyRound, Moon, Sun } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { Dialog, Meters } from "./components/Bits";
import { api, hasToken, setToken, whenSignedOut } from "./lib/api";
import { ICON } from "./lib/icons";
import { currentTheme, setTheme, type Theme } from "./lib/theme";
import Activity from "./pages/Activity";
import Clouds from "./pages/Clouds";
import Designer from "./pages/Designer";
import Login from "./pages/Login";
import ProjectDetail from "./pages/ProjectDetail";
import Projects from "./pages/Projects";
import type { Catalog, Me, Project, StarterTemplate } from "./types/topology";

type View =
  | { name: "projects" }
  | { name: "activity" }
  | { name: "clouds" }
  | { name: "designer"; editing: Project | null; starter: StarterTemplate | null }
  | { name: "detail"; projectId: string };

export default function App() {
  const [signedIn, setSignedIn] = useState(hasToken());
  const [me, setMe] = useState<Me | null>(null);
  const [catalog, setCatalog] = useState<Catalog | null>(null);
  const [view, setView] = useState<View>({ name: "projects" });
  const [profile, setProfile] = useState(false);
  const [key, setKey] = useState("");
  const [keyError, setKeyError] = useState<string | null>(null);
  const [theme, setThemeState] = useState<Theme>(currentTheme);

  const flipTheme = () => {
    const next = theme === "dark" ? "light" : "dark";
    setTheme(next);
    setThemeState(next);
  };

  const signOut = useCallback(() => {
    setToken(null);
    setSignedIn(false);
    setMe(null);
    setView({ name: "projects" });
  }, []);

  useEffect(() => whenSignedOut(signOut), [signOut]);

  const loadMe = useCallback(() => api.me().then(setMe).catch(() => undefined), []);

  const loadCatalog = useCallback(() => api.catalog().then(setCatalog).catch(() => undefined), []);

  useEffect(() => {
    if (!signedIn) return;
    void loadMe();
    void loadCatalog();
  }, [signedIn, loadMe, loadCatalog]);

  // Usage changes whenever a run finishes, so refresh it on navigation.
  useEffect(() => {
    if (signedIn) void loadMe();
  }, [view, signedIn, loadMe]);

  if (!signedIn) return <Login onSignedIn={() => setSignedIn(true)} />;
  if (!me || !catalog) return <div className="loading">Loading</div>;

  const saveKey = async () => {
    setKeyError(null);
    try {
      setMe(await api.setSshKey(key));
      setProfile(false);
    } catch (e) {
      setKeyError(e instanceof Error ? e.message : String(e));
    }
  };

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">cloudstack-dc</span>
        {catalog.dry_run && (
          <span className="dry hide-narrow" title="No cloud is attached. Terraform and the cloud API are simulated.">
            Dry run
          </span>
        )}
        <nav className="nav" aria-label="Sections">
          <button
            aria-current={!["activity", "clouds"].includes(view.name) ? "page" : undefined}
            onClick={() => setView({ name: "projects" })}
          >
            Projects
          </button>
          <button aria-current={view.name === "activity" ? "page" : undefined} onClick={() => setView({ name: "activity" })}>
            Activity
          </button>
          {me.role === "admin" && (
            <button aria-current={view.name === "clouds" ? "page" : undefined} onClick={() => setView({ name: "clouds" })}>
              Clouds
            </button>
          )}
        </nav>
        <span className="spacer" />
        {/* The designer shows its own meters, with the change counted in. */}
        {view.name !== "designer" && <Meters held={me.usage} quota={me.quota} />}
        <button
          className="btn ghost icon-only"
          onClick={flipTheme}
          aria-label={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
          title={theme === "dark" ? "Switch to light theme" : "Switch to dark theme"}
        >
          {theme === "dark" ? <Sun {...ICON} /> : <Moon {...ICON} />}
        </button>
        <button
          className="btn ghost user"
          title={me.has_ssh_key ? "Profile and SSH key" : "No SSH key yet: machines are only reachable through the console"}
          onClick={() => {
            setKey(me.ssh_public_key);
            setProfile(true);
          }}
        >
          <KeyRound {...ICON} />
          {me.username}
          {!me.has_ssh_key && <span className="user-note">No key</span>}
        </button>
        <button className="btn ghost hide-narrow" onClick={signOut}>
          Sign out
        </button>
      </header>

      {view.name === "projects" && (
        <Projects
          me={me}
          catalog={catalog}
          onOpen={(p) => setView({ name: "detail", projectId: p.id })}
          onNew={(starter) => setView({ name: "designer", editing: null, starter })}
        />
      )}
      {view.name === "activity" && <Activity me={me} />}
      {view.name === "clouds" && me.role === "admin" && <Clouds onChanged={() => void loadCatalog()} />}
      {view.name === "designer" && (
        <Designer
          catalog={catalog}
          owner={me.username}
          editing={view.editing}
          starter={view.starter}
          onDone={(p) => setView({ name: "detail", projectId: p.id })}
          onCancel={() => setView(view.editing ? { name: "detail", projectId: view.editing.id } : { name: "projects" })}
        />
      )}
      {view.name === "detail" && (
        <ProjectDetail
          key={view.projectId}
          projectId={view.projectId}
          me={me}
          onBack={() => setView({ name: "projects" })}
          onEdit={(p) => setView({ name: "designer", editing: p, starter: null })}
        />
      )}

      {profile && (
        <Dialog
          title={`${me.username}, ${me.role}`}
          lead={
            me.cloudstack_account
              ? `On the primary cloud your projects run as the account ${me.cloudstack_account}, with its own key and limits.`
              : "Your own account on a cloud is created the first time you deploy there."
          }
          onClose={() => setProfile(false)}
        >
          {keyError && (
            <p className="notice">{keyError}</p>
          )}
          <div className="field">
            <label htmlFor="ssh-key">SSH public key</label>
            <textarea
              id="ssh-key"
              className="input"
              placeholder="ssh-ed25519 AAAA... you@laptop"
              value={key}
              onChange={(e) => setKey(e.target.value)}
            />
          </div>
          <p className="hint">
            Installed on every machine you create from now on. Without one, machines are only reachable through the
            console.
          </p>
          <div className="dialog-foot">
            <button className="btn" onClick={() => setProfile(false)}>
              Close
            </button>
            <button className="btn primary" onClick={saveKey}>
              Save key
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
