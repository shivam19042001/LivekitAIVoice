"use client";
import { useEffect, useState } from "react";
import { api, audioUrl } from "./api";
import { CALL_TYPE, length, rupees, when } from "./text";

export function Panel({ title, onClose, children }) {
  useEffect(() => {
    const key = (e) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  return (
    <div className="shade" onClick={onClose}>
      <aside onClick={(e) => e.stopPropagation()}>
        <div className="row between">
          <h2>{title}</h2>
          <button onClick={onClose}>Close</button>
        </div>
        {children}
      </aside>
    </div>
  );
}

export function CallDetails({ call }) {
  const [messages, setMessages] = useState(null);
  const [audio, setAudio] = useState("");
  const [problem, setProblem] = useState("");
  useEffect(() => {
    api("/api/calls/transcript?id=" + call.id).then((d) => setMessages(d.messages)).catch((e) => setProblem(e.message));
    if (call.has_recording)
      audioUrl("/api/calls/recording?id=" + call.id).then(setAudio).catch((e) => setProblem(e.message));
  }, [call.id, call.has_recording]);

  return (
    <section className="card">
      <p>
        <b>{when(call.start)}</b> · {CALL_TYPE[call.direction]}
        {call.agent !== "main" && " (" + (call.agent === "confirm" ? "confirmation" : "reminder") + ")"} ·{" "}
        {length(call.duration)} · {call.phone || "no number"}
        {call.booked_here && <span className="tag">Booking call</span>}
      </p>
      {call.low_budget && <p className="warn">Low budget mentioned: {rupees(call.low_budget)}</p>}
      <h3>Summary</h3>
      <p>{call.summary || "No summary."}</p>
      <h3>Recording</h3>
      {audio ? (
        <p>
          <audio controls src={audio} />
          <a href={audio} download={"call-" + call.id + ".ogg"}>Download</a>
        </p>
      ) : (
        <p>{call.has_recording ? "Loading…" : "No recording."}</p>
      )}
      {call.transferred && <p>Transferred to the receptionist. That conversation is not recorded.</p>}
      <h3>Transcript</h3>
      {problem && <p className="warn">{problem}</p>}
      <div className="chat">
        {(messages || []).map((m, i) => (
          <div key={i} className={"bubble " + m.role}>
            <small>{m.role === "assistant" ? "Preshita" : "Client"}</small>
            {m.content}
          </div>
        ))}
      </div>
    </section>
  );
}
