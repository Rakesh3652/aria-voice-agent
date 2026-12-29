// The amber liquid beside the call. It shows what Aria is doing, and ripples with her real voice.
// It is one WebGL shader and no library. Without WebGL, style.css shows a still picture instead.
const VERTEX = "attribute vec2 at; void main() { gl_Position = vec4(at, 0., 1.); }";
const FRAGMENT = `
precision highp float;
uniform vec2 size, lamp;      // the canvas in pixels, and where the light stands from -1 to 1
uniform float time, energy, swirl, life;

float hash(vec2 p) { p = fract(p * vec2(123.34, 456.21)); p += dot(p, p + 45.32); return fract(p.x * p.y); }
float noise(vec2 p) {
  vec2 i = floor(p), f = fract(p); f = f * f * f * (f * (f * 6. - 15.) + 10.);
  return mix(mix(hash(i), hash(i + vec2(1, 0)), f.x), mix(hash(i + vec2(0, 1)), hash(i + vec2(1, 1)), f.x), f.y) * 2. - 1.;
}
// How high the liquid stands at this point: slow folds, plus rings that spread from the middle with the voice.
float height(vec2 p) {
  float far = length(p), turn = swirl * 2.6 * exp(-far * 1.3);
  vec2 q = mat2(cos(turn), -sin(turn), sin(turn), cos(turn)) * p;
  vec2 bend = vec2(noise(q * .9 + time * .11), noise(q * .9 + vec2(7.3, 2.1) - time * .09));
  float folds = sin(dot(q + bend * 1.15, vec2(1.5, 2.5)) * 1.55 + time * .32);
  float fine = noise(q * 1.7 + bend * 1.6 + time * .13);
  float rings = sin(far * 15. - time * 6.) * exp(-far * 1.3) * smoothstep(0., .22, far) * energy;
  return folds * .50 + fine * .26 + rings * .30;
}
void main() {
  vec2 p = (gl_FragCoord.xy * 2. - size) / min(size.x, size.y);
  float e = .006, here = height(p);
  vec3 n = normalize(vec3((here - height(p + vec2(e, 0))) / e, (here - height(p + vec2(0, e))) / e, 1.35));
  vec3 light = normalize(vec3(lamp.x * .7 - .45, lamp.y * .5 + .75, .9));
  float lit = max(dot(n, light), 0.), deep = smoothstep(-.8, .7, here);
  vec3 shadow = vec3(.085, .038, .014), honey = vec3(.90, .44, .11), amber = vec3(1., .706, .369);
  vec3 colour = mix(shadow, honey, pow(lit, 1.35) * (.45 + .55 * deep));
  colour = mix(colour, amber, pow(lit, 5.) * deep * .75);
  colour += vec3(1., .90, .74) * pow(max(dot(reflect(-light, n), vec3(0, 0, 1)), 0.), 34.) * .85;
  colour += amber * pow(1. - n.z, 3.) * .10;
  colour *= 1. - .28 * smoothstep(.7, 1.9, length(p));
  colour = mix(vec3(dot(colour, vec3(.3, .5, .2))) * .8, colour, life);  // grey when a call breaks
  gl_FragColor = vec4(colour, 1.);
}`;

// What each word in the status line looks like. "voice" is whose sound makes the rings.
const MOODS = {
  Ready: { energy: 0, swirl: 0, speed: .7 },
  Connecting: { energy: .12, swirl: .7, speed: 1.4 },
  Listening: { energy: .04, swirl: 0, speed: .6, voice: "customer" },
  Thinking: { energy: 0, swirl: 1, speed: 2.2 },
  Speaking: { energy: .22, swirl: 0, speed: 1, voice: "aria" },
  "Call ended": { energy: 0, swirl: 0, speed: .5 },
};

