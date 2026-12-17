const { pluginPath, notesFolder, timingFolder } = require("./support");
const fs = require("fs");
const path = require("path");
const { JSDOM } = require("jsdom");
const MarkdownIt = require("markdown-it");

const dom = new JSDOM("<!doctype html><body></body>");
global.window = dom.window;
global.document = dom.window.document;
global.NodeFilter = dom.window.NodeFilter;

const Plugin = require(pluginPath);
const { TextStream, CueMapper, CueTimeline, SpanIndex, normalizeText, formatTime } = Plugin.internals;

const markdown = new MarkdownIt({ html: true, linkify: false });
let totalCues = 0;
let totalMapped = 0;
let badRanges = 0;
const worst = [];

for (const file of fs.readdirSync(timingFolder).sort()) {
  const name = file.replace(".timing.json", "");
  const timing = JSON.parse(fs.readFileSync(path.join(timingFolder, file), "utf8"));
  const source = fs.readFileSync(path.join(notesFolder, name + ".md"), "utf8");
  document.body.innerHTML = `<div class="markdown-preview-view">${markdown.render(source)}</div>`;
  const root = document.querySelector(".markdown-preview-view");
  const stream = new TextStream(root);
  const spans = new CueMapper().map(stream, timing.cues);
  const mapped = spans.filter(Boolean).length;
  const speakable = timing.cues.filter((cue) => !/^Code example\.$/.test(cue.text)).length;
  totalCues += timing.cues.length;
  totalMapped += mapped;
  worst.push({ name, ratio: mapped / timing.cues.length, mapped, cues: timing.cues.length, speakable });

  timing.cues.forEach((cue, index) => {
    const span = spans[index];
    if (!span || index % 7 !== 0) return;
    const start = stream.locateStart(span.start);
    const end = stream.locateEnd(span.end);
    const range = document.createRange();
    range.setStart(start.node, start.offset);
    range.setEnd(end.node, end.offset);
    const needle = normalizeText(cue.text);
    if (normalizeText(range.toString()) !== needle && span.end - span.start === needle.length) badRanges++;
  });
}

worst.sort((a, b) => a.ratio - b.ratio);
console.log("frases totales:", totalCues, "| ubicadas en la nota:", totalMapped, `(${(100 * totalMapped / totalCues).toFixed(1)}%)`);
console.log("rangos mal formados (muestra):", badRanges);
console.log("peores capítulos:", worst.slice(0, 4).map((w) => `${w.name.slice(0, 22)} ${(100 * w.ratio).toFixed(1)}%`));

const timeline = new CueTimeline([{ start: 0 }, { start: 5 }, { start: 9 }]);
console.log("timeline:", timeline.indexAt(-1), timeline.indexAt(0), timeline.indexAt(4.99), timeline.indexAt(5), timeline.indexAt(100));
const index = new SpanIndex([{ start: 0, end: 10 }, null, { start: 10, end: 30 }, { start: 30, end: 40 }]);
console.log("spanIndex:", index.cueAt(0), index.cueAt(9), index.cueAt(10), index.cueAt(39));
console.log("tiempo:", formatTime(59), formatTime(61), formatTime(3725));
