import { Handle, Position, type NodeProps, type NodeTypes } from "reactflow";
import { KindIcon, KIND_NAME } from "../lib/icons";
import { ACTION_MARK, ACTION_WORD } from "../lib/plan";
import { formatPort, type PlateData } from "../lib/topology";

/** Every node is a symbol on the sheet: an icon for its kind, a name, a
 * lamp once it exists, and for machines a strip of open ports. While a plan
 * is under review, each part also carries a revision mark saying what the
 * plan does to it. */

function lampFor(state?: string): string {
  if (!state) return "";
  if (state === "Running") return "ok";
  if (state === "Stopped" || state === "Missing" || state === "Error") return "bad";
  return "busy";
}

function Head({ data }: { data: PlateData }) {
  const findings = data.findings ?? [];
  const deny = findings.some((f) => f.severity === "deny");
  return (
    <div className="plate-head">
      <span className="plate-icon" title={KIND_NAME[data.kind]}>
        <KindIcon kind={data.kind} />
      </span>
      <span className="plate-name">{data.kind === "internet" ? "Internet" : data.name}</span>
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
      <Head data={data} />
      <div className="plate-body">
        {data.live?.ip && <span className="code">{data.live.ip}</span>}
        <span>{data.service_offering ?? "Default size"}</span>
        {data.init && data.init !== "none" ? <span>Installs {data.init}</span> : null}
        {data.disk_size_gb ? <span>{data.disk_size_gb} GB data disk</span> : null}
      </div>
      <div className="ports">
        {ports.length === 0 ? (
          <span className="chip none">No open ports</span>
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
      <Head data={data} />
      <div className="plate-body">
        <span className="code">{data.cidr}</span>
        {data.live?.address ? (
          <span>
            Public <span className="code">{data.live.address}</span>
          </span>
        ) : (
          <span>Isolated</span>
        )}
      </div>
      <Out />
    </div>
  );
}

function Internet({ data, selected }: NodeProps<PlateData>) {
  return (
    <div className={frame("internet", data, selected)}>
      <Head data={data} />
      <div className="plate-body">
        <span>Outbound traffic and public addresses</span>
      </div>
      <Out />
    </div>
  );
}

function Balancer({ data, selected }: NodeProps<PlateData>) {
  return (
    <div className={frame("loadbalancer", data, selected)}>
      <In />
      <Head data={data} />
      <div className="plate-body">
        {data.live?.address && <span className="code">{data.live.address}</span>}
        <span>Spreads by {data.algorithm}</span>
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
      <Head data={data} />
      <div className="plate-body">
        {data.live?.address ? <span className="code">{data.live.address}</span> : null}
        <span>One to one onto its machine</span>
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