const surface = (() => {
  const canvas = document.getElementById("surface");
  const still = matchMedia("(prefers-reduced-motion: reduce)");
  const gl = canvas.getContext("webgl", { alpha: false, failIfMajorPerformanceCaveat: true });
  const ears = {};  // customer and aria: how loud each one is now
  const now = { energy: 0, swirl: 0, life: 1, lampX: 0, lampY: 0 };
  const pointer = { x: 0, y: 0 };
  let mood = MOODS.Ready, broken = false, sharpness = 1, slow = 0, last = 0, clock = 11, onScreen = true, running = false;
  let spots, audio;

  function build() {
    const program = gl.createProgram();
    for (const [type, source] of [[gl.VERTEX_SHADER, VERTEX], [gl.FRAGMENT_SHADER, FRAGMENT]]) {
      const shader = gl.createShader(type);
      gl.shaderSource(shader, source); gl.compileShader(shader); gl.attachShader(program, shader);
    }
    gl.linkProgram(program);
    if (!gl.getProgramParameter(program, gl.LINK_STATUS)) return false;
    gl.useProgram(program);
    gl.bindBuffer(gl.ARRAY_BUFFER, gl.createBuffer());
    gl.bufferData(gl.ARRAY_BUFFER, new Float32Array([-1, -1, 3, -1, -1, 3]), gl.STATIC_DRAW);
    const corner = gl.getAttribLocation(program, "at");
    gl.enableVertexAttribArray(corner);
    gl.vertexAttribPointer(corner, 2, gl.FLOAT, false, 0, 0);
    spots = Object.fromEntries(["size", "lamp", "time", "energy", "swirl", "life"]
      .map((name) => [name, gl.getUniformLocation(program, name)]));
    return true;
  }

  function frame(time) {
    if (!running) return;
    const passed = Math.min((time - last) / 1000, .1) || .016;
    last = time;
    // A weak graphics chip gets fewer pixels instead of a slow page.
    slow = passed > .03 ? slow + 1 : Math.max(0, slow - 1);
    if (slow > 24 && sharpness > .4) { sharpness *= .75; slow = 0; }
    draw(passed);
    if (still.matches || !onScreen || document.hidden) running = false;
    else requestAnimationFrame(frame);
  }
  function draw(passed) {
    const ratio = Math.min(devicePixelRatio || 1, 1.5) * sharpness;
    const width = Math.round(canvas.clientWidth * ratio), height = Math.round(canvas.clientHeight * ratio);
    if (canvas.width !== width || canvas.height !== height) { canvas.width = width; canvas.height = height; }
    const loud = Math.min(1, loudness(mood.voice) * 6);
    const ease = (name, to, rate) => { now[name] += (to - now[name]) * (still.matches ? 1 : 1 - Math.exp(-rate * passed)); };
    ease("energy", mood.energy + loud, mood.energy + loud > now.energy ? 14 : 4);
    ease("swirl", mood.swirl, 1.8); ease("life", broken ? 0 : 1, 3);
    ease("lampX", pointer.x, 2.5); ease("lampY", pointer.y, 2.5);
    if (!still.matches) clock += passed * mood.speed;
    gl.viewport(0, 0, width, height);
    gl.uniform2f(spots.size, width, height);
    gl.uniform2f(spots.lamp, now.lampX, now.lampY);
    gl.uniform1f(spots.time, clock);
    for (const name of ["energy", "swirl", "life"]) gl.uniform1f(spots[name], now[name]);
    gl.drawArrays(gl.TRIANGLES, 0, 3);
  }
  function wake() { if (!running && spots) { running = true; last = performance.now(); requestAnimationFrame(frame); } }
  const loudness = (who) => ears[who]?.() ?? 0;

  if (gl && build()) {
    new IntersectionObserver(([seen]) => { onScreen = seen.isIntersecting; if (onScreen) wake(); }).observe(canvas);
    new ResizeObserver(wake).observe(canvas);
    document.addEventListener("visibilitychange", wake);
    addEventListener("pointermove", (event) => {
      pointer.x = event.clientX / innerWidth * 2 - 1; pointer.y = 1 - event.clientY / innerHeight * 2;
    }, { passive: true });
    canvas.addEventListener("webglcontextlost", () => { spots = null; running = false; document.body.classList.add("no-webgl"); });
  } else document.body.classList.add("no-webgl");

  return {
    loudness,
    show(status, error) { mood = MOODS[status] ?? MOODS.Connecting; broken = Boolean(error); wake(); },
    // Follow the loudness of a LiveKit audio track. The page still works if the browser refuses.
    follow(who, track) {
      try {
        audio ??= new AudioContext();
        audio.resume();
        const meter = audio.createAnalyser(), wave = new Float32Array(512);
        meter.fftSize = wave.length;
        audio.createMediaStreamSource(new MediaStream([track.mediaStreamTrack])).connect(meter);
        ears[who] = () => {
          meter.getFloatTimeDomainData(wave);
          return Math.sqrt(wave.reduce((sum, sample) => sum + sample * sample, 0) / wave.length);
        };
      } catch (error) { console.warn("The liquid cannot hear this track.", error); }
    },
    quiet() { delete ears.aria; delete ears.customer; audio?.close(); audio = null; },
  };
})();
