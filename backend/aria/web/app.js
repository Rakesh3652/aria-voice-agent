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

function show(status, error = "") {
  $("status").textContent = status;
  $("error").textContent = error;
  document.body.dataset.status = status;
  surface.show(status, error);
}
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
// Only the button that can be used is on the page, so the keyboard focus moves along with it.
function inCall(yes) {
  const moveFocus = document.activeElement === $(yes ? "start" : "end");
  $("start").disabled = yes; $("end").disabled = !yes;
  document.body.classList.toggle("live", yes);
  if (moveFocus) $(yes ? "end" : "start").focus({ preventScroll: true });
}

// One question for each sample order. Together they try most of the policies.
const TRY = {
  "ORD-101": "Where is my order?", "ORD-102": "I want to return this.", "ORD-103": "Please cancel my order.",
  "ORD-104": "I opened it. Can I return it?", "ORD-105": "Can you still cancel this?", "ORD-106": "The bottle arrived broken.",
};
function drawOrders(orders) {
  for (const o of orders) {
    let card = $(o.id);
    if (!card) {
      card = element("li", ""); card.id = o.id;
      const digits = element("p", "digits ", "digits");
      digits.append(element("b", o.phone_last4));
      card.append(element("h3", o.id), digits, element("p", o.item), element("q", TRY[o.id] ?? ""), element("p", "", "state"));
      $("orders").append(card);
    }
    const state = card.lastElementChild;
    if (state.textContent && state.textContent !== o.status) { // show the manager what a call just changed
      card.classList.remove("changed"); void card.offsetWidth; card.classList.add("changed");
    }
    state.textContent = o.status;
  }
}
// Keep the newest words in view, unless the reader scrolled up.
function followWords(change) {
  const box = $("transcript"), atEnd = box.scrollHeight - box.scrollTop - box.clientHeight < 60;
  change();
  if (atEnd) box.scrollTop = box.scrollHeight;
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
    room.on("trackSubscribed", (track) => {
      if (track.kind !== "audio") return;
      document.body.append(track.attach());
      surface.follow("aria", track);
    });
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
      stopWaiting(); surface.quiet(); inCall(false); show("Call ended", problem ?? ""); loadOrders();
      $("transcript").replaceChildren(); // the record below has every line
      if (callId) showCall(callId, { justEnded: true, scroll: !problem });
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
      for await (const part of reader) { text += part; followWords(() => { line.textContent = who + text; }); }
      loadOrders();
    });
    // Sent when Aria finishes a reply, so it belongs to her newest line.
    room.registerTextStreamHandler("aria.response_time", async (reader) => {
      const line = [...$("transcript").querySelectorAll(".aria")].at(-1);
      const ms = Number(await reader.readAll());
      followWords(() => line?.append(" ", element("small", responseTime(ms))));
    });
    waitForAria();
    try { await room.connect(pass.url, pass.token); }
    catch { throw new Told(`The call service is not answering. ${TRY_LATER}`); }
    await room.localParticipant.setMicrophoneEnabled(true, { echoCancellation: true, noiseSuppression: true });
    const microphoneTrack = room.localParticipant.getTrackPublication("microphone")?.track;
    if (microphoneTrack) surface.follow("customer", microphoneTrack);
  } catch (error) {
    stopWaiting(); surface.quiet(); room?.disconnect(); inCall(false);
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
