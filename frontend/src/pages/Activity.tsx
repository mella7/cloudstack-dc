import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { AuditEvent, Me, Overview } from "../types/topology";

/** Everyone sees their own trail. Instructors also see the whole lab:
 * who holds what against their quota, and every action taken. */
export default function Activity({ me }: { me: Me }) {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [overview, setOverview] = useState<Overview | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api.audit().then(setEvents).catch((e) => setError(e.message));
    if (me.role === "instructor") api.overview().then(setOverview).catch(() => undefined);
  }, [me.role]);

  return (
    <main className="page">
      {error && <p className="notice">{error}</p>}

      {overview && (
        <>
          <div className="page-head">
            <h1>Who holds what</h1>
          </div>
          <table className="table" style={{ marginBottom: 34 }}>
            <thead>
              <tr>
                <th>User</th>
                <th>Role</th>
                <th>CloudStack account</th>
                <th>Machines</th>
                <th>Networks</th>
                <th>Addresses</th>
                <th>Disk, GB</th>
              </tr>
            </thead>
            <tbody>
              {overview.users.map((u) => (
                <tr key={u.username}>
                  <td>{u.username}</td>
                  <td>{u.role}</td>
                  <td>{u.cloudstack_account ?? "not created yet"}</td>
                  <td>
                    {u.usage.machines} / {u.quota.machines}
                  </td>
                  <td>
                    {u.usage.networks} / {u.quota.networks}
                  </td>
                  <td>
                    {u.usage.public_ips} / {u.quota.public_ips}
                  </td>
                  <td>
                    {u.usage.disk_gb} / {u.quota.disk_gb}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}

      <div className="page-head">
        <h1>{me.role === "instructor" ? "Everything that happened" : "Your activity"}</h1>
      </div>
      <table className="table">
        <thead>
          <tr>
            <th>When</th>
            <th>Who</th>
            <th>What</th>
            <th>Detail</th>
          </tr>
        </thead>
        <tbody>
          {events.map((e) => (
            <tr key={e.id}>
              <td>{new Date(e.at).toLocaleString()}</td>
              <td>{e.actor}</td>
              <td>{e.action}</td>
              <td className="dim">
                {Object.entries(e.detail)
                  .filter(([k]) => k !== "job")
                  .map(([k, v]) => `${k}=${Array.isArray(v) ? v.join(",") : String(v)}`)
                  .join("  ")}
              </td>
            </tr>
          ))}
          {events.length === 0 && (
            <tr>
              <td colSpan={4} className="dim">
                Nothing recorded yet.
              </td>
            </tr>
          )}
        </tbody>
      </table>
    </main>
  );
}
