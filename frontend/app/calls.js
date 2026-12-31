"use client";
import { useState } from "react";
import { api } from "./api";
import { CallDetails, Panel } from "./panel";
import { CALL_TYPE, length, preview, when } from "./text";
import { attempt, useApi } from "./use";

const COLUMNS = ["When", "Type", "Client", "Phone", "Length", "Summary", "Booked", "Actions"];

export default function CallHistory() {
  const { data, error, load } = useApi("/api/calls", 60);
  const [page, setPage] = useState(0);
  const [low, setLow] = useState(false);
  const [open, setOpen] = useState(null);
  const all = data || [];
  const lowOnes = all.filter((c) => c.low_budget);
  const rows = low ? lowOnes : all;
  const pages = Math.max(1, Math.ceil(rows.length / 20));
  const current = Math.min(page, pages - 1);

  async function remove(c) {
    const sure = confirm("Delete this call? Appointments booked in it are hidden too. The dashboard cannot restore them.");
    if (sure && (await attempt(() => api("/api/calls?id=" + c.id, "DELETE")))) load();
  }

  return (
    <>
      <div className="row">
        <button onClick={load}>Refresh</button>
        <button className={low ? "active" : ""} onClick={() => { setLow(!low); setPage(0); }}>
          Low budget ({lowOnes.length})
        </button>
        <span>Last 30 days. A finished call can take a minute or two to appear.</span>
      </div>
      {error && <p className="warn">{error}</p>}
      <div className="table"><table>
        <thead><tr>{COLUMNS.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>
          {rows.slice(current * 20, current * 20 + 20).map((c) => (
            <tr key={c.id} className="click" onClick={() => setOpen(c)}>
              <td>{when(c.start)}</td>
              <td>{CALL_TYPE[c.direction]}{c.agent !== "main" && " · " + c.agent}</td>
              <td>{c.name}</td>
              <td>{c.phone}</td>
              <td>{length(c.duration)}</td>
              <td>{preview(c.summary, 60)}</td>
              <td>{c.appointments.map((a) => a.date + " " + (a.time || "pending")).join(", ")}</td>
              <td onClick={(e) => e.stopPropagation()}><button onClick={() => remove(c)}>Delete</button></td>
            </tr>
          ))}
        </tbody>
      </table></div>
      <div className="row">
        <button disabled={current === 0} onClick={() => setPage(current - 1)}>Previous</button>
        <span>Page {current + 1} of {pages}</span>
        <button disabled={current >= pages - 1} onClick={() => setPage(current + 1)}>Next</button>
      </div>
      {open && <Panel title={open.name || "Call"} onClose={() => setOpen(null)}><CallDetails call={open} /></Panel>}
    </>
  );
}
