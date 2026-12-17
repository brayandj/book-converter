const { pluginPath, notesFolder, timingFolder } = require("./support");
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");
const MarkdownIt = require("markdown-it");

const dom = new JSDOM("<!doctype html><body></body>", { pretendToBeVisual: true });
Object.assign(global, {
  window: dom.window,
  document: dom.window.document,
  NodeFilter: dom.window.NodeFilter,
  MutationObserver: dom.window.MutationObserver,
  getComputedStyle: dom.window.getComputedStyle,
  requestAnimationFrame: (callback) => setTimeout(callback, 5),
  cancelAnimationFrame: clearTimeout,
});

class FakeAudio {
  constructor() {
    this.listeners = {};
    this.currentTime = 0;
    this.paused = true;
    this.duration = 1000;
    this.playbackRate = 1;
  }
  addEventListener(name, handler) { (this.listeners[name] ||= []).push(handler); }
  emit(name) { (this.listeners[name] || []).forEach((handler) => handler()); }
  play() { this.paused = false; this.emit("play"); return Promise.resolve(); }
  pause() { this.paused = true; this.emit("pause"); }
  removeAttribute() {}
  load() {}
}
global.Audio = FakeAudio;
global.CSS = { highlights: new Map() };
global.Highlight = class { constructor(range) { this.range = range; } };

const scrolls = [];
dom.window.Element.prototype.scrollBy = function (options) { scrolls.push(options); };
dom.window.Range.prototype.getClientRects = function () { return [{ top: 500, width: 100, height: 20 }]; };
dom.window.Element.prototype.getBoundingClientRect = function () { return { top: 0, height: 800, width: 400 }; };

const { AudioSession, normalizeText } = require(pluginPath).internals;

const name = fs.readdirSync(timingFolder).find((file) => file.startsWith("09 ")).replace(".timing.json", "");
const source = fs.readFileSync(path.join(notesFolder, `${name}.md`), "utf8");
const timing = JSON.parse(fs.readFileSync(path.join(timingFolder, `${name}.timing.json`), "utf8"));
const html = new MarkdownIt({ html: true }).render(source);
document.body.innerHTML = `<div class="view-content"><div class="markdown-preview-view">${html}</div></div>`;
const contentEl = document.querySelector(".view-content");

const saved = [];
const plugin = {
  settings: { dimText: true, autoScroll: true, seekOnTap: "double", playbackRate: 1, bottomOffset: 12, positions: { [name]: 0 } },
  savePosition: (key, time) => saved.push([key, time]),
  saveSettings: () => {},
  closeSession: () => {},
};
const session = new AudioSession(plugin, { contentEl }, { basename: name }, "app://audio.mp3", timing.cues);

const checks = [];
const check = (label, condition) => { checks.push([label, condition]); console.log(condition ? "ok  " : "FALLA", label); };

const target = timing.cues.findIndex((cue, index) => index > 100 && cue.text.length > 60 && !/Code example/.test(cue.text));
session.audio.currentTime = timing.cues[target].start + 0.2;
session.syncHighlight(true);
const highlighted = CSS.highlights.get("spring-audio-current");
check("hay una frase resaltada", Boolean(highlighted));
check("el texto resaltado es la frase que suena", normalizeText(highlighted.range.toString()) === normalizeText(timing.cues[target].text));
check("el desplazamiento automático se ejecutó", scrolls.length > 0 && scrolls[0].top === 500 - 800 * 0.35 && scrolls[0].behavior === "smooth");

session.audio.play();
check("al reproducir se atenúa el resto del texto", document.querySelector(".markdown-preview-view").classList.contains("spring-audio-dim"));
check("el reproductor está en pantalla", Boolean(document.querySelector(".spring-audio-bar")));

const other = timing.cues.findIndex((cue, index) => index > target + 20 && cue.text.length > 60 && !/Code example/.test(cue.text));
const stream = session.stream;
const span = session.spans[other];
const entryStart = stream.locateStart(span.start + 5);
document.caretRangeFromPoint = () => { const r = document.createRange(); r.setStart(entryStart.node, entryStart.offset); return r; };
const down = { clientX: 50, clientY: 50, target: document.body };
const first = session.tapSeeker;
first.handleDown(down); first.handleUp(down);
check("un solo toque no salta (modo doble toque)", Math.abs(session.audio.currentTime - timing.cues[other].start) > 1);
first.handleDown(down); first.handleUp(down);
check("el doble toque salta a la frase tocada", Math.abs(session.audio.currentTime - (timing.cues[other].start + 0.01)) < 0.001);

session.audio.currentTime = timing.cues[other].start + 0.1;
session.syncHighlight(true);
const afterSeek = CSS.highlights.get("spring-audio-current");
check("tras saltar se resalta la nueva frase", normalizeText(afterSeek.range.toString()) === normalizeText(timing.cues[other].text));

const codeIndex = timing.cues.findIndex((cue) => cue.text === "Code example.");
session.audio.currentTime = timing.cues[codeIndex].start + 0.1;
session.syncHighlight(true);
check("en un aviso de código no queda nada resaltado", !CSS.highlights.has("spring-audio-current"));

session.destroy();
check("al cerrar se limpia todo", !document.querySelector(".spring-audio-bar") && !CSS.highlights.has("spring-audio-current") && !document.querySelector(".spring-audio-dim"));
check("se guardó la posición", saved.length > 0 && saved[saved.length - 1][0] === name);
const failed = checks.filter(([, ok]) => !ok).length;
console.log(failed === 0 ? "\nTODO BIEN" : `\n${failed} fallas`);
process.exit(failed === 0 ? 0 : 1);
