const $ = (id) => document.getElementById(id);
const LABELS = { initializing: "Connecting", idle: "Listening", listening: "Listening", thinking: "Thinking", speaking: "Speaking" };
let room, callId, problem, waiting = [];
// What Aria reports just before she ends a call that she cannot continue.
const PROBLEMS = {
  hearing: "Aria could not hear you, because the speech service is not working.",
  thinking: "Aria could not answer, because the AI service is not working.",
  speaking: "Aria could not speak, because the voice service is not working.",
  orders: "Aria could not look up orders, because the order database is not working.",
};
const TRY_LATER = "Please try again in a few minutes.";
const TRY_AGAIN = "Please press Start Call again.";

// Our own messages are shown as they are. Anything else would be technical English.
class Told extends Error {}
async function ask(url, options, fallback) {
  let response;
  try { response = await fetch(url, options); }
  catch { throw new Told("The server cannot be reached. Please check your internet connection."); }
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Told(typeof answer.detail === "string" ? answer.detail : fallback);
  return answer;
}

function show(status, error = "") { $("status").textContent = status; $("error").textContent = error; }
// Online, Aria may sleep when nobody is calling, and then she needs a moment to join.
function waitForAria() {
  const thisRoom = room;
  waiting = [
    setTimeout(() => show("Waking Aria up. This can take 20 seconds."), 4000),
    setTimeout(async () => {
      await thisRoom.disconnect();
      show("Not connected", `Aria did not answer. ${TRY_AGAIN}`);
    }, 45000),
  ];
}
function stopWaiting() { waiting.forEach(clearTimeout); }
function inCall(yes) { $("start").disabled = yes; $("end").disabled = !yes; }

function drawOrders(orders) {
  $("orders").replaceChildren(...orders.map((o) => {
    const row = document.createElement("tr");
    for (const value of [o.id, o.phone_last4, o.item, o.status]) row.insertCell().textContent = value;
    return row;
  }));
}
async function loadOrders(options) {
  try {
    drawOrders(await ask(options ? "/api/demo/reset" : "/api/orders", options, `The orders could not be loaded. ${TRY_LATER}`));
    $("orders-error").textContent = "";
  } catch (error) { $("orders-error").textContent = error.message; }
}

async function start() {
  show("Connecting"); inCall(true); $("transcript").replaceChildren(); closeCall(); callId = problem = null;
  try {
    const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
    microphone.getTracks().forEach((t) => t.stop()); // only checks the permission
    const pass = await ask("/api/calls", { method: "POST" }, `The call could not be started. ${TRY_LATER}`);
    room = new LivekitClient.Room();
    room.on("trackSubscribed", (track) => { if (track.kind === "audio") document.body.append(track.attach()); });
    const readAria = (changed) => {
      const state = changed["lk.agent.state"];
      if (state) { stopWaiting(); if (!problem) show(LABELS[state] ?? state); }
      if (changed.call_id) callId = changed.call_id;
      if (changed.problem) { problem = `${PROBLEMS[changed.problem]} ${TRY_LATER}`; show("Ending the call", problem); }
    };
    room.on("participantAttributesChanged", readAria);
    room.on("participantConnected", (aria) => readAria(aria.attributes)); // she may have news already
    const thisRoom = room;
    let lost; // LiveKit alone keeps trying for much longer than anyone waits
    const connectionLost = () => {
      show("Reconnecting", "The connection is weak.");
      lost ??= setTimeout(() => { problem ??= `The connection was lost. ${TRY_AGAIN}`; thisRoom.disconnect(); }, 15000);
    };
    room.on("signalReconnecting", connectionLost);
    room.on("reconnecting", connectionLost);
    room.on("reconnected", () => { clearTimeout(lost); lost = null; show("Listening"); });
    // Aria closes the room herself. If she is gone and it stays open, something broke.
    room.on("participantDisconnected", () => setTimeout(() => {
      if (thisRoom.state === "disconnected") return;
      problem ??= `The call stopped unexpectedly. ${TRY_AGAIN}`;
      thisRoom.disconnect();
    }, 3000));
    room.on("disconnected", (reason) => {
      clearTimeout(lost);
      const why = LivekitClient.DisconnectReason;
      const planned = [why.CLIENT_INITIATED, why.ROOM_DELETED, why.PARTICIPANT_REMOVED].includes(reason);
      if (!planned) problem ??= `The connection was lost. ${TRY_AGAIN}`;
      stopWaiting(); inCall(false); show("Call ended", problem ?? ""); loadOrders();
      if (callId) showCall(callId, { justEnded: true }).then(() => $("transcript").replaceChildren());
    });
    room.registerTextStreamHandler("lk.transcription", async (reader, from) => {
      const id = "line-" + (reader.info.attributes["lk.segment_id"] ?? reader.info.id);
      let line = $(id);
      if (!line) {
        line = document.createElement("p"); line.id = id; $("transcript").append(line);
        line.className = from.identity === room.localParticipant.identity ? "customer" : "aria";
      }
      const who = line.className === "aria" ? "Aria: " : "You: ";
      let text = "";
      for await (const part of reader) { text += part; line.textContent = who + text; }
      loadOrders();
    });
    // Sent when Aria finishes a reply, so it belongs to her newest line.
    room.registerTextStreamHandler("aria.response_time", async (reader) => {
      const line = [...$("transcript").querySelectorAll(".aria")].at(-1);
      const ms = Number(await reader.readAll());
      line?.append(" ", element("small", responseTime(ms)));
    });
    waitForAria();
    try { await room.connect(pass.url, pass.token); }
    catch { throw new Told(`The call service is not answering. ${TRY_LATER}`); }
    await room.localParticipant.setMicrophoneEnabled(true, { echoCancellation: true, noiseSuppression: true });
  } catch (error) {
    stopWaiting(); room?.disconnect(); inCall(false);
    show("Not connected", error.name === "NotAllowedError"
      ? "The microphone is blocked. Allow it in the address bar, then press Start Call again."
      : error.name === "NotFoundError" ? "No microphone was found. Connect one, then press Start Call again."
      : error.name === "NotReadableError" ? "Another app is using the microphone. Close it, then press Start Call again."
      : error instanceof Told ? error.message : `The call could not be started. ${TRY_AGAIN}`);
    console.error(error);
  }
}
$("start").onclick = start;
$("close-record").onclick = closeCall;
$("end").onclick = () => room?.disconnect();
$("reset").onclick = () => loadOrders({ method: "POST" });
loadOrders();
loadHistory();

