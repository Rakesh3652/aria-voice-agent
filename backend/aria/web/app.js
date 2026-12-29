const $ = (id) => document.getElementById(id);
const LABELS = { initializing: "Connecting", idle: "Listening", listening: "Listening", thinking: "Thinking", speaking: "Speaking" };
const REASONS = { DAMAGED_ITEM: "Damaged item", CUSTOMER_REQUEST: "Customer asked for a person", NOT_COVERED: "Not covered by the policies", VERIFICATION_FAILED: "Could not verify the customer" };
let room, callId;

function show(status, error = "") { $("status").textContent = status; $("error").textContent = error; }
function inCall(yes) { $("start").disabled = yes; $("end").disabled = !yes; }

function drawOrders(orders) {
  $("orders").replaceChildren(...orders.map((o) => {
    const row = document.createElement("tr");
    for (const value of [o.id, o.phone_last4, o.item, o.status]) row.insertCell().textContent = value;
    return row;
  }));
}
async function showHandoff() {
  if (!callId) return;
  const h = await (await fetch(`/api/calls/${callId}/handoff`)).json();
  $("handoff").hidden = !h;
  if (!h) return;
  $("h-customer").textContent = h.customer ?? "Not verified";
  $("h-order").textContent = h.order_id ?? "None";
  $("h-reason").textContent = REASONS[h.reason] ?? h.reason;
  $("h-summary").textContent = h.summary;
}
const loadOrders = async () => drawOrders(await (await fetch("/api/orders")).json());

async function start() {
  show("Connecting"); inCall(true); $("transcript").replaceChildren(); $("handoff").hidden = true; callId = null;
  try {
    const microphone = await navigator.mediaDevices.getUserMedia({ audio: true });
    microphone.getTracks().forEach((t) => t.stop()); // only checks the permission
    const response = await fetch("/api/calls", { method: "POST" });
    const pass = await response.json();
    if (!response.ok) throw new Error(pass.detail);
    room = new LivekitClient.Room();
    room.on("trackSubscribed", (track) => { if (track.kind === "audio") document.body.append(track.attach()); });
    room.on("participantAttributesChanged", (changed) => {
      const state = changed["lk.agent.state"];
      if (state) show(LABELS[state] ?? state);
      if (changed.call_id) callId = changed.call_id;
    });
    room.on("disconnected", () => { inCall(false); show("Call ended"); loadOrders(); showHandoff(); });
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
    await room.connect(pass.url, pass.token);
    await room.localParticipant.setMicrophoneEnabled(true, { echoCancellation: true, noiseSuppression: true });
  } catch (error) {
    room?.disconnect(); inCall(false);
    show("Not connected", error.name === "NotAllowedError"
      ? "The microphone is blocked. Allow it in the address bar, then press Start Call again."
      : error.name === "NotFoundError" ? "No microphone was found." : error.message);
  }
}
$("start").onclick = start;
$("end").onclick = () => room?.disconnect();
$("reset").onclick = async () => drawOrders(await (await fetch("/api/demo/reset", { method: "POST" })).json());
loadOrders();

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
