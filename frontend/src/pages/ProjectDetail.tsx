import { ArrowLeft, Check, Copy, Pencil, RotateCcw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { ReactFlowProvider } from "reactflow";

import Canvas from "../canvas/Canvas";
import { Dialog, Lamp, statusWords } from "../components/Bits";
import LogTape from "../components/LogTape";
import PlanView from "../components/PlanView";
import TitleBlock from "../components/TitleBlock";
import { api, followJob } from "../lib/api";
import { ICON } from "../lib/icons";
import { ownerOf, planByPart } from "../lib/plan";
import { fromTopology, timeLeft, type CanvasNode } from "../lib/topology";
import { clock, describe } from "../lib/words";
import type { AuditEvent, Job, Machine, Me, Project } from "../types/topology";

interface Props {
  projectId: string;
  me: Me;
  onBack: () => void;
  onEdit: (project: Project) => void;
}

type Tab = "overview" | "machines" | "terraform" | "activity";

const BUSY = new Set(["planning", "applying", "destroying"]);
const PARKED = new Set(["awaiting_approval", "succeeded", "failed", "cancelled"]);

export default function ProjectDetail({ projectId, me, onBack, onEdit }: Props) {
  const [project, setProject] = useState<Project | null>(null);
  const [machines, setMachines] = useState<Machine[]>([]);
  const [lines, setLines] = useState<string[]>([]);
  const [tab, setTab] = useState<Tab>("overview");
  const [hcl, setHcl] = useState<string | null>(null);
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [destroying, setDestroying] = useState(false);
  const [typed, setTyped] = useState("");
  const [copied, setCopied] = useState<string | null>(null);
  const [hovered, setHovered] = useState<string | null>(null);

  const refresh = useCallback(async () => {
    try {
      const p = await api.project(projectId);
      setProject(p);
      if (p.outputs.machines) setMachines(await api.machines(projectId));
      else setMachines([]);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    }
  }, [projectId]);

  const working = project ? BUSY.has(project.status) : true;

  // Poll quickly while something is moving, slowly otherwise. Machine state
  // lives in CloudStack, not here, so it has to be asked for.
  useEffect(() => {
    void refresh();
    const timer = setInterval(refresh, working ? 1200 : 8000);
    return () => clearInterval(timer);
  }, [refresh, working]);

  // Follow the current run's log. The stream ends by itself when the run
  // parks for approval or finishes; approving starts a new follow, and the
  // server replays from the top so the tape is always complete.
  const job: Job | null = project?.job ?? null;
  const streamKey = job ? `${job.id}:${PARKED.has(job.status) ? job.status : "live"}` : "";
  useEffect(() => {
    if (!job) return;
    setLines([]);
    return followJob(job.id, (e) => {
      if (e.event === "log") setLines((current) => [...current, e.data]);
      if (e.event === "end") void refresh();
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [streamKey]);

  useEffect(() => {
    if (tab === "terraform") api.terraform(projectId).then((f) => setHcl(f["main.tf"] ?? "")).catch(() => undefined);
    if (tab === "activity") api.audit(projectId).then(setEvents).catch(() => undefined);
  }, [tab, projectId, project?.updated_at, job?.status]);

  const act = async (fn: () => Promise<unknown>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
      await refresh();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const copy = (text: string) => {
    void navigator.clipboard?.writeText(text);
    setCopied(text);
    setTimeout(() => setCopied(null), 1500);
  };

  // The canvas shows what was asked for while a run is open, and what the
  // cluster actually has otherwise.
  const view = useMemo(() => {
    if (!project) return { nodes: [] as CanvasNode[], edges: [] };
    const open = job && !["succeeded", "failed", "cancelled"].includes(job.status);
    const topology = open || !project.applied_topology ? project.topology : project.applied_topology;
    const { nodes, edges } = fromTopology(topology, project.layout);
    const out = project.outputs;
    const state = new Map(machines.map((m) => [m.name, m.state]));
    const lbAddress = (name: string) => out.endpoints?.find((e) => e.target === name)?.address;
    for (const n of nodes) {
      const d = n.data;
      if (d.kind === "vm" && out.machines?.[d.name]) d.live = { ip: out.machines[d.name].ip, state: state.get(d.name) ?? "Unknown" };
      if (d.kind === "network") d.live = { address: out.public_ips?.[d.name]?.address };
      if (d.kind === "loadbalancer") d.live = { address: lbAddress(d.name) };
      if (d.kind === "publicip") d.live = { address: out.static_nats?.[d.name]?.address };
    }
    // While a plan waits for approval, draw it onto the plates, so the review
    // happens on the drawing and not only in a list of resource addresses.
    if (job?.status === "awaiting_approval" && job.plan) {
      const parts = planByPart(job.plan, topology.nodes);
      const focus = hovered ? ownerOf(hovered, topology.nodes) : null;
      for (const n of nodes) {
        n.data.plan = parts.get(n.id)?.action;
        n.data.planFocus = n.id === focus;
      }
    }
    const moving = project.status === "applying" || project.status === "destroying";
    return { nodes, edges: edges.map((e) => ({ ...e, className: `${e.className}${moving ? " live" : ""}` })) };
  }, [project, machines, job, hovered]);

  if (!project) {
    return <main className="page">{error ? <p className="notice">{error}</p> : <p className="dim">Loading</p>}</main>;
  }

  const gone = project.status === "destroyed";
  const endpoints = project.outputs.endpoints ?? [];

  return (
    <div className="screen">
      <div className="subbar">
        <button className="btn ghost" onClick={onBack}>
          <ArrowLeft {...ICON} />
          Back
        </button>
        <div className="statusline">
          <Lamp status={project.status} />
          <span className="name">{project.name}</span>
          <span className="dim">{statusWords(project.status)}</span>
          {project.owner !== me.username && <span className="dim">owned by {project.owner}</span>}
        </div>
        <span className="spacer" />
        {project.status === "failed" && (
          <button className="btn" disabled={busy} onClick={() => act(() => api.retryProject(project.id))}>
            <RotateCcw {...ICON} />
            Retry
          </button>
        )}
        <button className="btn" disabled={working || gone || job?.status === "awaiting_approval"} onClick={() => onEdit(project)}>
          <Pencil {...ICON} />
          Edit topology
        </button>
        <button className="btn danger" disabled={working || gone || job?.status === "awaiting_approval"} onClick={() => setDestroying(true)}>
          <Trash2 {...ICON} />
          Destroy
        </button>
      </div>

      <div className="detail">
        <div className="canvas">
          <ReactFlowProvider>
            <Canvas key={`${project.id}:${view.nodes.length}`} nodes={view.nodes} edges={view.edges} />
          </ReactFlowProvider>
          <div className="sheet-foot">
            <TitleBlock
              title={project.name}
              fields={[
                { label: "Owner", value: project.owner },
                { label: "Cloud", value: `${project.cloud.name}, ${project.cloud.region}` },
                {
                  label: "Expires",
                  value: project.expires_at ? timeLeft(project.expires_at) : gone ? "Destroyed" : `${project.ttl_hours} h after deploy`,
                },
                ...(job?.plan_sha256
                  ? [{ label: job.status === "awaiting_approval" ? "Plan to approve" : "Last plan", value: job.plan_sha256.slice(0, 10), code: true }]
                  : []),
              ]}
            />
          </div>
        </div>

        <aside className="side">
          <div className="tabs" role="tablist">
            {(["overview", "machines", "terraform", "activity"] as Tab[]).map((t) => (
              <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}>
                {t[0].toUpperCase() + t.slice(1)}
              </button>
            ))}
          </div>

          <div className="tab-body">
            {error && (
              <p className="notice">
                {error}
              </p>
            )}

            {tab === "overview" && (
              <>
                {job?.status === "failed" && (
                  <p className="notice">
                    {job.error}
                    {project.applied_topology || project.status === "failed"
                      ? " What was already created is kept, so a retry only does what is left."
                      : ""}
                  </p>
                )}

                {job?.plan && job.kind === "deploy" && (job.status === "awaiting_approval" || !job.plan.empty) && (
                  <>
                    <h2>{job.status === "awaiting_approval" ? "Review the plan" : "Last plan"}</h2>
                    <PlanView
                      job={job}
                      busy={busy}
                      onApprove={() => act(() => api.approve(job.id))}
                      onDiscard={() => act(() => api.cancel(job.id))}
                      onHover={setHovered}
                    />
                  </>
                )}

                {endpoints.length > 0 && (
                  <>
                    <h2>Reach it</h2>
                    {endpoints.map((e) => (
                      <div className="endpoint" key={`${e.target}-${e.port}`}>
                        <code>{e.hint}</code>
                        <button className="btn small" onClick={() => copy(e.hint)}>
                          {copied === e.hint ? <Check {...ICON} /> : <Copy {...ICON} />}
                          {copied === e.hint ? "Copied" : "Copy"}
                        </button>
                        <small>
                          {e.target}, {e.protocol} {e.port}
                        </small>
                      </div>
                    ))}
                    {!me.has_ssh_key && project.owner === me.username && (
                      <p className="notice warn">
                        These machines were built without an SSH key. Add one to your profile and apply again to log in.
                      </p>
                    )}
                  </>
                )}

                <h2>Details</h2>
                <dl className="kv">
                  <dt>Owner</dt>
                  <dd>{project.owner}</dd>
                  <dt>Lifetime</dt>
                  <dd>
                    {project.expires_at ? (
                      <span className="row">
                        {timeLeft(project.expires_at)}
                        <button className="btn small" disabled={busy} onClick={() => act(() => api.extendProject(project.id, 24))}>
                          Extend 24 hours
                        </button>
                      </span>
                    ) : (
                      `${project.ttl_hours} hours once it is running`
                    )}
                  </dd>
                  <dt>Created</dt>
                  <dd>{new Date(project.created_at).toLocaleString()}</dd>
                </dl>
              </>
            )}

            {tab === "machines" && (
              <>
                {machines.length === 0 && <p className="dim">No machines are running in this project.</p>}
                {machines.map((m) => (
                  <div className="machine" key={m.name}>
                    <span className={`lamp ${m.state === "Running" ? "ok" : m.state === "Stopped" ? "bad" : "busy"}`} />
                    <span className="name">{m.name}</span>
                    <span className="dim">{m.state}</span>
                    <span className="sub">{m.ip}</span>
                    <span className="acts">
                      {m.state === "Running" ? (
                        <button className="btn small" disabled={busy} onClick={() => act(() => api.machineAction(project.id, m.name, "stop"))}>
                          Stop
                        </button>
                      ) : (
                        <button className="btn small" disabled={busy} onClick={() => act(() => api.machineAction(project.id, m.name, "start"))}>
                          Start
                        </button>
                      )}
                      <button className="btn small" disabled={busy} onClick={() => act(() => api.machineAction(project.id, m.name, "reboot"))}>
                        Reboot
                      </button>
                      <button
                        className="btn small"
                        disabled={busy}
                        onClick={() => act(async () => window.open((await api.console(project.id, m.name)).url, "_blank", "noopener"))}
                      >
                        Open console
                      </button>
                    </span>
                  </div>
                ))}
              </>
            )}

            {tab === "terraform" && (
              <>
                <p className="hint">
                  What your drawing turns into. Generated on every run, never edited by hand, and it holds no credentials.
                </p>
                <pre className="code">{hcl ?? "Loading"}</pre>
              </>
            )}

            {tab === "activity" && (
              <ul className="events">
                {events.length === 0 && <li className="dim">Nothing recorded yet</li>}
                {events.map((e) => (
                  <li key={e.id}>
                    <time dateTime={e.at}>{clock(e.at)}</time>
                    <span>
                      <span className="who">{e.actor}</span> {describe(e)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>

        <LogTape
          lines={lines}
          live={working}
          label={job ? `${job.kind === "destroy" ? "Destroy" : "Deploy"} log` : "Log"}
        />
      </div>

      {destroying && (
        <Dialog
          title={`Destroy ${project.name}`}
          lead="This deletes every machine, disk and network in the project. It cannot be undone."
          onClose={() => setDestroying(false)}
        >
          <div className="field">
            <label htmlFor="confirm-name">Type the project name to confirm</label>
            <input id="confirm-name" className="input" value={typed} autoFocus onChange={(e) => setTyped(e.target.value)} />
          </div>
          <div className="dialog-foot">
            <button className="btn" onClick={() => setDestroying(false)}>
              Keep it
            </button>
            <button
              className="btn danger"
              disabled={typed !== project.name || busy}
              onClick={() => {
                setDestroying(false);
                setTyped("");
                void act(() => api.destroyProject(project.id));
              }}
            >
              Destroy project
            </button>
          </div>
        </Dialog>
      )}
    </div>
  );
}
