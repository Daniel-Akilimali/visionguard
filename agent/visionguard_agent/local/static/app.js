"use strict";
const $ = (id) => document.getElementById(id);
const NAMES = {FACE_DETECTED: "Face detected", FACE_NOT_DETECTED: "Face not visible", HEAD_TURN_LEFT: "Head turned left",
  HEAD_TURN_RIGHT: "Head turned right", HEAD_DOWN: "Head down", HEAD_UP: "Head up", LOOKING_AWAY: "Looking away",
  MULTIPLE_FACES: "Multiple faces", PHONE_DETECTED: "Phone visible", CAMERA_DISCONNECTED: "Camera disconnected", MONITORING_INTERRUPTED: "Monitoring interrupted"};
const MODULES = {presence: "Presence", head_pose: "Head direction", gaze: "Approximate gaze", multiple_faces: "Number of faces", phone: "Mobile phones"};
const CLOUD = {unpaired: "Not paired", connecting: "Connecting", online: "Connected", offline: "Offline, saving locally"};
let state = null, streaming = false, lastNote = null, audio = null, eventKey = "";

function toast(text, severity = "yellow") {
  const el = document.createElement("div");
  el.className = `toast ${severity}`; el.textContent = text; $("toasts").append(el);
  setTimeout(() => el.remove(), 5000);
}
function beep(red) {
  try {
    audio ||= new AudioContext();
    const o = audio.createOscillator(), g = audio.createGain(), t = audio.currentTime;
    o.frequency.value = red ? 880 : 560; g.gain.setValueAtTime(0.08, t); g.gain.exponentialRampToValueAtTime(0.001, t + 0.25);
    o.connect(g).connect(audio.destination); o.start(t); o.stop(t + 0.26);
  } catch { /* sound is optional */ }
}
async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  const data = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(typeof data.detail === "string" ? data.detail : "That did not work. Check the values and try again");
  return data;
}
const act = (fn) => async (e) => {
  const b = e.currentTarget; if (b instanceof HTMLButtonElement) b.disabled = true;
  try { await fn(e); } catch (err) { toast(err.message, "red"); } finally { if (b instanceof HTMLButtonElement) b.disabled = b.id === "begin" && !$("consent").checked; }
};
async function loadCameras() {
  const {cameras, selected} = await api("/api/cameras");
  $("camera").replaceChildren(...cameras.map((c) => new Option(c.name, c.index, false, c.index === selected)));
  if (!cameras.length) $("camera").append(new Option("No camera found", ""));
}
async function loadEvents() {
  const events = await api("/api/events");
  $("timeline").replaceChildren(...events.slice(0, 60).map((ev) => {
    const li = document.createElement("li"), dot = document.createElement("i"), name = document.createElement("span"), time = document.createElement("time");
    dot.className = `s-${ev.severity}`; name.textContent = NAMES[ev.type] + (ev.type === "FACE_DETECTED" ? "" : ev.ended_at ? `, ${ev.duration_s.toFixed(1)} s` : ", ongoing");
    time.textContent = new Date(ev.started_at).toLocaleTimeString(); li.append(dot, name, time); return li;
  }));
  if (!events.length) { const li = document.createElement("li"); li.className = "none"; li.textContent = state?.session ? "Nothing observed yet." : "Observations appear here during a session."; $("timeline").append(li); }
}
function render(s) {
  state = s; const {live, session, cloud, request} = s, on = !!live;
  if (on !== streaming) {
    streaming = on; $("preview").hidden = !on; $("empty").hidden = on;
    if (on) $("preview").src = `/preview.mjpg?r=${Date.now()}`; else $("preview").removeAttribute("src");
  }
  $("recording").hidden = !session; $("start").hidden = !!session; $("running").hidden = !session;
  $("previewOff").hidden = !on || !!session; $("recalibrate").hidden = !on; $("camera").disabled = !!session;
  $("view").dataset.severity = session && live ? live.severity : "green";
  $("head").textContent = live?.head ?? "–"; $("gaze").textContent = live?.gaze ?? "–";
  $("faces").textContent = live?.faces ?? "–"; $("lighting").textContent = live?.lighting ?? "–";
  $("perf").textContent = live ? (live.error || `${live.fps.toFixed(0)} fps, ${live.frame_ms.toFixed(0)} ms per frame`) : "";
  $("profile").textContent = s.profile_name;
  $("consentCloud").textContent = cloud.url ? ` The observations are sent to ${cloud.organisation}.` : "";
  if (session) {
    $("runTitle").textContent = session.title || "Session running";
    const sec = Math.max(0, Math.floor((Date.now() - new Date(session.started_at)) / 1000));
    $("clock").textContent = [sec / 3600, (sec / 60) % 60, sec % 60].map((n) => String(Math.floor(n)).padStart(2, "0")).join(":");
    $("nY").textContent = live?.counts.yellow ?? 0; $("nR").textContent = live?.counts.red ?? 0;
    $("where").textContent = s.synced ? `Observations are sent to ${cloud.organisation || "the cloud"}.` : "This session stays on this computer.";
  }
  $("cloud").dataset.s = cloud.status; $("cloud").lastElementChild.textContent = CLOUD[cloud.status]; $("cloud").title = cloud.error || "";
  $("pairForm").hidden = !!cloud.url; $("paired").hidden = !cloud.url;
  if (cloud.url) { $("pOrg").textContent = cloud.organisation; $("pName").textContent = cloud.device_name; $("pUrl").textContent = cloud.url; $("pOut").textContent = `${cloud.outbox} records`; }
  if (request && !$("request").open) {
    $("rqOrg").textContent = request.organisation; $("rqBy").textContent = request.requested_by; $("rqTitle").textContent = request.title || "Untitled";
    $("rqProfile").textContent = request.profile_name; $("rqMesh").textContent = request.share_landmarks ? ", a live outline drawing of your face" : "";
    $("rqModules").textContent = Object.keys(MODULES).filter((k) => request.modules[k]).map((k) => MODULES[k]).join(", ");
    $("request").showModal(); beep(false);
  } else if (!request && $("request").open) $("request").close();
  const newest = s.notifications.at(-1)?.id ?? 0;
  if (lastNote !== null) for (const n of s.notifications) if (n.id > lastNote) { toast(NAMES[n.event.type] + (n.change === "escalated" ? " (continuing)" : ""), n.event.severity); beep(n.event.severity === "red"); }
  lastNote = newest;
  const key = `${session?.id}|${newest}|${JSON.stringify(live?.counts ?? {})}|${live?.status.split(":")[0]}`;
  if (key !== eventKey) { eventKey = key; loadEvents().catch(() => {}); }
}
function connect() {
  const ws = new WebSocket(`ws://${location.host}/ws/state`);
  ws.onmessage = (m) => render(JSON.parse(m.data));
  ws.onclose = () => { $("cloud").lastElementChild.textContent = "Agent stopped"; $("cloud").dataset.s = "offline"; $("recording").hidden = true; setTimeout(connect, 2000); };
}
$("consent").onchange = () => { $("begin").disabled = !$("consent").checked; };
$("previewOn").onclick = act(() => api("/api/preview/start", {}));
$("previewOff").onclick = act(() => api("/api/preview/stop", {}));
$("recalibrate").onclick = act(() => api("/api/recalibrate", {}));
$("camera").onchange = act((e) => api("/api/camera", {index: Number(e.target.value)}));
$("camera").onfocus = () => loadCameras().catch(() => {});
$("begin").onclick = act(async () => { await api("/api/session/start", {consent: $("consent").checked, title: $("title").value, subject_label: $("subject").value}); $("consent").checked = false; });
$("stop").onclick = act(() => api("/api/session/stop", {}));
$("accept").onclick = act(() => api("/api/session/answer", {accept: true}));
$("decline").onclick = act(() => api("/api/session/answer", {accept: false}));
$("request").oncancel = (e) => e.preventDefault();
$("cloud").onclick = () => $("pairing").showModal();
document.querySelectorAll("[data-close]").forEach((b) => { b.onclick = () => $("pairing").close(); });
$("unpair").onclick = act(() => api("/api/unpair", {}));
$("pairForm").onsubmit = async (e) => {
  e.preventDefault();
  try { await api("/api/pair", {url: $("url").value, code: $("code").value, name: $("device").value || null}); $("code").value = ""; $("pairing").close(); toast("Computer paired"); } catch (err) { toast(err.message, "red"); }
};
loadCameras().catch((e) => toast(e.message, "red")); connect();
