import { useState } from "react";
import { formatPort } from "../lib/topology";
import type { Catalog, Finding, PortRule, TopologyNode } from "../types/topology";

interface Props {
  node: TopologyNode | null;
  findings: Finding[];
  catalog: Catalog | null;
  onChange: (patch: Partial<TopologyNode>) => void;
  onRemove: () => void;
}

const BLANK: PortRule = { protocol: "tcp", public_port: 8080, private_port: 80, cidr: "0.0.0.0/0" };

/** Anything with a shape is drawn on the canvas. The inspector only holds
 * what has none: names, sizes, what to install, which ports to open. */
export default function Inspector({ node, findings, catalog, onChange, onRemove }: Props) {
  const [draft, setDraft] = useState<PortRule>(BLANK);

  if (!node) {
    return (
      <aside className="inspector">
        <h2>Inspector</h2>
        <p className="dim">Select a part to edit it. Drag from one socket to another to run a cable.</p>
      </aside>
    );
  }

  const ports = node.ports ?? [];
  const duplicate = ports.some((p) => p.protocol === draft.protocol && p.public_port === draft.public_port);
  const offerings = catalog?.policy.allowed.service_offerings ?? [];

  return (
    <aside className="inspector">
      <h2>{node.kind === "vm" ? "Machine" : node.kind === "publicip" ? "Public address" : node.kind}</h2>

      {findings.map((f) => (
        <p key={f.rule + f.message} className={`notice ${f.severity === "warn" ? "warn" : ""}`} style={{ marginBottom: 10 }}>
          {f.message}
        </p>
      ))}

      {node.kind !== "internet" && (
        <div className="field">
          <label htmlFor="f-name">Name</label>
          <input id="f-name" className="input" value={node.name} onChange={(e) => onChange({ name: e.target.value })} />
        </div>
      )}

      {node.kind === "internet" && (
        <p className="dim">
          Wire a network here to give it a way out and make it eligible for public addresses. One per project.
        </p>
      )}

      {node.kind === "network" && (
        <div className="field">
          <label htmlFor="f-cidr">Address range</label>
          <input id="f-cidr" className="input" value={node.cidr ?? ""} onChange={(e) => onChange({ cidr: e.target.value })} />
        </div>
      )}

      {node.kind === "vm" && (
        <>
          <div className="field">
            <label htmlFor="f-size">Size</label>
            {offerings.length ? (
              <select
                id="f-size"
                className="input"
                value={node.service_offering ?? ""}
                onChange={(e) => onChange({ service_offering: e.target.value || null })}
              >
                <option value="">Default ({catalog?.defaults.service_offering})</option>
                {offerings.map((o) => (
                  <option key={o}>{o}</option>
                ))}
              </select>
            ) : (
              <input
                id="f-size"
                className="input"
                placeholder={catalog?.defaults.service_offering}
                value={node.service_offering ?? ""}
                onChange={(e) => onChange({ service_offering: e.target.value || null })}
              />
            )}
          </div>
          <div className="field">
            <label htmlFor="f-init">Install at first boot</label>
            <select
              id="f-init"
              className="input"
              value={node.init ?? "none"}
              onChange={(e) => onChange({ init: e.target.value as TopologyNode["init"] })}
            >
              {(catalog?.presets ?? [{ id: "none", label: "Nothing" }]).map((p) => (
                <option key={p.id} value={p.id}>
                  {p.label}
                </option>
              ))}
            </select>
          </div>
          <div className="field">
            <label htmlFor="f-disk">Extra data disk, GB</label>
            <input
              id="f-disk"
              className="input"
              type="number"
              min={1}
              placeholder="none"
              value={node.disk_size_gb ?? ""}
              onChange={(e) => onChange({ disk_size_gb: e.target.value ? Number(e.target.value) : null })}
            />
          </div>

          <h2>Open ports</h2>
          <div className="row wrap" style={{ marginBottom: 10 }}>
            {ports.length === 0 && <span className="chip none">none</span>}
            {ports.map((p) => (
              <span className="chip" key={`${p.protocol}-${p.public_port}`} title={`from ${p.cidr}`}>
                {formatPort(p)}
                <button
                  aria-label={`Close port ${p.public_port}`}
                  onClick={() => onChange({ ports: ports.filter((x) => x !== p) })}
                >
                  &times;
                </button>
              </span>
            ))}
          </div>
          <div className="row" style={{ alignItems: "flex-end" }}>
            <div className="field" style={{ marginBottom: 0, flex: 1 }}>
              <label htmlFor="p-public">Outside</label>
              <input
                id="p-public"
                className="input"
                type="number"
                value={draft.public_port}
                onChange={(e) => setDraft({ ...draft, public_port: Number(e.target.value) })}
              />
            </div>
            <div className="field" style={{ marginBottom: 0, flex: 1 }}>
              <label htmlFor="p-private">Machine</label>
              <input
                id="p-private"
                className="input"
                type="number"
                value={draft.private_port}
                onChange={(e) => setDraft({ ...draft, private_port: Number(e.target.value) })}
              />
            </div>
            <select
              aria-label="Protocol"
              className="input"
              style={{ width: 70 }}
              value={draft.protocol}
              onChange={(e) => setDraft({ ...draft, protocol: e.target.value as PortRule["protocol"] })}
            >
              <option>tcp</option>
              <option>udp</option>
            </select>
          </div>
          <div className="field" style={{ marginTop: 8 }}>
            <label htmlFor="p-cidr">Allowed from</label>
            <input id="p-cidr" className="input" value={draft.cidr} onChange={(e) => setDraft({ ...draft, cidr: e.target.value })} />
          </div>
          <button className="btn" disabled={duplicate} onClick={() => onChange({ ports: [...ports, draft] })}>
            Open port
          </button>
        </>
      )}

      {node.kind === "loadbalancer" && (
        <>
          <div className="field">
            <label htmlFor="f-algo">Algorithm</label>
            <select
              id="f-algo"
              className="input"
              value={node.algorithm}
              onChange={(e) => onChange({ algorithm: e.target.value as TopologyNode["algorithm"] })}
            >
              <option value="roundrobin">roundrobin</option>
              <option value="leastconn">leastconn</option>
              <option value="source">source</option>
            </select>
          </div>
          <div className="row">
            <div className="field" style={{ flex: 1 }}>
              <label htmlFor="f-lbpub">Outside port</label>
              <input
                id="f-lbpub"
                className="input"
                type="number"
                value={node.public_port}
                onChange={(e) => onChange({ public_port: Number(e.target.value) })}
              />
            </div>
            <div className="field" style={{ flex: 1 }}>
              <label htmlFor="f-lbpriv">Machine port</label>
              <input
                id="f-lbpriv"
                className="input"
                type="number"
                value={node.private_port}
                onChange={(e) => onChange({ private_port: Number(e.target.value) })}
              />
            </div>
          </div>
        </>
      )}

      {node.kind === "publicip" && (
        <p className="dim">
          Wire this to one machine. That machine's open ports are then published on this address instead of the
          network's shared one, without port translation.
        </p>
      )}

      <div style={{ marginTop: 22, paddingTop: 14, borderTop: "1px dashed var(--line)" }}>
        <button className="btn danger" onClick={onRemove}>
          Remove from canvas
        </button>
      </div>
    </aside>
  );
}
