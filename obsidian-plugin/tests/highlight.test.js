const { pluginPath } = require("./support");
const { JSDOM } = require("jsdom");

const dom = new JSDOM("<!doctype html><body></body>", { pretendToBeVisual: true });
Object.assign(global, {
  window: dom.window,
  document: dom.window.document,
  NodeFilter: dom.window.NodeFilter,
  MutationObserver: dom.window.MutationObserver,
  getComputedStyle: dom.window.getComputedStyle,
  requestAnimationFrame: (callback) => setTimeout(callback, 5),
  cancelAnimationFrame: clearTimeout,
  Audio: class {
    constructor() {
      Object.assign(this, { currentTime: 0, paused: true, duration: 1000, playbackRate: 1 });
    }
    addEventListener() {}
    play() { return Promise.resolve(); }
    pause() {}
    removeAttribute() {}
    load() {}
  },
  CSS: { highlights: new Map() },
  Highlight: class { constructor(range) { this.range = range; } },
});
dom.window.Element.prototype.scrollBy = () => {};
dom.window.Range.prototype.getClientRects = () => [{ top: 500, width: 100, height: 20 }];
dom.window.Element.prototype.getBoundingClientRect = () => ({ top: 0, height: 800, width: 400 });

const debugMessages = [];
console.debug = (message) => debugMessages.push(message);

const { AudioSession, normalizeText } = require(pluginPath).internals;

let failed = 0;
const check = (label, condition) => {
  if (!condition) failed++;
  console.log(condition ? "ok  " : "FALLA", label);
};
const wait = () => new Promise((resolve) => setTimeout(resolve, 40));
const highlighted = (name) => {
  const highlight = CSS.highlights.get(`spring-audio-${name}`);
  return highlight && highlight.range.startContainer.isConnected ? highlight.range.toString() : "";
};
const same = (a, b) => normalizeText(a) === normalizeText(b);

// Each entry is [markdown line, rendered HTML]. Only `mounted` sections are in the page, as in Reading view.
function openNote(paragraphs, texts, { mounted = paragraphs.length, mode = "preview" } = {}) {
  document.body.innerHTML = '<div class="view-content"><div class="markdown-preview-view"><div class="markdown-preview-sizer"></div></div></div>';
  const previewEl = document.querySelector(".markdown-preview-view");
  const sizer = previewEl.firstElementChild;
  const sections = paragraphs.map(([line, html]) => {
    const el = document.createElement("div");
    el.innerHTML = html;
    return { el, start: { line }, end: { line }, rendered: true, shown: true };
  });
  const mount = (from, count) => sizer.replaceChildren(...sections.slice(from, from + count).map((section) => section.el));
  mount(0, mounted);
  const scrolls = [];
  const view = {
    contentEl: document.querySelector(".view-content"),
    getMode: () => mode,
    previewMode: {
      renderer: { previewEl, sections },
      applyScroll: (line) => {
        scrolls.push(line);
        mount(sections.findIndex((section) => section.start.line === line), mounted);
      },
    },
  };
  const cues = texts.map(([line, text], index) => ({ start: index * 10, end: index * 10 + 9, line, text }));
  const plugin = {
    settings: { dimText: true, autoScroll: true, seekOnTap: "double", playbackRate: 1, bottomOffset: 12, positions: {} },
    savePosition: () => {},
    saveSettings: () => {},
    closeSession: () => {},
  };
  const session = new AudioSession(plugin, view, { basename: "nota" }, "app://audio.mp3", cues);
  const play = (index, fraction = 0.05, how = "playing") => {
    session.audio.currentTime = index * 10 + 9 * fraction;
    session.update(how);
  };
  return { session, sections, mount, scrolls, play };
}

