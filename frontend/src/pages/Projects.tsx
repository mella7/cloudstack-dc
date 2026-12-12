import { useEffect, useState } from "react";
import { Dialog, Lamp, statusWords } from "../components/Bits";
import Thumb from "../components/Thumb";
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

  const soon = (p: Project) =>
    p.status === "running" && p.expires_at !== null && new Date(p.expires_at).getTime() - Date.now() < 24 * 3_600_000;

  const starters = (
    <div className="cards">
      <button className="card" onClick={() => onNew(null)}>
        <Thumb topology={{ nodes: [], edges: [] }} />
        <h3>Blank canvas</h3>
        <p>Start with nothing and drag parts in.</p>
      </button>
      {catalog.templates.map((t) => (
        <button key={t.id} className="card" onClick={() => onNew(t)}>
          <Thumb topology={t.topology} layout={t.layout} labels title={t.title} />
          <h3>{t.title}</h3>
          <p>{t.description}</p>
        </button>
      ))}
    </div>
  );

  return (
    <main className="page">
      <div className="page-head">
        <h1>{scope === "all" ? "Everyone's projects" : "Projects"}</h1>
        {me.role === "instructor" && (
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
            New project
          </button>
        )}
      </div>

      {error && <p className="notice">{error}</p>}

      {projects === null && !error && <p className="dim">Loading</p>}

      {projects && shown.length === 0 && (
        <section className="empty">
          <h2>Nothing on the cluster yet</h2>
          <p>
            Start from a template or a blank canvas. You draw the networks and machines, the portal writes the Terraform,
            and nothing is created until you have read the plan and approved it.
          </p>
          {starters}
        </section>
      )}

      {shown.length > 0 && (
        <div className="project-list" role="list">
          <div className="project-row head" aria-hidden="true">
            <span />
            <span>Name</span>
            <span className="wide">Reach it</span>
            <span>Status</span>
          </div>
          {shown.map((p) => (
            <button key={p.id} role="listitem" className={`project-row${p.status === "destroyed" ? " gone" : ""}`} onClick={() => onOpen(p)}>
              <Thumb topology={p.topology} layout={p.layout} />
              <span className="who">
                <span className="name">{p.name}</span>
                <span className="meta">{scope === "all" ? `${p.owner} · ${summary(p)}` : summary(p)}</span>
              </span>
              <span className="meta mono wide">{p.outputs.endpoints?.[0]?.hint ?? ""}</span>
              <span className="state">
                <Lamp status={p.status} />
                <span>{statusWords(p.status)}</span>
                {p.status === "running" && <span className={`meta${soon(p) ? " soon" : ""}`}>{timeLeft(p.expires_at)}</span>}
              </span>
            </button>
          ))}
        </div>
      )}

      {gone.length > 0 && (
        <button className="btn ghost small toggle-gone" onClick={() => setShowGone(!showGone)}>
          {showGone ? "Hide destroyed projects" : `Show ${gone.length} destroyed`}
        </button>
      )}

      {picking && (
        <Dialog title="New project" lead="Pick a starting point. Everything can be changed on the canvas." wide onClose={() => setPicking(false)}>
          {starters}
        </Dialog>
      )}
    </main>
  );
}
