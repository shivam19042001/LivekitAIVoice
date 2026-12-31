"use client";
import { useState } from "react";
import { api } from "./api";
import { attempt, useApi } from "./use";

const blank = { id: "", name: "", phone: "" };

export function Contacts({ onCall }) {
  const { data, error, load } = useApi("/api/contacts");
  const [form, setForm] = useState(blank);
  const [search, setSearch] = useState("");
  const rows = (data || []).filter((c) => (c.name + c.phone).toLowerCase().includes(search.toLowerCase()));

  async function save(e) {
    e.preventDefault();
    const body = { name: form.name, phone: form.phone };
    const ok = await attempt(() =>
      form.id ? api("/api/contacts/" + form.id, "PUT", body) : api("/api/contacts", "POST", body));
    if (ok) { setForm(blank); load(); }
  }

  async function remove(c) {
    if (confirm("Delete " + c.name + "?") && (await attempt(() => api("/api/contacts/" + c.id, "DELETE")))) load();
  }

  return (
    <>
      <form className="card row" onSubmit={save}>
        <input placeholder="Name" value={form.name} required onChange={(e) => setForm({ ...form, name: e.target.value })} />
        <input placeholder="Mobile number" value={form.phone} required onChange={(e) => setForm({ ...form, phone: e.target.value })} />
        <button className="primary">{form.id ? "Save" : "Add"}</button>
        {form.id && <button type="button" onClick={() => setForm(blank)}>Cancel</button>}
      </form>
      <input placeholder="Search" value={search} onChange={(e) => setSearch(e.target.value)} />
      {error && <p className="warn">{error}</p>}
      <div className="table"><table>
        <thead><tr><th>Name</th><th>Phone</th><th>Actions</th></tr></thead>
        <tbody>
          {rows.map((c) => (
            <tr key={c.id}>
              <td>{c.name}</td>
              <td><a href={"tel:+91" + c.phone}>{c.phone}</a></td>
              <td className="row">
                <button onClick={() => onCall(c)}>Call</button>
                <button onClick={() => setForm(c)}>Edit</button>
                <button onClick={() => remove(c)}>Delete</button>
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
    </>
  );
}

export function Scheduling({ initial }) {
  const { data } = useApi("/api/contacts");
  const [form, setForm] = useState({ name: initial?.name || "", phone: initial?.phone || "", message: "" });
  const [done, setDone] = useState("");

  function setName(name) {
    const match = (data || []).find((c) => c.name === name);
    setForm({ ...form, name, phone: match ? match.phone : form.phone });
  }

  return (
    <form className="card form" onSubmit={async (e) => {
      e.preventDefault();
      setDone("");
      if (await attempt(() => api("/api/call", "POST", form))) setDone("Calling " + form.phone + "…");
    }}>
      <h2>Call Scheduling</h2>
      <p>Places a real phone call at once, through Vobiz. To try the agent without Vobiz, use Test Call.</p>
      <label>Name<input list="people" value={form.name} onChange={(e) => setName(e.target.value)} /></label>
      <datalist id="people">{(data || []).map((c) => <option key={c.id} value={c.name} />)}</datalist>
      <label>Mobile number<input value={form.phone} required onChange={(e) => setForm({ ...form, phone: e.target.value })} /></label>
      <label>Opening message (optional)<textarea value={form.message} onChange={(e) => setForm({ ...form, message: e.target.value })} /></label>
      <button className="primary">Call now</button>
      {done && <p>{done}</p>}
    </form>
  );
}
