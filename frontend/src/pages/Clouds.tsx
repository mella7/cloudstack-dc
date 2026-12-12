import { Cloud as CloudIcon, CloudCog, Layers, Plus, RefreshCw, ServerCog, Trash2, type LucideIcon } from "lucide-react";
import { useCallback, useEffect, useMemo, useState, type FormEvent } from "react";
import { Dialog } from "../components/Bits";
import { api } from "../lib/api";
import { ICON } from "../lib/icons";
import { clock } from "../lib/words";
import type { CheckResult, CheckState, Cloud, Provider, ProviderId } from "../types/topology";

/** Generic marks, one per provider, from the same icon set as the rest of
 * the portal. The provider's name always sits next to it. */
export const PROVIDER_ICON: Record<ProviderId, LucideIcon> = {
  cloudstack: CloudIcon,
  openstack: Layers,
  proxmox: ServerCog,
  aws: CloudCog,
};

const LAMP: Record<CheckState, string> = { connected: "ok", failed: "bad", next_release: "wait", untested: "" };

const STATE_WORDS: Record<CheckState, string> = {
  connected: "Connected",
  failed: "Connection failed",
  next_release: "Next release",
  untested: "Not checked yet",
};

function Status({ state, message }: { state: CheckState; message?: string }) {
  return (
    <span className="cloud-state" title={message}>
      <span className={`lamp ${LAMP[state]}`} />
      {STATE_WORDS[state]}
    </span>
  );
}

/** Admins connect the clouds projects can run on. Everyone else only ever
 * sees the list, when they pick where a project goes. */