// Control panel. Every change is saved at once, and Aria reads it before her next reply.
const form = $("panel");
let saving = Promise.resolve();
let typing;

function showLeftOut(notes) {
  $("left-out").hidden = notes.length === 0;
  $("left-out").textContent = `Aria won't follow this, because store policy decides it: ${notes.join(" ")}`;
}
function fillPanel({ settings, left_out_notes }) {
  showLeftOut(left_out_notes);
  for (const [name, value] of Object.entries(settings)) form.elements[name].value = value;
  showSpeed();
}
function readPanel() {
  const settings = Object.fromEntries(new FormData(form));
  return { ...settings, speed: Number(settings.speed) };
}
function showSpeed() { $("speed-value").textContent = `${Number(form.elements.speed.value).toFixed(2)}x`; }

async function request(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error("The settings could not be saved. Please try again.");
  return response.json();
}
function save() {
  clearTimeout(typing);
  $("saved").textContent = "Saving";
  // One at a time and in order, so a slow save can never overwrite a newer one.
  saving = saving.then(async () => {
    try {
      const saved = await request("/api/settings", {
        method: "PUT", headers: { "Content-Type": "application/json" }, body: JSON.stringify(readPanel()),
      });
      showLeftOut(saved.left_out_notes);
      $("saved").textContent = room?.state === "connected" ? "Saved. Aria's next reply will use it." : "Saved.";
    } catch (error) { $("saved").textContent = error.message; }
  });
}
form.addEventListener("change", save);
form.addEventListener("input", (event) => {
  if (event.target.name === "speed") showSpeed();
  if (event.target.name === "custom_instructions") { clearTimeout(typing); typing = setTimeout(save, 800); }
});
form.addEventListener("submit", (event) => event.preventDefault());
$("defaults").onclick = () => {
  clearTimeout(typing);
  saving = saving.then(async () => {
    try { fillPanel(await request("/api/settings/reset", { method: "POST" })); $("saved").textContent = "Back to default settings."; }
    catch (error) { $("saved").textContent = error.message; }
  });
};

const preview = new Audio();
for (const button of document.querySelectorAll("[data-voice]")) {
  button.onclick = () => {
    preview.src = `/voices/${button.dataset.voice}.wav`;
    preview.play().catch(() => { $("saved").textContent = "The preview could not be played."; });
  };
}
request("/api/settings").then(fillPanel).catch(() => { $("saved").textContent = "The settings could not be loaded. Refresh the page."; });
