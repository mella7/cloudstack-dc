import { useCallback, useEffect, useMemo, useState } from "react";
import { ReactFlowProvider, useEdgesState, useNodesState } from "reactflow";

import Canvas from "../canvas/Canvas";
import Inspector from "../canvas/Inspector";
import Rail from "../canvas/Rail";
import { Meters } from "../components/Bits";
import TitleBlock from "../components/TitleBlock";
import { api, ApiError } from "../lib/api";
import {
  DEFAULTS,
  fromTopology,
  nextCidr,
  nextName,
  toEdge,
  toLayout,
  toTopology,
  type CanvasNode,
  type PlateData,
} from "../lib/topology";
import type { Catalog, Finding, NodeKind, Project, StarterTemplate, TopologyNode, Validation } from "../types/topology";

interface Props {
  catalog: Catalog;
  owner: string;
  editing: Project | null;
  starter: StarterTemplate | null;
  onDone: (project: Project) => void;
  onCancel: () => void;
}

const lifetime = (h: number) => (h >= 48 ? `${h / 24} days` : `${h} hours`);

function Editor({ catalog, owner, editing, starter, onDone, onCancel }: Props) {
  const initial = useMemo(() => {
    if (editing) return fromTopology(editing.topology, editing.layout);
    if (starter) return fromTopology(starter.topology, starter.layout);
    return { nodes: [], edges: [] };
  }, [editing, starter]);

  const [nodes, setNodes, onNodesChange] = useNodesState<PlateData>(initial.nodes);
  const [edges, setEdges, onEdgesChange] = useEdgesState(initial.edges);
  const [selected, setSelected] = useState<string | null>(null);
  const [name, setName] = useState(editing?.name ?? (starter ? starter.id : ""));
  const [ttl, setTtl] = useState(editing?.ttl_hours ?? catalog.policy.ttl.default_hours);
  // A project stays on the cloud it was created on; a new one starts on the
  // primary cloud, or the first one projects can go to.
  const firstUsable = catalog.clouds.find((c) => c.builtin && c.deployable) ?? catalog.clouds.find((c) => c.deployable);
  const [cloudId, setCloudId] = useState(editing?.cloud.id ?? firstUsable?.id ?? "");
  const cloud = editing?.cloud ?? catalog.clouds.find((c) => c.id === cloudId) ?? firstUsable;
  const [validation, setValidation] = useState<Validation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const topology = useMemo(() => toTopology(nodes, edges), [nodes, edges]);
  const fingerprint = JSON.stringify(topology);

  // Ask the server what it thinks, a moment after the drawing stops moving.
  // It runs the same schema and policy code a submission would.
  useEffect(() => {
    if (topology.nodes.length === 0) {
      setValidation(null);
      return;
    }
    let stale = false;
    const timer = setTimeout(() => {
      api
        .validate(topology, editing?.id)
        .then((v) => !stale && setValidation(v))
        .catch(() => undefined);
    }, 350);
    return () => {
      stale = true;
      clearTimeout(timer);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [fingerprint, editing?.id]);

  const findingsByNode = useMemo(() => {
    const map = new Map<string, Finding[]>();
    for (const f of validation?.findings ?? []) {
      if (f.node_id) map.set(f.node_id, [...(map.get(f.node_id) ?? []), f]);
    }
    return map;
  }, [validation]);

  const decorated: CanvasNode[] = useMemo(
    () => nodes.map((n) => ({ ...n, data: { ...n.data, findings: findingsByNode.get(n.id) } })),
    [nodes, findingsByNode],
  );

  const addPart = useCallback(
    (kind: NodeKind, position?: { x: number; y: number }) => {
      if (kind === "internet" && nodes.some((n) => n.data.kind === "internet")) {
        setError("A project has one internet node. Wire more networks to the one you have.");
        return;
      }
      setError(null);
      const id = crypto.randomUUID();
      const data: TopologyNode = {
        ...DEFAULTS[kind],
        id,
        kind,
        name: nextName(
          kind,
          nodes.map((n) => n.data.name),
        ),
      };
      if (kind === "network") data.cidr = nextCidr(nodes.map((n) => n.data.cidr ?? ""));
      const spot = position ?? { x: 120 + nodes.length * 28, y: 80 + nodes.length * 28 };
      setNodes((current) => [...current, { id, type: kind, position: spot, data }]);
    },
    [nodes, setNodes],
  );

  const link = useCallback(
    (a: string, b: string) => {
      const na = nodes.find((n) => n.id === a)?.data;
      const nb = nodes.find((n) => n.id === b)?.data;
      if (na && nb) setEdges((current) => [...current, toEdge(crypto.randomUUID(), na, nb)]);
    },
    [nodes, setEdges],
  );

  const patch = (change: Partial<TopologyNode>) =>
    setNodes((current) => current.map((n) => (n.id === selected ? { ...n, data: { ...n.data, ...change } } : n)));

  const remove = () => {
    setNodes((current) => current.filter((n) => n.id !== selected));
    setEdges((current) => current.filter((e) => e.source !== selected && e.target !== selected));
    setSelected(null);
  };

  const submit = async () => {
    setSaving(true);
    setError(null);
    try {
      const body = { name, topology, layout: toLayout(nodes), ttl_hours: ttl, cloud_id: cloud?.id };
      onDone(editing ? await api.updateProject(editing.id, body) : await api.createProject(body));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setSaving(false);
    }
  };

  /** Jump to the part a finding is about, and highlight it on the canvas. */
  const focus = (id: string) => {
    setNodes((current) => current.map((n) => ({ ...n, selected: n.id === id })));
    setSelected(id);
  };

  const selectedNode = nodes.find((n) => n.id === selected)?.data ?? null;
  const problems = validation ? validation.errors.length + validation.findings.filter((f) => f.severity === "deny").length : 0;
  const ready = Boolean(name) && nodes.length > 0 && validation?.valid === true && !saving;
  const ttlChoices = [24, 72, 168].filter((h) => h <= catalog.policy.ttl.max_hours);

  return (
    <div className="screen">
      <div className="subbar">
        <span className="subbar-label">{editing ? "Editing" : "New project"}</span>
        <input
          className="input w-name"
          placeholder="project-name"
          aria-label="Project name"
          value={name}
          disabled={Boolean(editing)}
          onChange={(e) => setName(e.target.value.toLowerCase())}
        />
        <label className="subbar-label hide-narrow" htmlFor="ttl">
          Lifetime
        </label>
        <select id="ttl" className="input w-ttl hide-narrow" value={ttl} onChange={(e) => setTtl(Number(e.target.value))}>
          {ttlChoices.map((h) => (
            <option key={h} value={h}>
              {lifetime(h)}
            </option>
          ))}
        </select>
        {catalog.clouds.length > 1 && (
          <>
            <label className="subbar-label hide-narrow" htmlFor="cloud">
              Cloud
            </label>
            <select
              id="cloud"
              className="input w-cloud hide-narrow"
              value={cloud?.id ?? ""}
              disabled={Boolean(editing)}
              title={editing ? "A project stays on the cloud it was created on" : `${cloud?.name} on ${cloud?.provider_label}`}
              onChange={(e) => setCloudId(e.target.value)}
            >
              {catalog.clouds.map((c) => (
                <option key={c.id} value={c.id} disabled={!c.deployable}>
                  {c.name}, {c.region}
                  {c.deployable ? "" : ", next release"}
                </option>
              ))}
            </select>
          </>
        )}
        <span className="spacer" />
        {validation && (
          <div className="after" title="What you would hold once this plan is applied">
            <span className="subbar-label hide-narrow">After this change</span>
            <Meters held={validation.usage} quota={validation.quota} />
          </div>
        )}
        <button className="btn" onClick={onCancel}>
          Cancel
        </button>
        <button className="btn primary" disabled={!ready} onClick={submit}>
          {saving ? "Sending" : "Plan changes"}
        </button>
      </div>

      <div className="designer">
        <Rail onAdd={(kind) => addPart(kind)} />
        <div className="canvas">
          <Canvas
            nodes={decorated}
            edges={edges}
            onNodesChange={onNodesChange}
            onEdgesChange={onEdgesChange}
            onLink={link}
            onDropPart={addPart}
            onSelect={setSelected}
          />
          <div className="sheet-foot">
            <TitleBlock
              title={name || "Untitled"}
              fields={[
                { label: "Owner", value: editing?.owner ?? owner },
                { label: "Cloud", value: cloud ? `${cloud.name}, ${cloud.region}` : catalog.zone },
                { label: "Lifetime", value: lifetime(ttl) },
                { label: "Status", value: editing ? "Editing" : "Draft" },
              ]}
            />
          </div>
          {nodes.length === 0 && (
            <div className="canvas-hint">
              <p>
                Drag a network onto the sheet, then a machine.
                <br />
                Run a cable between them by dragging from one socket to the other.
              </p>
            </div>
          )}
        </div>
        <Inspector
          node={selectedNode}
          findings={selected ? (findingsByNode.get(selected) ?? []) : []}
          catalog={catalog}
          onChange={patch}
          onRemove={remove}
        />
        <div className="checks" aria-live="polite">
          <ul>
            {error && (
              <li>
                <span className="lamp bad" />
                {error}
              </li>
            )}
            {validation?.errors.map((message) => (
              <li key={message}>
                <span className="lamp bad" />
                {message}
              </li>
            ))}
            {validation?.findings.map((f) => (
              <li key={f.rule + f.message}>
                <span className={`lamp ${f.severity === "deny" ? "bad" : "busy"}`} />
                {f.node_id ? (
                  <button onClick={() => focus(f.node_id as string)}>{f.message}</button>
                ) : (
                  <span>{f.message}</span>
                )}
                <span className="rule">
                  {f.rule}
                </span>
              </li>
            ))}
            {validation && problems === 0 && !error && (
              <li>
                <span className="lamp ok" />
                Ready to plan. Nothing is created until you approve the plan
              </li>
            )}
            {!validation && !error && (
              <li className="dim">
                <span className="lamp" />
                Checks run as you draw
              </li>
            )}
          </ul>
        </div>
      </div>
    </div>
  );
}

export default function Designer(props: Props) {
  return (
    <ReactFlowProvider>
      <Editor {...props} />
    </ReactFlowProvider>
  );
}
