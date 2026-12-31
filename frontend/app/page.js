"use client";
import { useCallback, useEffect, useState } from "react";
import { api, password } from "./api";
import CallHistory from "./calls";
import { Contacts, Scheduling } from "./contacts";
import { CallDetails, Panel } from "./panel";
import Receptionist from "./receptionist";
import TestCall, { LiveCall } from "./testcall";
import { CALL_TYPE, REMINDER, STATUS, preview, rupees } from "./text";
import { attempt, useApi } from "./use";

const TABS = {
  appointments: "Appointments", test: "Test Call", scheduling: "Call Scheduling", contacts: "Contacts",
  receptionist: "Receptionist", history: "Call History", booking: "Booking", settings: "Studio Settings",
};

export default function Page() {
  const [signedIn, setSignedIn] = useState(false);
  useEffect(() => { if (password.get()) setSignedIn(true); }, []);
  return signedIn
    ? <Dashboard signOut={() => { password.clear(); setSignedIn(false); }} />
    : <SignIn done={() => setSignedIn(true)} />;
}

function Logo() {
  const [missing, setMissing] = useState(false);
  return missing
    ? <h1>Hedonfit</h1>
    : <img className="logo" src="/logo.png" alt="Hedonfit" onError={() => setMissing(true)} />;
}

function SignIn({ done }) {
  const [value, setValue] = useState("");
  const [error, setError] = useState("");
  return (
    <form className="card form signin" onSubmit={async (e) => {
      e.preventDefault();
      password.set(value);
      try { await api("/api/stats"); done(); }
      catch (err) { password.clear(); setError(err.message); }
    }}>
      <h1>Hedonfit</h1>
      <label>Password<input type="password" value={value} autoFocus onChange={(e) => setValue(e.target.value)} /></label>
      <button className="primary">Sign in</button>
      {error && <p className="warn">{error}</p>}
    </form>
  );
}

function Dashboard({ signOut }) {
  const [tab, setTab] = useState("appointments");
  const [contact, setContact] = useState(null);
  const [live, setLive] = useState(null);
  const stats = useApi("/api/stats", 10);
  const closeLive = useCallback(() => setLive(null), []);

  useEffect(() => {
    const read = () => setTab(TABS[location.hash.slice(1)] ? location.hash.slice(1) : "appointments");
    read();
    window.addEventListener("hashchange", read);
    return () => window.removeEventListener("hashchange", read);
  }, []);

  async function startCall(title, request) {
    await attempt(async () => setLive({ ...(await request()), title }));
  }

  return (
    <div className="shell">
      <nav>
        <Logo />
        {Object.entries(TABS).map(([key, label]) => (
          <a key={key} href={"#" + key} className={tab === key ? "active" : ""}>{label}</a>
        ))}
        <button onClick={signOut}>Sign out</button>
      </nav>
      <main>
        <Counts stats={stats.data} error={stats.error} />
        {tab === "appointments" && <Appointments testMode={stats.data?.test_mode} startCall={startCall} />}
        {tab === "test" && <TestCall startCall={startCall} />}
        {tab === "scheduling" && <Scheduling initial={contact} />}
        {tab === "contacts" && <Contacts onCall={(c) => { setContact(c); location.hash = "scheduling"; }} />}
        {tab === "receptionist" && <Receptionist />}
        {tab === "history" && <CallHistory />}
        {tab === "booking" && <Booking />}
        {tab === "settings" && <Settings />}
      </main>
      {live && <LiveCall session={live} onClose={closeLive} />}
    </div>
  );
}

function Counts({ stats, error }) {
  if (!stats) return <p className="warn">{error}</p>;
  const boxes = [["Today", stats.today], ["Upcoming", stats.upcoming], ["Total", stats.total],
    ["Booked by Preshita (AI)", stats.ai], ["Cancelled", stats.cancelled], ["No-shows", stats.no_show]];
  const bars = Object.entries(stats.by_occasion).sort((a, b) => b[1] - a[1]);
  const max = Math.max(1, ...bars.map((b) => b[1]));
  return (
    <>
      <div className="counts">
        {boxes.map(([label, n]) => <div key={label} className="card"><b>{n}</b>{label}</div>)}
      </div>
      <div className="card">
        <h3>Bookings by occasion</h3>
        {bars.length === 0 && <p>No bookings yet.</p>}
        {bars.map(([name, n]) => (
          <div key={name} className="bar"><span>{name}</span><i style={{ width: (n / max) * 60 + "%" }} />{n}</div>
        ))}
      </div>
    </>
  );
}