async function main() {
  const rich = "Use the <code>@RequestScope</code> annotation to mark the <strong>bean</strong> as <a href='#'>request scoped</a>.";
  const richText = "Use the @RequestScope annotation to mark the bean as request scoped.";
  let note = openNote([[0, `<p>${rich}</p>`]], [[0, richText]]);
  note.play(0);
  check("resalta un párrafo con <code>, <strong> y enlace", same(highlighted("sentence"), richText));
  const range = CSS.highlights.get("spring-audio-sentence").range;
  check("el rango atraviesa varios nodos de texto", range.startContainer !== range.endContainer);
  note.play(0, 0.3);
  check("la palabra dentro de <code> se resalta", highlighted("word") === "RequestScope");
  note.session.destroy();

  const tagged = "<p>Add the <code>&lt;context:component-scan&gt;</code> tag inside the configuration file of your application.</p>";
  note = openNote([[0, tagged]], [[0, "Add the tag inside the configuration file of your application."]]);
  note.play(0);
  check("una etiqueta que el audio omite no corta la frase", highlighted("sentence") === "Add the <context:component-scan> tag inside the configuration file of your application");
  note.play(0, 0.5);
  check("la palabra resaltada sigue alineada después de la etiqueta", highlighted("word") === "configuration");
  note.session.destroy();

  note = openNote(
    [[0, "<p>The first sentence explains how request scope works.</p>"], [2, "<p>Short one.</p>"]],
    [[0, "The first sentence explains how request scope works. ^2314af92f7ec"], [2, "Short one."]]
  );
  note.play(0);
  check("un id de bloque al final no alarga la frase", highlighted("sentence") === "The first sentence explains how request scope works");
  note.play(1);
  check("la frase siguiente al id de bloque se encuentra", same(highlighted("sentence"), "Short one."));
  note.session.destroy();

  note = openNote(
    [
      [0, "<p>When submitted, the HTML form makes a POST request.</p>"],
      [2, "<p>The user uses a submit button to submit the form.</p>"],
    ],
    [[0, "The user"], [2, "When submitted, the HTML form makes a POST request."]]
  );
  note.play(1);
  check("un fragmento corto no hace perder la frase anterior", same(highlighted("sentence"), "When submitted, the HTML form makes a POST request."));
  note.session.destroy();

  const many = Array.from({ length: 60 }, (_, i) => [i * 2, `<p>Paragraph number ${i} talks about <strong>bean ${i}</strong> and its scope.</p>`]);
  const manyTexts = many.map(([line], i) => [line, `Paragraph number ${i} talks about bean ${i} and its scope.`]);
  note = openNote(many, manyTexts, { mounted: 5 });
  note.play(40);
  check("va a una frase que Obsidian no tenía en pantalla", note.scrolls[0] === 80);
  check("y la resalta", same(highlighted("sentence"), manyTexts[40][1]));

  note.mount(0, 5);
  await wait();
  note.mount(40, 5);
  await wait();
  check("vuelve a pintar cuando la sección reaparece", same(highlighted("sentence"), manyTexts[40][1]));

  note.mount(0, 5);
  note.session.follower.pause();
  note.scrolls.length = 0;
  note.play(41);
  check("no desplaza mientras tú te estás desplazando", note.scrolls.length === 0 && !highlighted("sentence"));
  note.play(41, 0.5, "force");
  check("'Ir a la frase que suena' sí la trae", note.scrolls[0] === 82 && same(highlighted("sentence"), manyTexts[41][1]));

  note.mount(0, 5);
  note.session.follower.pausedUntil = 0;
  note.session.plugin.settings.autoScroll = false;
  note.scrolls.length = 0;
  note.play(42);
  check("sin desplazamiento automático no mueve la nota", note.scrolls.length === 0);
  note.session.destroy();

  note = openNote(many, manyTexts, { mounted: 5, mode: "source" });
  note.play(40);
  check("en modo edición no mueve la vista de lectura oculta", note.scrolls.length === 0);
  note.session.destroy();

  debugMessages.length = 0;
  note = openNote([[0, "<p>Something else entirely.</p>"]], [[0, "This sentence is not anywhere in the note at all."]]);
  note.play(0, 0.1);
  note.play(0, 0.5);
  note.play(0, 0.9);
  check("avisa una sola vez por frase no encontrada", debugMessages.length === 1 && /no encontrada/.test(debugMessages[0]));
  note.session.destroy();

  console.log(failed === 0 ? "\nTODO BIEN" : `\n${failed} fallas`);
  process.exit(failed === 0 ? 0 : 1);
}

main();