export default function Clouds({ onChanged }: { onChanged: () => void }) {
  const [clouds, setClouds] = useState<Cloud[] | null>(null);
  const [providers, setProviders] = useState<Provider[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [connecting, setConnecting] = useState(false);
  const [busy, setBusy] = useState<string | null>(null);
  const [removing, setRemoving] = useState<Cloud | null>(null);

  const load = useCallback(() => {
    api
      .clouds()
      .then((c) => (setClouds(c), setError(null)))
      .catch((e) => setError(e.message));
  }, []);

  useEffect(() => {
    load();
    api.providers().then(setProviders).catch(() => undefined);
  }, [load]);

  const retest = async (cloud: Cloud) => {
    setBusy(cloud.id);
    try {
      await api.retestCloud(cloud.id);
      load();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  const remove = async (cloud: Cloud) => {
    setBusy(cloud.id);
    try {
      await api.removeCloud(cloud.id);
      setRemoving(null);
      load();
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };

  return (
    <main className="page">
      <div className="page-head">
        <div>
          <h1>Clouds</h1>
          <p className="page-lead">
            Where projects can run. Each cloud keeps its own admin key, and every deploy runs with the user's own account
            on that cloud.
          </p>
        </div>
        <span className="spacer" />
        <button className="btn primary" onClick={() => setConnecting(true)} disabled={providers.length === 0}>
          <Plus {...ICON} />
          Connect a cloud
        </button>
      </div>

      {error && <p className="notice">{error}</p>}
      {clouds === null && !error && <p className="dim">Loading</p>}

      {clouds && (
        <ul className="register clouds" aria-label="Connected clouds">
          <li className="cloud-row head" aria-hidden="true">
            <span>Name</span>
            <span className="wide">Endpoint</span>
            <span>Where</span>
            <span>Status</span>
            <span className="num">Projects</span>
            <span />
          </li>
          {clouds.map((c) => {
            const Icon = PROVIDER_ICON[c.provider] ?? CloudIcon;
            return (
              <li key={c.id}>
                <div className="cloud-row">
                  <span className="who">
                    <span className="name with-icon">
                      <Icon {...ICON} />
                      {c.name}
                    </span>
                    <span className="meta">
                      {c.provider_label}
                      {c.builtin ? ", from the server configuration" : `, connected by ${c.created_by}`}
                    </span>
                  </span>
                  <span className="wide">{c.endpoint ? <code>{c.endpoint}</code> : <span className="meta">Default endpoint</span>}</span>
                  <span>
                    <span className="meta">{c.region_label} </span>
                    {c.region}
                  </span>
                  <span className="cloud-check">
                    <Status state={c.check.state} message={c.check.message} />
                    {c.check.at && <span className="meta">{clock(c.check.at)}</span>}
                  </span>
                  <span className="num">{c.projects}</span>
                  <span className="cloud-actions">
                    <button className="btn small" disabled={busy === c.id} onClick={() => retest(c)}>
                      <RefreshCw {...ICON} />
                      Test
                    </button>
                    {!c.builtin && (
                      <button
                        className="btn small ghost danger icon-only"
                        disabled={busy === c.id || c.projects > 0}
                        title={c.projects > 0 ? "Destroy its projects first" : `Remove ${c.name}`}
                        aria-label={`Remove ${c.name}`}
                        onClick={() => setRemoving(c)}
                      >
                        <Trash2 {...ICON} />
                      </button>
                    )}
                  </span>
                </div>
                {c.check.message && c.check.state !== "connected" && <p className="cloud-message">{c.check.message}</p>}
              </li>
            );
          })}
        </ul>
      )}

      {connecting && (
        <ConnectDialog
          providers={providers}
          taken={(clouds ?? []).map((c) => c.name)}
          onClose={() => setConnecting(false)}
          onSaved={() => {
            setConnecting(false);
            load();
            onChanged();
          }}
        />
      )}

      {removing && (
        <Dialog
          title={`Remove ${removing.name}`}
          lead="The portal forgets this connection and its users' keys for it. Nothing on the cloud itself is deleted."
          onClose={() => setRemoving(null)}
        >
          <div className="dialog-foot">
            <button className="btn" onClick={() => setRemoving(null)}>
              Keep it
            </button>
            <button className="btn danger" disabled={busy === removing.id} onClick={() => remove(removing)}>
              Remove cloud
            </button>
          </div>
        </Dialog>
      )}
    </main>
  );
}

export function ConnectDialog({
  providers,
  taken,
  onClose,
  onSaved,
}: {
  providers: Provider[];
  taken: string[];
  onClose: () => void;
  onSaved: () => void;
}) {
  const [providerId, setProviderId] = useState<ProviderId>(providers[0]?.id ?? "cloudstack");
  const [name, setName] = useState("");
  const [values, setValues] = useState<Record<string, string>>({});
  const [result, setResult] = useState<CheckResult | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const provider = useMemo(() => providers.find((p) => p.id === providerId) ?? providers[0], [providers, providerId]);
  const essential = provider.fields.filter((f) => f.required);
  const optional = provider.fields.filter((f) => !f.required);
  const missing = essential.some((f) => !(values[f.key] ?? "").trim());
  const nameTaken = taken.includes(name.trim());

  const pick = (id: ProviderId) => {
    setProviderId(id);
    setValues({});
    setResult(null);
    setError(null);
  };

  const set = (key: string, value: string) => {
    setValues((current) => ({ ...current, [key]: value }));
    setResult(null);
  };

  const run = async (fn: () => Promise<void>) => {
    setBusy(true);
    setError(null);
    try {
      await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };

  const test = () => run(async () => setResult(await api.testCloud(provider.id, values)));
  const save = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await api.connectCloud(name.trim(), provider.id, values);
      onSaved();
    });
  };

  const field = (f: Provider["fields"][number]) => (
    <div className="field" key={f.key}>
      <label htmlFor={`c-${f.key}`}>{f.label}</label>
      <input
        id={`c-${f.key}`}
        className={`input${f.kind === "endpoint" || f.kind === "secret" ? " code" : ""}`}
        type={f.kind === "secret" ? "password" : "text"}
        autoComplete={f.kind === "secret" ? "new-password" : "off"}
        spellCheck={false}
        placeholder={f.placeholder}
        value={values[f.key] ?? ""}
        onChange={(e) => set(f.key, e.target.value)}
      />
      {f.help && <span className="hint">{f.help}</span>}
    </div>
  );

  return (
    <Dialog title="Connect a cloud" lead="Pick where projects should be able to run, then fill in how to reach it." wide onClose={onClose}>
      <form onSubmit={save} className="connect">
        <fieldset className="provider-pick">
          <legend className="sr-only">Provider</legend>
          {providers.map((p) => {
            const Icon = PROVIDER_ICON[p.id] ?? CloudIcon;
            return (
              <label key={p.id} className={`provider${p.id === provider.id ? " picked" : ""}`}>
                <input type="radio" name="provider" value={p.id} checked={p.id === provider.id} onChange={() => pick(p.id)} />
                <Icon {...ICON} />
                <span className="provider-text">
                  <span className="provider-name">{p.label}</span>
                  <span className="provider-summary">{p.summary}</span>
                </span>
              </label>
            );
          })}
        </fieldset>

        <div className="connect-fields">
          <div className="field">
            <label htmlFor="c-name">Name in the portal</label>
            <input
              id="c-name"
              className="input"
              placeholder={provider.id === "aws" ? "aws-frankfurt" : "datacenter-1"}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
            {nameTaken && <span className="hint warn-text">A cloud with this name is already connected.</span>}
          </div>
          <div className="field-grid">{essential.map(field)}</div>
          {optional.length > 0 && (
            <details className="more">
              <summary>More settings</summary>
              <div className="field-grid">{optional.map(field)}</div>
            </details>
          )}
        </div>

        {error && <p className="notice">{error}</p>}
        {result && (
          <p className={`check-result ${result.state}`} role="status">
            <span className={`lamp ${LAMP[result.state]}`} />
            <span>{result.message}</span>
          </p>
        )}

        <div className="dialog-foot">
          <button type="button" className="btn" onClick={onClose}>
            Cancel
          </button>
          <span className="spacer" />
          <button type="button" className="btn" disabled={busy || missing} onClick={test}>
            Test connection
          </button>
          <button className="btn primary" disabled={busy || missing || !name.trim() || nameTaken}>
            {busy ? "Working" : "Save connection"}
          </button>
        </div>
      </form>
    </Dialog>
  );
}