const HEADINGS = ["Date", "Time", "Type", "Client", "Phone", "Occasion", "Notes", "Reminder", "Status", "Actions"];

function Appointments({ testMode, startCall }) {
  const [filter, setFilter] = useState({ date: "", status: "", q: "" });
  const [openId, setOpenId] = useState("");
  const { data, error, load } = useApi("/api/appointments?" + new URLSearchParams(filter), 10);
  const open = (data || []).find((a) => a.id === openId);
  const today = () => new Date().toLocaleDateString("en-CA", { timeZone: "Asia/Kolkata" });
  const stop = (e) => e.stopPropagation();

  async function change(path, body) {
    await attempt(() => api("/api/appointments/" + path, "PATCH", body));
    load();
  }

  function reschedule(a) {
    const answer = prompt("New date and time (YYYY-MM-DD HH:MM)", a.date + " " + a.time);
    if (!answer) return;
    const [date, time] = answer.trim().split(/\s+/);
    change(a.id + "/reschedule", { date, time: time || "none" });
  }

  function note(a) {
    const notes = prompt("Note", a.notes);
    if (notes !== null) change(a.id + "/notes", { notes });
  }

  function testCall(a) {
    const kind = a.next_call.kind === "confirm" ? "Confirmation" : "Reminder";
    startCall(kind + " call to " + a.client_name,
      () => api("/api/scheduled-calls/" + a.next_call.id + "/run", "POST"));
  }

  return (
    <>
      <div className="row">
        <input type="date" value={filter.date} onChange={(e) => setFilter({ ...filter, date: e.target.value })} />
        <button onClick={() => setFilter({ ...filter, date: today() })}>Today</button>
        <select value={filter.status} onChange={(e) => setFilter({ ...filter, status: e.target.value })}>
          <option value="">All statuses</option>
          {Object.entries(STATUS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
        <input placeholder="Search name or phone" value={filter.q} onChange={(e) => setFilter({ ...filter, q: e.target.value })} />
        <button onClick={() => setFilter({ date: "", status: "", q: "" })}>Clear</button>
      </div>
      {error && <p className="warn">{error}</p>}
      <div className="table"><table>
        <thead><tr>{HEADINGS.map((h) => <th key={h}>{h}</th>)}</tr></thead>
        <tbody>
          {(data || []).map((a) => (
            <tr key={a.id} className="click" onClick={() => setOpenId(a.id)}>
              <td>{a.date}</td>
              <td>
                {a.time || "Pending"}
                {a.next_call?.kind === "confirm" && (
                  <small>{a.next_call.state === "requested" ? "Confirmation call in progress"
                    : "Confirmation call due " + a.next_call.due_at.replace("T", " ")}</small>
                )}
                {!a.time && a.low_budget && <small>Team to confirm</small>}
              </td>
              <td>{a.source === "voice_agent" ? CALL_TYPE[a.call_type] : "manually"}</td>
              <td>{a.client_name}{a.low_budget && <span className="flag">⚑ {rupees(a.low_budget)}</span>}</td>
              <td onClick={stop}><a href={"tel:+91" + a.phone}>{a.phone}</a></td>
              <td>{a.occasion}</td>
              <td>{preview(a.notes)}</td>
              <td onClick={stop}>
                {REMINDER[a.reminder]}
                {a.reminder === "set" && (
                  <input type="time" key={a.reminder_time} defaultValue={a.reminder_time}
                    onBlur={(e) => e.target.value && e.target.value !== a.reminder_time
                      && change(a.id + "/reminder-time", { time: e.target.value })} />
                )}
              </td>
              <td onClick={stop}>
                <select className={"status " + a.status} value={a.status}
                  onChange={(e) => change(a.id + "/status", { status: e.target.value })}>
                  {Object.entries(STATUS).map(([k, v]) => (
                    <option key={k} value={k}>{k === "cancelled" && a.cancelled_by === "client" ? "Cancelled by client" : v}</option>
                  ))}
                </select>
              </td>
              <td className="row" onClick={stop}>
                <button onClick={() => reschedule(a)}>Reschedule</button>
                <button onClick={() => note(a)}>Note</button>
                {testMode && a.next_call && <button onClick={() => testCall(a)}>Call now (test)</button>}
              </td>
            </tr>
          ))}
        </tbody>
      </table></div>
      {open && <AppointmentPanel a={open} onClose={() => setOpenId("")} />}
    </>
  );
}

function AppointmentPanel({ a, onClose }) {
  const { data, error } = useApi("/api/appointments/" + a.id + "/calls");
  return (
    <Panel title={a.client_name} onClose={onClose}>
      <p>{a.date} · {a.time || "time pending"} · {STATUS[a.status]} · {a.occasion}</p>
      <p><a href={"tel:+91" + a.phone}>{a.phone}</a></p>
      {a.notes && <p>{a.notes}</p>}
      {error && <p className="warn">{error}</p>}
      {data?.length === 0 && <p>No calls for this appointment.</p>}
      {(data || []).map((c) => <CallDetails key={c.id} call={c} />)}
    </Panel>
  );
}

function Booking() {
  const blank = { client_name: "", phone: "", date: "", time: "", occasion: "" };
  const [form, setForm] = useState(blank);
  const field = (key, label, type = "text", required = true) => (
    <label>{label}
      <input type={type} value={form[key]} required={required} onChange={(e) => setForm({ ...form, [key]: e.target.value })} />
    </label>
  );
  return (
    <form className="card form" onSubmit={async (e) => {
      e.preventDefault();
      if (await attempt(() => api("/api/appointments", "POST", form))) { setForm(blank); alert("Booked"); }
    }}>
      <h2>Booking</h2>
      {field("client_name", "Client name")}
      {field("phone", "Mobile", "tel")}
      {field("date", "Date", "date")}
      {field("time", "Time", "time")}
      {field("occasion", "Occasion", "text", false)}
      <button className="primary">Add appointment</button>
    </form>
  );
}

const FIELDS = [
  ["open", "Studio opens", "time", "The first appointment can start at this time."],
  ["close", "Studio closes", "time", "Every appointment must end by this time."],
  ["slot_minutes", "Slot length (minutes)", "number", "Length of one appointment, 15 or more."],
  ["capacity", "Clients per time slot", "number", "How many clients can be booked at the same time."],
  ["break_start", "Break starts", "time", "No appointments during the break. Optional."],
  ["break_end", "Break ends", "time", "Appointments start again from here."],
  ["pending_call_time", "Pending confirmation call time", "time", "When Preshita calls, on the day, clients who had no time."],
  ["reminder_time", "Reminder call time (default)", "time", "Used when a client asks for a reminder without naming a time."],
  ["retry_minutes", "Retry a missed confirmation call after (minutes)", "number", "1 to 720, same day, one retry."],
];
const DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];

function Settings() {
  const { data, error } = useApi("/api/settings");
  const [form, setForm] = useState(null);
  const [saved, setSaved] = useState("");
  useEffect(() => { if (data) setForm(data); }, [data]);
  if (!form) return <p className="warn">{error}</p>;
  const set = (key, value) => { setSaved(""); setForm((f) => ({ ...f, [key]: value })); };
  return (
    <form className="card form" onSubmit={async (e) => {
      e.preventDefault();
      if (await attempt(() => api("/api/settings", "PUT", form))) setSaved("Saved. Calls started from now use these.");
    }}>
      <h2>Studio Settings</h2>
      <p>These rules apply to the voice agent, manual bookings and rescheduling.</p>
      {FIELDS.map(([key, label, type, help]) => (
        <label key={key}>
          <span>{label} <abbr title={help} onClick={(e) => { e.preventDefault(); alert(help); }}>i</abbr></span>
          <input type={type} value={form[key]} onChange={(e) => set(key, e.target.value)} />
        </label>
      ))}
      <button type="button" onClick={() => { set("break_start", ""); set("break_end", ""); }}>Clear break time</button>
      <fieldset>
        <legend>Open days</legend>
        {DAYS.map((d, i) => (
          <label key={d} className="check">
            <input type="checkbox" checked={form.days.includes(i)}
              onChange={(e) => set("days", e.target.checked ? [...form.days, i] : form.days.filter((x) => x !== i))} />
            {d}
          </label>
        ))}
      </fieldset>
      <button className="primary">Save</button>
      {saved && <p>{saved}</p>}
    </form>
  );
}
