"use client";
import { useEffect, useState } from "react";
import { api } from "./api";
import { attempt, useApi } from "./use";

export default function Receptionist() {
  const { data, error, load } = useApi("/api/receptionist");
  const [form, setForm] = useState({ name: "", phone: "" });
  useEffect(() => { if (data) setForm(data); }, [data]);
  return (
    <form className="card form" onSubmit={async (e) => {
      e.preventDefault();
      if (await attempt(() => api("/api/receptionist", "PUT", form))) { load(); alert("Saved"); }
    }}>
      <h2>Receptionist</h2>
      <p>The number Preshita transfers a call to.</p>
      {error && <p className="warn">{error}</p>}
      <label>Name<input value={form.name} onChange={(e) => setForm({ ...form, name: e.target.value })} /></label>
      <label>Mobile number<input value={form.phone} required onChange={(e) => setForm({ ...form, phone: e.target.value })} /></label>
      <div className="row">
        <button className="primary">Save</button>
        <button type="button" onClick={async () => {
          if (await attempt(() => api("/api/receptionist", "DELETE"))) load();
        }}>Remove</button>
      </div>
    </form>
  );
}
