// Mirrors backend/app/schema.py. The backend is the authority. These types
// exist so the canvas can refuse an illegal cable before anything is sent.

export type NodeKind = "vm" | "network" | "internet" | "publicip" | "loadbalancer";
export type InitPreset = "none" | "nginx" | "docker" | "postgres";

export interface PortRule {
  protocol: "tcp" | "udp";
  public_port: number;
  private_port: number;
  cidr: string;
}

export interface TopologyNode {
  id: string;
  kind: NodeKind;
  name: string;
  template?: string | null;
  service_offering?: string | null;
  disk_size_gb?: number | null;
  init?: InitPreset;
  ports?: PortRule[];
  cidr?: string;
  network_offering?: string | null;
  algorithm?: "roundrobin" | "leastconn" | "source";
  public_port?: number;
  private_port?: number;
}

export interface TopologyEdge {
  id: string;
  source: string;
  target: string;
}

export interface Topology {
  nodes: TopologyNode[];
  edges: TopologyEdge[];
}

export type Layout = Record<string, { x: number; y: number }>;

export interface Finding {
  rule: string;
  severity: "deny" | "warn";
  message: string;
  node_id: string | null;
}

export type Counts = Record<"machines" | "networks" | "public_ips" | "disk_gb", number>;

export interface Validation {
  valid: boolean;
  errors: string[];
  findings: Finding[];
  usage: Partial<Counts>;
  quota: Partial<Counts>;
}

export type Action = "create" | "update" | "replace" | "delete";

export interface Plan {
  counts: Record<Action, number>;
  changes: { address: string; action: Action }[];
  empty: boolean;
}

export type JobStatus =
  | "queued"
  | "planning"
  | "awaiting_approval"
  | "approved"
  | "applying"
  | "reconciling"
  | "succeeded"
  | "failed"
  | "cancelled";

export interface Job {
  id: string;
  project_id: string;
  kind: "deploy" | "destroy";
  status: JobStatus;
  requested_by: string;
  plan: Plan | null;
  plan_sha256: string;
  error: string;
  created_at: string;
  finished_at: string | null;
}

export type ProjectStatus =
  | "draft"
  | "planning"
  | "awaiting_approval"
  | "applying"
  | "running"
  | "failed"
  | "destroying"
  | "destroyed";

export interface Endpoint {
  target: string;
  protocol: string;
  address: string;
  port: number;
  hint: string;
}

export interface Outputs {
  machines?: Record<string, { id: string; ip: string }>;
  networks?: Record<string, string>;
  public_ips?: Record<string, { id: string; address: string }>;
  static_nats?: Record<string, { address: string; machine: string }>;
  endpoints?: Endpoint[];
}

/** Where a project lives, as anyone choosing a cloud sees it. */
export interface CloudSummary {
  id: string;
  name: string;
  provider: ProviderId;
  provider_label: string;
  region: string;
  deployable: boolean;
  builtin: boolean;
}

export type ProviderId = "cloudstack" | "openstack" | "proxmox" | "aws";

export interface ProviderField {
  key: string;
  label: string;
  kind: "endpoint" | "region" | "setting" | "secret";
  required: boolean;
  placeholder: string;
  help: string;
}

export interface Provider {
  id: ProviderId;
  label: string;
  summary: string;
  deploys: boolean;
  region_label: string;
  fields: ProviderField[];
}

export type CheckState = "connected" | "failed" | "next_release" | "untested";

export interface CheckResult {
  ok: boolean | null;
  state: Exclude<CheckState, "untested">;
  message: string;
  zones: string[];
}

/** A connected cloud, as admins see it. Secrets are only named, never sent. */
export interface Cloud extends CloudSummary {
  endpoint: string;
  region_label: string;
  settings: Record<string, string>;
  secrets_set: string[];
  created_by: string;
  created_at: string;
  check: { ok: boolean | null; state: CheckState; message: string; at: string | null };
  projects: number;
}

export interface Project {
  id: string;
  owner: string;
  name: string;
  cloud: CloudSummary;
  status: ProjectStatus;
  topology: Topology;
  applied_topology: Topology | null;
  layout: Layout;
  outputs: Outputs;
  ttl_hours: number;
  expires_at: string | null;
  created_at: string;
  updated_at: string;
  job: Job | null;
}

export interface Machine {
  name: string;
  id: string;
  ip: string;
  state: string;
}

export interface Me {
  username: string;
  role: "member" | "admin";
  has_ssh_key: boolean;
  ssh_public_key: string;
  cloudstack_account: string | null;
  usage: Counts;
  quota: Partial<Counts>;
}

export interface StarterTemplate {
  id: string;
  title: string;
  description: string;
  topology: Topology;
  layout: Layout;
}

export interface Catalog {
  dry_run: boolean;
  zone: string;
  clouds: CloudSummary[];
  defaults: { template: string; service_offering: string };
  templates: StarterTemplate[];
  presets: { id: InitPreset; label: string }[];
  policy: {
    limits: Record<string, number>;
    quota: Partial<Counts>;
    ttl: { default_hours: number; max_hours: number };
    allowed: { service_offerings?: string[]; templates?: string[] };
    exposure: Record<string, unknown>;
  };
}

export interface AuditEvent {
  id: number;
  at: string;
  actor: string;
  action: string;
  project_id: string | null;
  detail: Record<string, unknown>;
}

export interface Overview {
  users: { username: string; role: string; cloudstack_account: string | null; usage: Counts; quota: Partial<Counts> }[];
  projects: Record<string, number>;
  jobs: Record<string, number>;
}
