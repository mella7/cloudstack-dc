import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { byDay, clock, describe, detailText, FAMILIES } from "../lib/words";
import type { AuditEvent, Counts, Me, Overview } from "../types/topology";

const USAGE: Array<[keyof Counts, string]> = [
  ["machines", "Machines"],
  ["networks", "Networks"],
  ["public_ips", "Addresses"],
  ["disk_gb", "Disk, GB"],
];

/** Everyone sees their own trail. Instructors also see the whole lab:
 * who holds what against their quota, and every action taken. */
export default function Activity({ me }: { me: Me }) {
  const [events, setEvents] = useState<AuditEvent[] | null>(null);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [family, setFamily] = useState("all");
  const [query, setQuery] = useState("");
  const [names, setNames] = useState<Map<string, string>>(new Map());

  useEffect(() => {
    api.audit().then(setEvents).catch((e) => setError(e.message));
    // Events carry a project id; the list gives it a name. Destroyed projects
    // are in the list too, so old events still read properly.
    api
      .projects(me.role === "instructor" ? "all" : "mine")
      .then((ps) => setNames(new Map(ps.map((p) => [p.id, p.name]))))
      .catch(() => undefined);
    if (me.role === "instructor") api.overview().then(setOverview).catch(() => undefined);
  }, [me.role]);

  const shown = useMemo(() => {
    const match = FAMILIES.find((f) => f.id === family)?.match ?? (() => true);
    const q = query.trim().toLowerCase();
    return (events ?? []).filter(
      (e) =>
        match(e.action) &&
        (!q || `${e.actor} ${describe(e)} ${detailText(e)} ${names.get(e.project_id ?? "") ?? ""}`.toLowerCase().includes(q)),
    );
  }, [events, family, query, names]);

  return (
    <main className="page">
      {error && <p className="notice">{error}</p>}

      {overview && (
        <section className="section">
          <div className="page-head">
            <h1>Who holds what</h1>
          </div>
          <table className="table">
            <thead>
              <tr>
                <th>User</th>
                <th>Role</th>
                <th>CloudStack account</th>
                {USAGE.map(([key, label]) => (
                  <th key={key} className="num">
                    {label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {overview.users.map((u) => (
                <tr key={u.username}>
                  <td>{u.username}</td>
                  <td className="dim">{u.role}</td>
                  <td className={u.cloudstack_account ? "" : "dim"}>{u.cloudstack_account ?? "not created yet"}</td>
                  {USAGE.map(([key]) => {
                    const held = u.usage[key] ?? 0;
                    const cap = u.quota[key];
                    return (
                      <td key={key} className={`num${cap !== undefined && held >= cap ? " full" : ""}`}>
                        {held}
                        <span className="dim"> / {cap ?? "-"}</span>
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      )}

      <section className="section">
        <div className="page-head">
          <h1>{me.role === "instructor" ? "Everything that happened" : "Activity"}</h1>
          <span className="spacer" />
          <div className="segmented" role="group" aria-label="Show">
            {FAMILIES.map((f) => (
              <button key={f.id} aria-pressed={family === f.id} onClick={() => setFamily(f.id)}>
                {f.label}
              </button>
            ))}
          </div>
          <input
            className="input w-filter"
            type="search"
            placeholder="Search events"
            aria-label="Filter events"
            value={query}
            onChange={(e) => setQuery(e.target.value)}
          />
        </div>

        {events === null && !error && <p className="dim">Loading</p>}
        {events !== null && shown.length === 0 && (
          <p className="dim">{events.length === 0 ? "Nothing recorded yet" : "No events match the filter"}</p>
        )}

        {byDay(shown).map((group) => (
          <div className="day" key={group.label}>
            <h2>{group.label}</h2>
            <ul className="events">
              {group.items.map((e) => (
                <li key={e.id} className={e.action.endsWith(".failed") || e.action === "policy.denied" ? "bad" : ""}>
                  <time dateTime={e.at} title={new Date(e.at).toLocaleString()}>
                    {clock(e.at)}
                  </time>
                  <span>
                    <span className="who">{e.actor}</span> {describe(e)}
                    {e.project_id && names.has(e.project_id) && <span className="project"> in {names.get(e.project_id)}</span>}
                  </span>
                  <span className="event-detail">{detailText(e)}</span>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </section>
    </main>
  );
}
