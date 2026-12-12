import type {
  AuditEvent,
  Catalog,
  CheckResult,
  Cloud,
  Job,
  Layout,
  Machine,
  Me,
  Overview,
  Project,
  Provider,
  ProviderId,
  Topology,
  Validation,
} from "../types/topology";

const BASE = import.meta.env.VITE_API_URL ?? "http://localhost:8000";
const TOKEN_KEY = "cloudstack-dc.token";

let token: string | null = null;
let onSignedOut: () => void = () => {};

try {
  token = sessionStorage.getItem(TOKEN_KEY);
} catch {
  /* storage can be unavailable; the session then lasts until reload */
}

export function setToken(value: string | null): void {
  token = value;
  try {
    if (value) sessionStorage.setItem(TOKEN_KEY, value);
    else sessionStorage.removeItem(TOKEN_KEY);
  } catch {
    /* see above */
  }
}

export const hasToken = () => token !== null;
export const whenSignedOut = (fn: () => void) => {
  onSignedOut = fn;
};

export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
    public findings: Validation["findings"] = [],
  ) {
    super(message);
  }
}

/** The API answers errors as {detail: string} or, for policy, as
 * {detail: {message, findings}}. Both become one readable sentence. */
export function parseError(status: number, body: string): ApiError {
  try {
    const { detail } = JSON.parse(body);
    if (typeof detail === "string") return new ApiError(detail, status);
    if (detail?.message) return new ApiError(detail.message, status, detail.findings ?? []);
  } catch {
    /* not JSON */
  }
  return new ApiError(body || `request failed (${status})`, status);
}

async function req<T>(path: string, init: RequestInit = {}): Promise<T> {
  const headers: Record<string, string> = { "content-type": "application/json" };
  if (token) headers.Authorization = `Bearer ${token}`;
  let res: Response;
  try {
    res = await fetch(`${BASE}${path}`, { ...init, headers });
  } catch {
    throw new ApiError("Cannot reach the portal API. Check that it is running.", 0);
  }
  if (res.status === 401 && path !== "/auth/login") {
    setToken(null);
    onSignedOut();
  }
  if (!res.ok) throw parseError(res.status, await res.text());
  return (await res.json()) as T;
}

const json = (method: string, body?: unknown): RequestInit => ({
  method,
  body: body === undefined ? undefined : JSON.stringify(body),
});

export interface ProjectBody {
  name: string;
  topology: Topology;
  layout: Layout;
  ttl_hours?: number;
  cloud_id?: string;
}

export const api = {
  health: () => req<{ dry_run: boolean; zone: string }>("/health"),
  login: (username: string, password: string) =>
    req<{ token: string; user: Me }>("/auth/login", json("POST", { username, password })),
  me: () => req<Me>("/me"),
  setSshKey: (public_key: string) => req<Me>("/me/ssh-key", json("PUT", { public_key })),
  catalog: () => req<Catalog>("/catalog"),
  validate: (topology: Topology, project_id?: string) =>
    req<Validation>("/validate", json("POST", { topology, project_id })),

  projects: (scope: "mine" | "all" = "mine") => req<Project[]>(`/projects?scope=${scope}`),
  project: (id: string) => req<Project>(`/projects/${id}`),
  createProject: (body: ProjectBody) => req<Project>("/projects", json("POST", body)),
  updateProject: (id: string, body: ProjectBody) => req<Project>(`/projects/${id}`, json("PUT", body)),
  retryProject: (id: string) => req<Project>(`/projects/${id}/retry`, json("POST")),
  destroyProject: (id: string) => req<Project>(`/projects/${id}`, json("DELETE")),
  extendProject: (id: string, hours: number) => req<Project>(`/projects/${id}/extend`, json("POST", { hours })),
  terraform: (id: string) => req<Record<string, string>>(`/projects/${id}/terraform`),
  jobs: (id: string) => req<Job[]>(`/projects/${id}/jobs`),

  approve: (jobId: string) => req<Job>(`/jobs/${jobId}/approve`, json("POST")),
  cancel: (jobId: string) => req<Job>(`/jobs/${jobId}/cancel`, json("POST")),

  machines: (id: string) => req<Machine[]>(`/projects/${id}/vms`),
  machineAction: (id: string, name: string, action: "start" | "stop" | "reboot") =>
    req<{ state: string }>(`/projects/${id}/vms/${name}/${action}`, json("POST")),
  console: (id: string, name: string) => req<{ url: string }>(`/projects/${id}/vms/${name}/console`),

  audit: (projectId?: string) => req<AuditEvent[]>(`/audit${projectId ? `?project_id=${projectId}` : ""}`),
  overview: () => req<Overview>("/admin/overview"),

  providers: () => req<Provider[]>("/clouds/providers"),
  clouds: () => req<Cloud[]>("/clouds"),
  testCloud: (provider: ProviderId, values: Record<string, string>) =>
    req<CheckResult>("/clouds/test", json("POST", { provider, values })),
  connectCloud: (name: string, provider: ProviderId, values: Record<string, string>) =>
    req<Cloud>("/clouds", json("POST", { name, provider, values })),
  retestCloud: (id: string) => req<Cloud>(`/clouds/${id}/test`, json("POST")),
  removeCloud: (id: string) => req<{ removed: string }>(`/clouds/${id}`, json("DELETE")),
};

// ---- log stream ------------------------------------------------------------

export interface StreamEvent {
  event: string;
  id: string | null;
  data: string;
}

/** Split a chunk of text/event-stream into events. Returns the events that
 * are complete and whatever is left over for the next chunk. */
export function parseSse(buffer: string): { events: StreamEvent[]; rest: string } {
  const blocks = buffer.replace(/\r\n/g, "\n").split("\n\n");
  const rest = blocks.pop() ?? "";
  const events: StreamEvent[] = [];
  for (const block of blocks) {
    let event = "message";
    let id: string | null = null;
    const data: string[] = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) event = line.slice(6).trim();
      else if (line.startsWith("id:")) id = line.slice(3).trim();
      else if (line.startsWith("data:")) data.push(line.slice(5).replace(/^ /, ""));
    }
    if (data.length) events.push({ event, id, data: data.join("\n") });
  }
  return { events, rest };
}

/** Follow a job's log. EventSource cannot send an Authorization header, so
 * this reads the stream with fetch, which also keeps the token out of the
 * URL. If the connection drops it reconnects with Last-Event-ID and the
 * server sends only what was missed. Returns a function that stops it. */
export function followJob(jobId: string, onEvent: (e: StreamEvent) => void): () => void {
  const abort = new AbortController();
  let lastId: string | null = null;

  (async () => {
    for (let attempt = 0; attempt < 6 && !abort.signal.aborted; attempt += 1) {
      try {
        const headers: Record<string, string> = { Authorization: `Bearer ${token}` };
        if (lastId) headers["Last-Event-ID"] = lastId;
        const res = await fetch(`${BASE}/jobs/${jobId}/stream`, { headers, signal: abort.signal });
        if (!res.ok || !res.body) return;
        const reader = res.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          const parsed = parseSse(buffer + decoder.decode(value, { stream: true }));
          buffer = parsed.rest;
          for (const e of parsed.events) {
            if (e.id) lastId = e.id;
            onEvent(e);
            if (e.event === "end") return;
          }
        }
      } catch {
        if (abort.signal.aborted) return;
      }
      await new Promise((r) => setTimeout(r, 500 * (attempt + 1)));
    }
  })();

  return () => abort.abort();
}
