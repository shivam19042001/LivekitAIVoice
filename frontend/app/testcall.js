"use client";
import { Room, RoomEvent, Track } from "livekit-client";
import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { Panel } from "./panel";

// A live call with the agent through this browser's microphone.
export function LiveCall({ session, onClose }) {
  const [state, setState] = useState("Connecting…");
  const [lines, setLines] = useState({});
  const audio = useRef(null);

  useEffect(() => {
    const room = new Room();
    room.registerTextStreamHandler("lk.transcription", async (reader, from) => {
      const id = reader.info.attributes["lk.segment_id"] || reader.info.id;
      const mine = from.identity === room.localParticipant.identity;
      let text = "";
      for await (const chunk of reader) {
        text += chunk;
        setLines((old) => ({ ...old, [id]: { mine, text } }));
      }
    });
    room.on(RoomEvent.TrackSubscribed, (track) => {
      if (track.kind === Track.Kind.Audio) audio.current.appendChild(track.attach());
    });
    room.on(RoomEvent.ParticipantConnected, () => setState("Connected. Speak after Preshita's greeting."));
    room.on(RoomEvent.Disconnected, () => setState("Call ended."));
    (async () => {
      try {
        await room.connect(session.url, session.token);
        await room.localParticipant.setMicrophoneEnabled(true);
        await room.startAudio();
        setState(room.remoteParticipants.size
          ? "Connected. Speak after Preshita's greeting."
          : "Waiting for Preshita… (the agent worker must be running)");
      } catch (e) {
        setState("Could not start the call: " + e.message);
      }
    })();
    return () => { room.disconnect(); };
  }, [session]);

  return (
    <Panel title={session.title} onClose={onClose}>
      <p><b>{state}</b></p>
      <div ref={audio} />
      <div className="chat">
        {Object.entries(lines).map(([id, l]) => (
          <div key={id} className={"bubble " + (l.mine ? "user" : "assistant")}>
            <small>{l.mine ? "You" : "Preshita"}</small>
            {l.text}
          </div>
        ))}
      </div>
      <button className="primary" onClick={onClose}>Hang up</button>
    </Panel>
  );
}

export default function TestCall({ startCall }) {
  const [name, setName] = useState("");
  const [phone, setPhone] = useState("");
  return (
    <form
      className="card form"
      onSubmit={(e) => {
        e.preventDefault();
        startCall("Test call", () => api("/api/browser-call", "POST", { name, phone }));
      }}
    >
      <h2>Test Call</h2>
      <p>
        Talk to Preshita from this browser. No phone line is used. Bookings made here are real entries,
        marked “browser test”. To test a reminder or confirmation call, use “Call now (test)” on an appointment.
      </p>
      <label>Pretend caller's name (optional)<input value={name} onChange={(e) => setName(e.target.value)} /></label>
      <label>Pretend caller's number (optional)<input value={phone} inputMode="tel" onChange={(e) => setPhone(e.target.value)} /></label>
      <button className="primary">Start call</button>
    </form>
  );
}
