// Sections rise into place, one part after another, the first time they are scrolled to.
// Nothing is hidden before this file runs, so the page stays readable without it.
if (!matchMedia("(prefers-reduced-motion: reduce)").matches) {
  const arrive = new IntersectionObserver((seen) => {
    for (const { isIntersecting, target } of seen) {
      if (!isIntersecting) continue;
      arrive.unobserve(target);
      target.classList.add("arrived");
      // Afterwards the parts get their own quick hover movement back.
      setTimeout(() => {
        target.classList.remove("waiting", "arrived");
        target.querySelectorAll(".rises").forEach((part) => part.classList.remove("rises"));
      }, 1900);
    }
  }, { rootMargin: "0px 0px -10% 0px" });
  for (const section of document.querySelectorAll("[data-arrive]")) {
    if (section.getBoundingClientRect().top < innerHeight) continue; // already on the screen
    const parts = [...section.children].flatMap((part) => part.matches(".console") ? [...part.children] : [part]);
    parts.forEach((part, order) => { part.classList.add("rises"); part.style.setProperty("--order", order); });
    section.classList.add("waiting");
    arrive.observe(section);
  }
}

// Before a call, show one thing to say at a time.
const SAY = [
  "Where is order 101? My digits are 4321.",
  "मुझे order 103 cancel करना है, digits 1177.",
  "Mera order kab aayega? Order 105, digits 7345.",
  "The bottle in order 106 arrived broken, digits 2468.",
  "Is delivery free for 600 rupees?",
];
let turn = 0;
setInterval(() => {
  if (document.hidden || document.body.classList.contains("live")) return;
  const line = $("say");
  line.classList.add("leaving");
  setTimeout(() => { line.textContent = SAY[turn = (turn + 1) % SAY.length]; line.classList.remove("leaving"); }, 260);
}, 4500);
