import { useEffect, useState } from "react";
import { Dialog, Lamp, statusWords } from "../components/Bits";
import { api } from "../lib/api";
import { timeLeft } from "../lib/topology";
import type { Catalog, Me, Project, StarterTemplate } from "../types/topology";

interface Props {
  me: Me;
  catalog: Catalog;
  onOpen: (project: Project) => void;
  onNew: (starter: StarterTemplate | null) => void;
}

function summary(p: Project): string {
  const count = (kind: string) => p.topology.nodes.filter((n) => n.kind === kind).length;
  const machines = count("vm");
  const networks = count("network");
  return `${machines} machine${machines === 1 ? "" : "s"}, ${networks} network${networks === 1 ? "" : "s"}`;
}

export default function Projects({ me, catalog, onOpen, onNew }: Props) {
  const [projects, setProjects] = useState<Project[] | null>(null);
  const [scope, setScope] = useState<"mine" | "all">("mine");
  const [error, setError] = useState<string | null>(null);
  const [picking, setPicking] = useState(false);
  const [showGone, setShowGone] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = () =>
      api
        .projects(scope)
        .then((p) => alive && (setProjects(p), setError(null)))
        .catch((e) => alive && setError(e.message));
    void load();
    const timer = setInterval(load, 4000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [scope]);

  const gone = projects?.filter((p) => p.status === "destroyed") ?? [];
  const shown = projects?.filter((p) => showGone || p.status !== "destroyed") ?? [];

  return (
    <main className="page">
      <div className="page-head">
        <h1>{scope === "all" ? "Everyone's projects" : "Your projects"}</h1>
        {me.role === "instructor" && (
          <div className="nav">
            <button aria-current={scope === "mine" ? "page" : undefined} onClick={() => setScope("mine")}>
              Mine
            </button>
            <button aria-current={scope === "all" ? "page" : undefined} onClick={() => setScope("all")}>
              Everyone
            </button>
          </div>
        )}
        <span className="spacer" />
        <button className="btn primary" onClick={() => setPicking(true)}>
          New project
        </button>
      </div>

      {error && <p className="notice">{error}</p>}

      {projects && shown.length === 0 && (
        <div className="empty">
          <h2>Nothing on the cluster yet</h2>
          <p>
            Start from a template or a blank canvas. You draw the networks and machines, the portal writes the Terraform,
            and nothing is created until you have read the plan and approved it.
          </p>
          <button className="btn primary" style={{ marginTop: 18 }} onClick={() => setPicking(true)}>
            New project
          </button>
        </div>
      )}

      {shown.length > 0 && (
        <div className="project-list">
          {shown.map((p) => (
            <button key={p.id} className="project-row" onClick={() => onOpen(p)}>
              <Lamp status={p.status} />
              <span className="name">{p.name}</span>
              <span className="meta wide">{scope === "all" ? `${p.owner} · ${summary(p)}` : summary(p)}</span>
              <span className="meta wide">{p.outputs.endpoints?.[0]?.hint ?? ""}</span>
              <span className="meta">{p.status === "running" ? timeLeft(p.expires_at) : statusWords(p.status)}</span>
            </button>
          ))}
        </div>
      )}

      {gone.length > 0 && (
        <button className="btn small" style={{ marginTop: 16 }} onClick={() => setShowGone(!showGone)}>
          {showGone ? "Hide destroyed projects" : `Show ${gone.length} destroyed`}
        </button>
      )}

      {picking && (
        <Dialog title="New project" lead="Pick a starting point. Everything can be changed on the canvas." wide onClose={() => setPicking(false)}>
          <div className="cards">
            <button className="card" onClick={() => onNew(null)}>
              <h3>Blank canvas</h3>
              <p>Start with nothing and drag parts in.</p>
            </button>
            {catalog.templates.map((t) => (
              <button key={t.id} className="card" onClick={() => onNew(t)}>
                <h3>{t.title}</h3>
                <p>{t.description}</p>
              </button>
            ))}
          </div>
        </Dialog>
      )}
    </main>
  );
}
