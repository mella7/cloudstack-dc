import { Plus } from "lucide-react";
import { useEffect, useState } from "react";
import { Dialog, Lamp, statusWords } from "../components/Bits";
import Thumb from "../components/Thumb";
import { api } from "../lib/api";
import { ICON } from "../lib/icons";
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

  const soon = (p: Project) =>
    p.status === "running" && p.expires_at !== null && new Date(p.expires_at).getTime() - Date.now() < 24 * 3_600_000;

  const starters = (
    <ul className="starters">
      {catalog.templates.map((t) => (
        <li key={t.id}>
          <button className="starter" onClick={() => onNew(t)}>
            <Thumb topology={t.topology} layout={t.layout} labels title={t.title} />
            <span className="starter-text">
              <span className="starter-title">{t.title}</span>
              <span className="starter-desc">{t.description}</span>
            </span>
          </button>
        </li>
      ))}
      <li>
        <button className="starter blank" onClick={() => onNew(null)}>
          <Thumb topology={{ nodes: [], edges: [] }} />
          <span className="starter-text">
            <span className="starter-title">Blank sheet</span>
            <span className="starter-desc">Start with nothing and drag parts in.</span>
          </span>
        </button>
      </li>
    </ul>
  );

  return (
    <main className="page">
      <div className="page-head">
        <h1>{scope === "all" ? "Everyone's projects" : "Projects"}</h1>
        {me.role === "admin" && (
          <div className="segmented" role="group" aria-label="Whose projects">
            <button aria-pressed={scope === "mine"} onClick={() => setScope("mine")}>
              Mine
            </button>
            <button aria-pressed={scope === "all"} onClick={() => setScope("all")}>
              Everyone
            </button>
          </div>
        )}
        <span className="spacer" />
        {shown.length > 0 && (
          <button className="btn primary" onClick={() => setPicking(true)}>
            <Plus {...ICON} />
            New project
          </button>
        )}
      </div>

      {error && <p className="notice">{error}</p>}

      {projects === null && !error && <p className="dim">Loading</p>}

      {projects && shown.length === 0 && (
        <section className="empty">
          <div className="empty-text">
            <h2>Nothing on the cluster yet</h2>
            <p>
              Start from a template or a blank sheet. You draw the networks and machines, the portal writes the
              Terraform, and nothing is created until you have read the plan and approved it.
            </p>
          </div>
          {starters}
        </section>
      )}

      {shown.length > 0 && (
        <ul className="register" aria-label="Projects">
          <li className="register-row head" aria-hidden="true">
            <span />
            <span>Name</span>
            <span className="wide">Reach it</span>
            <span>Status</span>
            <span className="num">Expires</span>
          </li>
          {shown.map((p) => (
            <li key={p.id}>
              <button className={`register-row${p.status === "destroyed" ? " gone" : ""}`} onClick={() => onOpen(p)}>
                <Thumb topology={p.topology} layout={p.layout} />
                <span className="who">
                  <span className="name">{p.name}</span>
                  <span className="meta">
                    {[scope === "all" ? p.owner : null, summary(p), catalog.clouds.length > 1 ? `on ${p.cloud.name}` : null]
                      .filter(Boolean)
                      .join(", ")}
                  </span>
                </span>
                <span className="wide">
                  {p.outputs.endpoints?.[0]?.hint ? (
                    <code>{p.outputs.endpoints[0].hint}</code>
                  ) : (
                    <span className="meta">Not reachable yet</span>
                  )}
                </span>
                <span className="state">
                  <Lamp status={p.status} />
                  {statusWords(p.status)}
                </span>
                <span className={`num meta${soon(p) ? " soon" : ""}`}>{p.status === "running" ? timeLeft(p.expires_at) : ""}</span>
              </button>
            </li>
          ))}
        </ul>
      )}

      {gone.length > 0 && (
        <button className="btn ghost small toggle-gone" onClick={() => setShowGone(!showGone)}>
          {showGone ? "Hide destroyed projects" : `Show ${gone.length} destroyed`}
        </button>
      )}

      {picking && (
        <Dialog title="New project" lead="Pick a starting point. Everything can be changed on the sheet." wide onClose={() => setPicking(false)}>
          {starters}
        </Dialog>
      )}
    </main>
  );
}
