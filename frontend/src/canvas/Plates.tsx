import { Handle, Position, type NodeProps, type NodeTypes } from "reactflow";
import { ACTION_MARK, ACTION_WORD } from "../lib/plan";
import { formatPort, type PlateData } from "../lib/topology";

/** Every node is a faceplate: a silkscreened kind, a name, a lamp, and for
 * machines a strip of port chips along the bottom edge. While a plan is
 * under review, each plate also says what the plan does to it. */

function lampFor(state?: string): string {
  if (!state) return "";
  if (state === "Running") return "ok";
  if (state === "Stopped" || state === "Missing" || state === "Error") return "bad";
  return "busy";
}

function Head({ kind, data }: { kind: string; data: PlateData }) {
  const findings = data.findings ?? [];
  const deny = findings.some((f) => f.severity === "deny");
  return (
    <div className="plate-head">
      <span className="plate-kind">{kind}</span>
      <span className="plate-name">{data.kind === "internet" ? "" : data.name}</span>
      {findings.length > 0 && (
        <span className={`flag${deny ? " deny" : ""}`} title={findings.map((f) => f.message).join("\n")}>
          {findings.length}
        </span>
      )}
      {data.plan && (
        <span className={`plan-mark ${data.plan}`} title={`The plan will ${ACTION_WORD[data.plan]} this`}>
          {ACTION_MARK[data.plan]} {ACTION_WORD[data.plan]}
        </span>
      )}
      {data.live?.state && <span className={`lamp ${lampFor(data.live.state)}`} title={data.live.state} />}
    </div>
  );
}

function frame(kind: string, data: PlateData, selected: boolean): string {
  const findings = data.findings ?? [];
  const flag = findings.some((f) => f.severity === "deny") ? " flag-deny" : findings.length ? " flag-warn" : "";
  const plan = data.plan ? ` plan-${data.plan}` : "";
  return `plate ${kind}${selected ? " selected" : ""}${flag}${plan}${data.planFocus ? " plan-focus" : ""}`;
}

const In = () => <Handle type="target" position={Position.Left} />;
const Out = () => <Handle type="source" position={Position.Right} />;

function Machine({ data, selected }: NodeProps<PlateData>) {
  const ports = data.ports ?? [];
  return (
    <div className={frame("vm", data, selected)}>
      <In />
      <Head kind="machine" data={data} />
      <div className="plate-body">
        {data.live?.ip && <span className="strong">{data.live.ip}</span>}
        <span>{data.service_offering ?? "default size"}</span>
        {data.init && data.init !== "none" ? <span>first boot: {data.init}</span> : null}
        {data.disk_size_gb ? <span>+ {data.disk_size_gb} GB data disk</span> : null}
      </div>
      <div className="ports">
        {ports.length === 0 ? (
          <span className="chip none">no open ports</span>
        ) : (
          ports.map((p) => (
            <span className="chip" key={`${p.protocol}-${p.public_port}`} title={`from ${p.cidr}`}>
              {formatPort(p)}
            </span>
          ))
        )}
      </div>
      <Out />
    </div>
  );
}

function Network({ data, selected }: NodeProps<PlateData>) {
  return (
    <div className={frame("network", data, selected)}>
      <In />
      <Head kind="network" data={data} />
      <div className="plate-body">
        <span className="strong">{data.cidr}</span>
        {data.live?.address ? <span>public {data.live.address}</span> : <span>isolated</span>}
      </div>
      <Out />
    </div>
  );
}

function Internet({ data, selected }: NodeProps<PlateData>) {
  return (
    <div className={frame("internet", data, selected)}>
      <Head kind="internet" data={data} />
      <div className="plate-body">
        <span>outbound traffic and</span>
        <span>public addresses</span>
      </div>
      <Out />
    </div>
  );
}

function Balancer({ data, selected }: NodeProps<PlateData>) {
  return (
    <div className={frame("loadbalancer", data, selected)}>
      <In />
      <Head kind="balancer" data={data} />
      <div className="plate-body">
        {data.live?.address && <span className="strong">{data.live.address}</span>}
        <span>{data.algorithm}</span>
      </div>
      <div className="ports">
        <span className="chip">
          {data.public_port === data.private_port ? data.public_port : `${data.public_port}→${data.private_port}`}/tcp
        </span>
      </div>
      <Out />
    </div>
  );
}

function PublicIp({ data, selected }: NodeProps<PlateData>) {
  return (
    <div className={frame("publicip", data, selected)}>
      <In />
      <Head kind="public address" data={data} />
      <div className="plate-body">
        {data.live?.address ? <span className="strong">{data.live.address}</span> : null}
        <span>one to one onto its machine</span>
      </div>
    </div>
  );
}

export const plateTypes: NodeTypes = {
  vm: Machine,
  network: Network,
  internet: Internet,
  loadbalancer: Balancer,
  publicip: PublicIp,
};
