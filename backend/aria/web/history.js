// Call history, and the record of one call. app.js opens a call here as soon as it ends.
const REASONS = { DAMAGED_ITEM: "Damaged item", CUSTOMER_REQUEST: "Customer asked for a person", NOT_COVERED: "Not covered by the policies", VERIFICATION_FAILED: "Could not verify the customer" };
const INTENTS = { ORDER_STATUS: "Order status", CANCEL_ORDER: "Cancel order", RETURN_OR_REFUND: "Return or refund", DAMAGED_ITEM: "Damaged item", POLICY_QUESTION: "Store policy", TALK_TO_HUMAN: "Talk to a person", OTHER: "Other", UNKNOWN: "Unknown" };
const RESULTS = { RESOLVED: "Resolved", UNRESOLVED: "Not resolved", ESCALATED: "Passed to a person", UNKNOWN: "Unknown" };
const WRITE_UP_SECONDS = 25;
let openCall;

// textContent is used everywhere, so nothing a customer says can run as code on this page.
function element(tag, text, className = "") {
  const made = document.createElement(tag);
  made.textContent = text;
  made.className = className;
  return made;
}
const clock = (seconds) => `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")}`;
const day = (time) => new Date(time).toLocaleString([], { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" });
const responseTime = (ms) => `Replied in ${(ms / 1000).toFixed(1)} s`;

async function read(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error("The calls could not be loaded. Please try again.");
  return response.json();
}

function stepRow(step) {
  const row = element("li", "", step.tool ? "tool" : step.speaker);
  row.append(element("time", clock(step.seconds)));
  if (step.tool) {
    row.append(element("p", `Used ${step.tool}: ${step.code}`));
    return row;
  }
  const line = element("p", `${step.speaker === "aria" ? "Aria" : "Customer"}: ${step.text}`);
  if (step.response_ms) line.append(" ", element("small", responseTime(step.response_ms)));
  row.append(line);
  return row;
}

function drawQuality(quality) {
  $("quality-marks").hidden = !quality;
  for (const part of quality ? ["accuracy", "policy"] : []) {
    $(`q-${part}`).textContent = quality[part];
    $(`q-${part}-bar`).style.setProperty("--score", quality[part] / 100);
  }
  $("quality-lost").replaceChildren(...(quality?.lost ?? []).map((mark) => {
    const row = element("li", "");
    row.append(
      element("strong", `Lost ${mark.marks} for ${mark.part}: ${mark.rule}`),
      element("blockquote", mark.quote),
      element("p", mark.why));
    return row;
  }));
  $("quality-note").textContent = !quality ? "This call was not scored. Either the customer said nothing, or the check could not run."
    : quality.lost.length ? "Aria's words are copied from the transcript. An AI model judged them, so read the line before you act on it."
    : "No mistakes were found. An AI model checked this call, and it can miss one.";
}

function drawCall(call, waiting) {
  $("record").hidden = false;
  $("record-title").textContent = call.call_id;
  $("record-when").textContent = day(call.started_at) + (call.seconds === null ? "" : `, lasted ${clock(call.seconds)}`);
  $("record-summary").textContent = call.record?.call_summary
    ?? (waiting ? "Aria is writing the call record." : "No record was saved for this call.");
  $("record-json").hidden = !call.record;
  $("record-json").textContent = JSON.stringify(call.record, null, 2);
  $("quality").hidden = !call.record;
  drawQuality(call.quality);
  $("record-steps").replaceChildren(...call.steps.map(stepRow));
  $("handoff").hidden = !call.handoff;
  if (call.handoff) {
    $("h-customer").textContent = call.handoff.customer ?? "Not verified";
    $("h-order").textContent = call.handoff.order_id ?? "None";
    $("h-reason").textContent = REASONS[call.handoff.reason] ?? call.handoff.reason;
    $("h-summary").textContent = call.handoff.summary;
  }
}

// After a call, the summary takes a moment, so look again until it is there.
async function showCall(callId, { justEnded = false, scroll = false } = {}) {
  openCall = callId;
  const giveUp = Date.now() + (justEnded ? WRITE_UP_SECONDS * 1000 : 0);
  try {
    for (;;) {
      const call = await read(`/api/calls/${callId}`);
      if (openCall !== callId) return; // another call was opened meanwhile
      const waiting = !call.record && Date.now() < giveUp;
      drawCall(call, waiting);
      if (scroll) { scroll = false; goToRecord(); }
      if (!waiting) break;
      await new Promise((done) => setTimeout(done, 700));
    }
    await loadHistory();
  } catch (error) { $("history-error").textContent = error.message; }
}
function goToRecord() {
  $("record-title").focus({ preventScroll: true });
  $("record").scrollIntoView({ block: "start" }); // style.css makes it smooth, unless the visitor wants less motion
}
function closeCall() { openCall = null; $("record").hidden = true; }

async function loadHistory() {
  try {
    const calls = await read("/api/calls");
    $("history-error").textContent = calls.length ? "" : "No calls yet. Press Start Call to make the first one.";
    $("history").hidden = calls.length === 0;
    $("calls").replaceChildren(...calls.map((call) => {
      const row = document.createElement("tr");
      const open = element("button", call.call_id, "link");
      open.onclick = async () => {
        await showCall(call.call_id, { scroll: true });
      };
      row.insertCell().append(open);
      for (const value of [
        day(call.started_at),
        call.seconds === null ? "Not finished" : clock(call.seconds),
        INTENTS[call.record?.customer_intent] ?? "No record",
        RESULTS[call.record?.resolution_status] ?? "No record",
        call.quality?.accuracy ?? "Not scored",
        call.quality?.policy ?? "Not scored",
      ]) row.insertCell().textContent = value;
      return row;
    }));
  } catch (error) { $("history-error").textContent = error.message; }
}
