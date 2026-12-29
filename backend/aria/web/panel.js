// The control panel. Every change is saved at once, and Aria reads it before her next reply.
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
function showSpeed() {
  const { value, min, max } = form.elements.speed;
  $("speed-value").textContent = `${Number(value).toFixed(2)}x`;
  form.elements.speed.style.setProperty("--fill", `${(value - min) / (max - min) * 100}%`);
}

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
let playing; // the button of the voice that is being played
function stopPreview() {
  preview.pause();
  if (playing) { playing.textContent = "Preview"; playing.classList.remove("playing"); }
  playing = null;
}
for (const button of document.querySelectorAll("[data-voice]")) {
  button.onclick = () => {
    const again = playing === button;
    stopPreview();
    if (again) return;
    playing = button; button.textContent = "Stop"; button.classList.add("playing");
    preview.src = `/voices/${button.dataset.voice}.wav`;
    preview.play().catch((error) => {
      if (error.name === "AbortError") return; // another preview was started
      stopPreview(); $("saved").textContent = "The preview could not be played.";
    });
  };
}
preview.onended = stopPreview;
preview.ontimeupdate = () => playing?.style.setProperty("--played", `${preview.currentTime / preview.duration * 100 || 0}%`);
request("/api/settings").then(fillPanel).catch(() => { $("saved").textContent = "The settings could not be loaded. Refresh the page."; });
