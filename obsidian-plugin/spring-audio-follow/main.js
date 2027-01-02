const { Plugin, PluginSettingTab, Setting, Notice, MarkdownView, TFile, Platform, setIcon } = require("obsidian");

const HIGHLIGHT_NAMES = { sentence: "spring-audio-sentence", spoken: "spring-audio-spoken", word: "spring-audio-word" };
const HIGHLIGHT_PRIORITIES = { sentence: 0, spoken: 1, word: 2 };
const WORD_BASE_WEIGHT = 2;
const SOFT_PAUSE_WEIGHT = 5;
const HARD_PAUSE_WEIGHT = 6;
const SOFT_PAUSE = /[,][”"')\]]*$/;
const HARD_PAUSE = /[;:—–][”"')\]]*$/;
const MAXIMUM_FRACTION = 0.999;
const COMFORT_BAND_TOP = 0.12;
const COMFORT_BAND_BOTTOM = 0.58;
const NORMAL_CHARACTER = /^[a-z0-9]$/;
const PLAYBACK_RATES = [0.8, 1, 1.15, 1.25, 1.5, 1.75, 2];
const SKIP_BACK_SECONDS = 15;
const SKIP_FORWARD_SECONDS = 30;
const SHORT_CUE_LENGTH = 30;
const MAXIMUM_SHORT_CUE_SKIP = 400;
const PREFIX_LENGTH = 28;
const LINE_WINDOW = 12;
const PARTIAL_EXTRA_LENGTH = 80;
const SHORT_ANCHOR_LENGTHS = [12, 6];
const WORD_SEARCH_SLACK = 24;
const CODE_PLACEHOLDER = "Code example.";
const BLOCK_ID = /(^|\s)\^[A-Za-z0-9_-]+(?=\s|$)/g;
const UNSPOKEN_ELEMENTS = "pre, script, style, .spring-audio-bar, .copy-code-button, .inline-title, .metadata-container";
const MANUAL_SCROLL_PAUSE_MS = 4000;
const SCROLL_TARGET_RATIO = 0.35;
const DOUBLE_TAP_MS = 320;
const TAP_MAXIMUM_DISTANCE = 12;
const TAP_MAXIMUM_DURATION_MS = 500;
const SAVE_INTERVAL_MS = 5000;
const UI_INTERVAL_MS = 250;
const REMAP_DELAY_MS = 300;
const SLIDER_STEPS = 1000;
const TIMING_VERSION = 1;
const MEDIA_SESSION_SKIP_SECONDS = 10;
const HIGHLIGHT_STYLES = ["soft", "text", "underline"];
const STYLE_CLASSES = HIGHLIGHT_STYLES.map((name) => `spring-audio-style-${name}`);

const DEFAULT_SETTINGS = {
  audioFolder: "audio",
  dimText: true,
  autoScroll: true,
  seekOnTap: "double",
  highlightStyle: "soft",
  highlightColor: "",
  playbackRate: 1,
  bottomOffset: null,
  positions: {},
};

function normalizeText(text) {
  let result = "";
  for (let index = 0; index < text.length; index++) {
    const lower = text[index].toLowerCase();
    if (NORMAL_CHARACTER.test(lower)) {
      result += lower;
    }
  }
  return result;
}

function cueText(cue) {
  return cue.text.replace(BLOCK_ID, "$1");
}

// Reading view keeps only the sections near the viewport in the DOM; the renderer holds all of them.
function previewSections(view) {
  const renderer = view.previewMode && view.previewMode.renderer;
  const sections = renderer && renderer.sections;
  const usable = Array.isArray(sections) && sections.length > 0 && sections.every((section) => section.el && section.start && section.end);
  return usable ? sections : null;
}

function formatTime(seconds) {
  const total = Math.max(0, Math.floor(seconds || 0));
  const hours = Math.floor(total / 3600);
  const minutes = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const pad = (value) => String(value).padStart(2, "0");
  return hours > 0 ? `${hours}:${pad(minutes)}:${pad(secs)}` : `${minutes}:${pad(secs)}`;
}

class TextStream {
  constructor(source) {
    this.entries = [];
    this.entryByNode = new Map();
    this.blocks = [];
    const pieces = [];
    let length = 0;
    (Array.isArray(source) ? source : [{ root: source }]).forEach((block) => {
      const start = length;
      length = this.collect(block.root, pieces, length);
      this.blocks.push({ ...block, start, end: length });
    });
    this.text = pieces.join("");
  }

  collect(root, pieces, length) {
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: (node) => (TextStream.isSpoken(node) ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT),
    });
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
      const entry = TextStream.entryFor(node, length);
      if (entry.length === 0) {
        continue;
      }
      entry.root = root;
      this.entries.push(entry);
      this.entryByNode.set(node, entry);
      pieces.push(entry.normalized);
      length += entry.length;
    }
    return length;
  }

  static isSpoken(node) {
    const parent = node.parentElement;
    return Boolean(parent) && !parent.closest(UNSPOKEN_ELEMENTS);
  }

  blockAt(streamIndex) {
    return this.blocks.find((block) => streamIndex >= block.start && streamIndex < block.end) || null;
  }

  holds(span) {
    return [span.start, span.end - 1].every((index) => {
      const entry = this.findEntry(index);
      return entry.root.contains(entry.node);
    });
  }

  static entryFor(node, start) {
    const value = node.nodeValue;
    const offsets = [];
    const prefix = new Int32Array(value.length + 1);
    let normalized = "";
    for (let index = 0; index < value.length; index++) {
      prefix[index] = offsets.length;
      const lower = value[index].toLowerCase();
      if (NORMAL_CHARACTER.test(lower)) {
        offsets.push(index);
        normalized += lower;
      }
    }
    prefix[value.length] = offsets.length;
    return { node, start, length: offsets.length, offsets, prefix, normalized };
  }

  findEntry(streamIndex) {
    let low = 0;
    let high = this.entries.length - 1;
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (this.entries[middle].start <= streamIndex) {
        low = middle;
      } else {
        high = middle - 1;
      }
    }
    return this.entries[low];
  }

  locateStart(streamIndex) {
    const entry = this.findEntry(streamIndex);
    return { node: entry.node, offset: entry.offsets[streamIndex - entry.start] };
  }

  locateEnd(streamIndexExclusive) {
    const lastIndex = streamIndexExclusive - 1;
    const entry = this.findEntry(lastIndex);
    return { node: entry.node, offset: entry.offsets[lastIndex - entry.start] + 1 };
  }

  indexOfPoint(node, offset) {
    const entry = this.entryByNode.get(node);
    if (!entry) {
      return -1;
    }
    const clamped = Math.min(offset, node.nodeValue.length);
    return Math.min(entry.start + entry.prefix[clamped], entry.start + entry.length - 1);
  }
}

class CueMapper {
  map(stream, cues) {
    const spans = new Array(cues.length).fill(null);
    let cursor = 0;
    let drift = 0;
    cues.forEach((cue, index) => {
      const needle = cue.text === CODE_PLACEHOLDER ? "" : normalizeText(cueText(cue));
      if (!needle) {
        return;
      }
      const nearby = CueMapper.window(stream.blocks, cue.line + drift);
      const match = CueMapper.find(stream, needle, cursor, nearby);
      if (!match) {
        return;
      }
      spans[index] = { start: match.start, end: match.end };
      cursor = match.next;
      if (match.exact && needle.length >= SHORT_CUE_LENGTH) {
        drift = CueMapper.drift(stream.blockAt(match.start), cue.line, drift);
      }
    });
    return spans;
  }

  // cue.line dates from when the audio was generated, so it narrows the search but never decides it.
  static window(blocks, line) {
    const near = blocks.filter((block) => block.endLine >= line - LINE_WINDOW && block.line <= line + LINE_WINDOW);
    return near.length > 0 ? { from: near[0].start, to: near[near.length - 1].end } : null;
  }

  static drift(block, cueLine, current) {
    const expected = cueLine + current;
    if (!block || block.line === undefined || (expected >= block.line && expected <= block.endLine)) {
      return current;
    }
    return block.line - cueLine;
  }

  static find(stream, needle, cursor, nearby) {
    const areas = nearby
      ? [
          { from: Math.max(cursor, nearby.from), to: nearby.to },
          { from: nearby.from, to: nearby.to },
        ]
      : [];
    for (const search of [CueMapper.findExact, CueMapper.findPartial]) {
      for (const area of areas) {
        const match = search(stream, needle, area.from, area.to);
        if (match) {
          return match;
        }
      }
    }
    const ahead = CueMapper.findExact(stream, needle, cursor, stream.text.length);
    if (ahead && CueMapper.isNear(needle, ahead.start - cursor)) {
      return ahead;
    }
    const behind = needle.length >= SHORT_CUE_LENGTH ? CueMapper.findExact(stream, needle, 0, cursor) : null;
    return behind || CueMapper.findPartial(stream, needle, cursor, stream.text.length);
  }

  static findExact(stream, needle, from, to) {
    const start = stream.text.indexOf(needle, from);
    if (start < 0 || start >= to) {
      return null;
    }
    return { start, end: start + needle.length, next: start + needle.length, exact: true };
  }

  // Covers audio whose text differs a little from the note, such as a dropped inline tag or an edited sentence.
  static findPartial(stream, needle, from, to) {
    if (needle.length <= PREFIX_LENGTH * 1.5) {
      return null;
    }
    const head = needle.slice(0, PREFIX_LENGTH);
    const tail = needle.slice(-PREFIX_LENGTH);
    const start = stream.text.indexOf(head, from);
    if (start >= 0 && start < to) {
      const tailStart = stream.text.indexOf(tail, start + 1);
      const longest = needle.length * 1.3 + PARTIAL_EXTRA_LENGTH;
      if (tailStart >= 0 && tailStart + tail.length - start <= longest) {
        return { start, end: tailStart + tail.length, next: tailStart + tail.length };
      }
      const estimate = start + needle.length;
      const last = CueMapper.closest(stream.text, needle, -1, estimate);
      return { start, end: last < 0 ? Math.min(stream.blockAt(start).end, estimate) : last, next: start + head.length };
    }
    const tailStart = stream.text.indexOf(tail, from);
    if (tailStart < 0 || tailStart >= to) {
      return null;
    }
    const end = tailStart + tail.length;
    const first = CueMapper.closest(stream.text, needle, 1, end - needle.length);
    return { start: first < 0 ? Math.max(stream.blockAt(tailStart).start, end - needle.length) : first, end, next: end };
  }

  // Looks for the first (side 1) or last (side -1) few characters of a sentence around where they should be.
  static closest(text, needle, side, estimate) {
    for (const length of SHORT_ANCHOR_LENGTHS) {
      const piece = side > 0 ? needle.slice(0, length) : needle.slice(-length);
      const target = Math.max(0, side > 0 ? estimate : estimate - length);
      const distance = (position) => (position < 0 ? Infinity : Math.abs(position - target));
      const after = text.indexOf(piece, target);
      const before = text.lastIndexOf(piece, target);
      const position = distance(before) <= distance(after) ? before : after;
      if (distance(position) <= PARTIAL_EXTRA_LENGTH) {
        return side > 0 ? position : position + length;
      }
    }
    return -1;
  }

  static isNear(needle, skipped) {
    return needle.length >= SHORT_CUE_LENGTH || skipped <= MAXIMUM_SHORT_CUE_SKIP;
  }
}

class CueTimeline {
  constructor(cues) {
    this.cues = cues;
  }

  indexAt(time) {
    let low = 0;
    let high = this.cues.length - 1;
    let found = -1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      if (this.cues[middle].start <= time) {
        found = middle;
        low = middle + 1;
      } else {
        high = middle - 1;
      }
    }
    return found;
  }
}

class WordSchedule {
  constructor(text) {
    this.offsets = [];
    this.lengths = [];
    this.tokens = [];
    this.cumulative = [0];
    let offset = 0;
    text.split(/\s+/).forEach((token) => {
      const normalized = normalizeText(token);
      const length = normalized.length;
      if (length === 0) {
        return;
      }
      this.tokens.push(normalized);
      this.offsets.push(offset);
      this.lengths.push(length);
      offset += length;
      const weight = length + WORD_BASE_WEIGHT + WordSchedule.pauseWeight(token);
      this.cumulative.push(this.cumulative[this.cumulative.length - 1] + weight);
    });
    this.total = this.cumulative[this.cumulative.length - 1];
  }

  static pauseWeight(token) {
    if (HARD_PAUSE.test(token)) {
      return HARD_PAUSE_WEIGHT;
    }
    return SOFT_PAUSE.test(token) ? SOFT_PAUSE_WEIGHT : 0;
  }

  get wordCount() {
    return this.offsets.length;
  }

  indexAt(fraction) {
    if (this.wordCount === 0) {
      return -1;
    }
    const target = Math.min(Math.max(fraction, 0), MAXIMUM_FRACTION) * this.total;
    let low = 0;
    let high = this.wordCount - 1;
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (this.cumulative[middle] <= target) {
        low = middle;
      } else {
        high = middle - 1;
      }
    }
    return low;
  }

  startFraction(index) {
    return this.total === 0 ? 0 : this.cumulative[index] / this.total;
  }

  // Finds each word in the rendered sentence, which can hold text the audio does not, such as a tag.
  align(rendered) {
    let position = 0;
    return this.tokens.map((token) => {
      const found = rendered.indexOf(token, position);
      const start = found >= 0 && found - position <= WORD_SEARCH_SLACK ? found : position;
      position = start + token.length;
      return start;
    });
  }

  wordAtOffset(offset, offsets = this.offsets) {
    let low = 0;
    let high = Math.max(0, this.wordCount - 1);
    while (low < high) {
      const middle = Math.ceil((low + high) / 2);
      if (offsets[middle] <= offset) {
        low = middle;
      } else {
        high = middle - 1;
      }
    }
    return low;
  }

  span(index, sentenceSpan, offsets = this.offsets) {
    const start = Math.min(sentenceSpan.start + offsets[index], sentenceSpan.end - 1);
    const end = Math.min(sentenceSpan.start + offsets[index] + this.lengths[index], sentenceSpan.end);
    return { start, end: Math.max(end, start + 1) };
  }
}

class SpanIndex {
  constructor(spans) {
    this.items = [];
    spans.forEach((span, cueIndex) => {
      if (span) {
        this.items.push({ cueIndex, start: span.start, end: span.end });
      }
    });
    this.items.sort((a, b) => a.start - b.start);
  }

  cueAt(streamIndex) {
    let low = 0;
    let high = this.items.length - 1;
    let found = -1;
    while (low <= high) {
      const middle = (low + high) >> 1;
      if (this.items[middle].start <= streamIndex) {
        found = middle;
        low = middle + 1;
      } else {
        high = middle - 1;
      }
    }
    return found < 0 ? -1 : this.items[found].cueIndex;
  }
}

class HighlightPainter {
  constructor() {
    this.supported = typeof CSS !== "undefined" && Boolean(CSS.highlights) && typeof Highlight !== "undefined";
  }

  paint(ranges) {
    if (!this.supported) {
      return;
    }
    Object.keys(HIGHLIGHT_NAMES).forEach((key) => {
      const range = ranges[key];
      if (!range) {
        CSS.highlights.delete(HIGHLIGHT_NAMES[key]);
        return;
      }
      const highlight = new Highlight(range);
      highlight.priority = HIGHLIGHT_PRIORITIES[key];
      CSS.highlights.set(HIGHLIGHT_NAMES[key], highlight);
    });
  }

  clear() {
    if (this.supported) {
      Object.values(HIGHLIGHT_NAMES).forEach((name) => CSS.highlights.delete(name));
    }
  }
}

function findScrollContainer(start) {
  for (let element = start; element; element = element.parentElement) {
    const overflow = getComputedStyle(element).overflowY;
    if ((overflow === "auto" || overflow === "scroll") && element.scrollHeight > element.clientHeight + 1) {
      return element;
    }
  }
  return start;
}

class ScrollFollower {
  constructor(container) {
    this.container = container;
    this.pausedUntil = 0;
    this.pause = () => {
      this.pausedUntil = Date.now() + MANUAL_SCROLL_PAUSE_MS;
    };
    container.addEventListener("wheel", this.pause, { passive: true });
    container.addEventListener("touchmove", this.pause, { passive: true });
  }

  isPaused() {
    return Date.now() < this.pausedUntil;
  }

  follow(range, force) {
    if (!force && this.isPaused()) {
      return;
    }
    const rects = range.getClientRects();
    const rect = rects.length > 0 ? rects[0] : range.getBoundingClientRect();
    if (!rect || (rect.width === 0 && rect.height === 0)) {
      return;
    }
    const box = this.container.getBoundingClientRect();
    const ratio = (rect.top - box.top) / box.height;
    if (!force && ratio >= COMFORT_BAND_TOP && ratio <= COMFORT_BAND_BOTTOM) {
      return;
    }
    const delta = rect.top - (box.top + box.height * SCROLL_TARGET_RATIO);
    if (Math.abs(delta) >= 2) {
      this.container.scrollBy({ top: delta, behavior: "smooth" });
    }
  }

  dispose() {
    this.container.removeEventListener("wheel", this.pause);
    this.container.removeEventListener("touchmove", this.pause);
  }
}

class TapSeeker {
  constructor(root, mode, onSeek) {
    this.root = root;
    this.mode = mode;
    this.onSeek = onSeek;
    this.down = null;
    this.lastTap = null;
    this.handleDown = (event) => {
      this.down = { x: event.clientX, y: event.clientY, time: Date.now() };
    };
    this.handleUp = (event) => this.onPointerUp(event);
    root.addEventListener("pointerdown", this.handleDown);
    root.addEventListener("pointerup", this.handleUp);
  }

  onPointerUp(event) {
    const down = this.down;
    this.down = null;
    if (this.mode === "off" || !down || event.target.closest("a, button, input, .spring-audio-bar")) {
      return;
    }
    const moved = Math.hypot(event.clientX - down.x, event.clientY - down.y);
    if (moved > TAP_MAXIMUM_DISTANCE || Date.now() - down.time > TAP_MAXIMUM_DURATION_MS) {
      return;
    }
    if (this.mode === "single") {
      this.onSeek(event.clientX, event.clientY);
      return;
    }
    const previous = this.lastTap;
    const isDouble =
      previous && Date.now() - previous.time <= DOUBLE_TAP_MS && Math.hypot(event.clientX - previous.x, event.clientY - previous.y) <= TAP_MAXIMUM_DISTANCE * 2;
    this.lastTap = isDouble ? null : { x: event.clientX, y: event.clientY, time: Date.now() };
    if (isDouble) {
      this.onSeek(event.clientX, event.clientY);
    }
  }

  dispose() {
    this.root.removeEventListener("pointerdown", this.handleDown);
    this.root.removeEventListener("pointerup", this.handleUp);
  }
}

function caretFromPoint(x, y) {
  if (document.caretRangeFromPoint) {
    const range = document.caretRangeFromPoint(x, y);
    return range ? { node: range.startContainer, offset: range.startOffset } : null;
  }
  if (document.caretPositionFromPoint) {
    const position = document.caretPositionFromPoint(x, y);
    return position ? { node: position.offsetNode, offset: position.offset } : null;
  }
  return null;
}

class PlayerBar {
  constructor(host, bottomOffset, handlers) {
    this.handlers = handlers;
    this.dragging = false;
    this.renderedPlaying = null;
    this.renderedRate = null;
    this.renderedLabel = null;
    this.element = document.createElement("div");
    this.element.className = "spring-audio-bar";
    this.element.style.setProperty("--spring-audio-bottom-offset", `${bottomOffset}px`);
    this.backButton = this.addButton("rotate-ccw", String(SKIP_BACK_SECONDS), () => handlers.skip(-SKIP_BACK_SECONDS));
    this.playButton = this.addButton("play", "", () => handlers.toggle());
    this.forwardButton = this.addButton("rotate-cw", String(SKIP_FORWARD_SECONDS), () => handlers.skip(SKIP_FORWARD_SECONDS));
    this.rateButton = this.addButton(null, "1×", () => handlers.cycleRate());
    this.slider = this.addSlider();
    this.timeLabel = document.createElement("span");
    this.timeLabel.className = "spring-audio-time";
    this.element.appendChild(this.timeLabel);
    this.addButton("x", "", () => handlers.close());
    host.appendChild(this.element);
  }

  addButton(icon, label, onClick) {
    const button = document.createElement("button");
    if (icon) {
      setIcon(button, icon);
    }
    if (label) {
      const text = document.createElement("span");
      text.textContent = label;
      button.appendChild(text);
    }
    button.addEventListener("click", onClick);
    this.element.appendChild(button);
    return button;
  }

  addSlider() {
    const slider = document.createElement("input");
    slider.type = "range";
    slider.min = "0";
    slider.max = String(SLIDER_STEPS);
    slider.value = "0";
    slider.addEventListener("pointerdown", () => {
      this.dragging = true;
    });
    slider.addEventListener("pointerup", () => {
      this.dragging = false;
    });
    slider.addEventListener("input", () => this.handlers.seekFraction(Number(slider.value) / SLIDER_STEPS));
    this.element.appendChild(slider);
    return slider;
  }

  render(state) {
    if (state.playing !== this.renderedPlaying) {
      this.playButton.replaceChildren();
      setIcon(this.playButton, state.playing ? "pause" : "play");
      this.renderedPlaying = state.playing;
    }
    if (state.rate !== this.renderedRate) {
      this.rateButton.textContent = `${state.rate}×`;
      this.renderedRate = state.rate;
    }
    const label = `${formatTime(state.time)} / ${formatTime(state.duration)}`;
    if (label !== this.renderedLabel) {
      this.timeLabel.textContent = label;
      this.renderedLabel = label;
    }
    if (!this.dragging && state.duration > 0) {
      this.slider.value = String(Math.round((state.time / state.duration) * SLIDER_STEPS));
    }
  }

  destroy() {
    this.element.remove();
  }
}

class AudioSession {
  constructor(plugin, view, file, audioUrl, cues) {
    this.plugin = plugin;
    this.view = view;
    this.file = file;
    this.cues = cues;
    this.timeline = new CueTimeline(cues);
    this.painter = new HighlightPainter();
    this.audio = new Audio();
    this.audio.preload = "metadata";
    this.audio.src = audioUrl;
    this.stream = null;
    this.sections = null;
    this.spans = null;
    this.spanIndex = null;
    this.wordOffsets = new Map();
    this.repaintFrame = null;
    this.logged = new Set();
    this.preview = null;
    this.observer = null;
    this.remapTimer = null;
    this.follower = null;
    this.tapSeeker = null;
    this.currentIndex = -2;
    this.currentWord = -2;
    this.schedules = new Map();
    this.frame = null;
    this.lastUiUpdate = 0;
    this.lastSave = 0;
    this.hasStarted = false;
    this.bar = new PlayerBar(view.contentEl, plugin.settings.bottomOffset, this.barHandlers());
    view.contentEl.classList.add("spring-audio-host", "spring-audio-active");
    this.bindAudioEvents();
    this.bindMediaSession();
    this.restorePosition();
    this.renderBar();
  }

  barHandlers() {
    return {
      toggle: () => this.toggle(),
      skip: (seconds) => this.skip(seconds),
      cycleRate: () => this.cycleRate(),
      seekFraction: (fraction) => this.seekFraction(fraction),
      close: () => this.plugin.closeSession(),
    };
  }

  bindAudioEvents() {
    this.audio.addEventListener("play", () => {
      this.hasStarted = true;
      this.applyAppearance();
      this.startLoop();
      this.renderBar();
    });
    this.audio.addEventListener("pause", () => {
      this.savePosition(true);
      this.renderBar();
    });
    this.audio.addEventListener("ended", () => this.renderBar());
    this.audio.addEventListener("loadedmetadata", () => {
      this.audio.playbackRate = this.plugin.settings.playbackRate;
      this.renderBar();
    });
    this.audio.addEventListener("seeked", () => this.update(this.audio.paused ? "quiet" : "playing"));
  }

  bindMediaSession() {
    if (!("mediaSession" in navigator)) {
      return;
    }
    navigator.mediaSession.metadata = new MediaMetadata({ title: this.file.basename, artist: "Spring Start Here" });
    this.setMediaHandler("play", () => this.audio.play());
    this.setMediaHandler("pause", () => this.audio.pause());
    this.setMediaHandler("seekbackward", (details) => this.skip(-((details && details.seekOffset) || MEDIA_SESSION_SKIP_SECONDS)));
    this.setMediaHandler("seekforward", (details) => this.skip((details && details.seekOffset) || MEDIA_SESSION_SKIP_SECONDS));
    this.setMediaHandler("seekto", (details) => {
      if (details && details.seekTime !== undefined) {
        this.audio.currentTime = details.seekTime;
      }
    });
  }

  setMediaHandler(action, handler) {
    try {
      navigator.mediaSession.setActionHandler(action, handler);
    } catch (error) {
      console.warn("Spring Audio Follow: acción no disponible", action);
    }
  }

  restorePosition() {
    const saved = this.plugin.settings.positions[this.file.basename];
    if (saved > 0) {
      this.audio.currentTime = saved;
    }
  }

  toggle() {
    if (this.audio.paused) {
      this.audio.play().catch(() => new Notice("No se pudo reproducir el audio."));
    } else {
      this.audio.pause();
    }
  }

  skip(seconds) {
    this.audio.currentTime = Math.max(0, Math.min(this.audio.duration || 0, this.audio.currentTime + seconds));
  }

  seekFraction(fraction) {
    if (this.audio.duration > 0) {
      this.audio.currentTime = fraction * this.audio.duration;
    }
  }

  cycleRate() {
    const current = PLAYBACK_RATES.indexOf(this.audio.playbackRate);
    const next = PLAYBACK_RATES[(current + 1) % PLAYBACK_RATES.length];
    this.audio.playbackRate = next;
    this.plugin.settings.playbackRate = next;
    this.plugin.saveSettings();
    this.renderBar();
  }

  renderBar() {
    this.bar.render({
      playing: !this.audio.paused,
      rate: this.audio.playbackRate,
      time: this.audio.currentTime,
      duration: this.audio.duration || 0,
    });
  }

  startLoop() {
    if (this.frame !== null) {
      return;
    }
    const step = () => {
      this.frame = null;
      this.update("playing");
      const now = Date.now();
      if (now - this.lastUiUpdate >= UI_INTERVAL_MS) {
        this.lastUiUpdate = now;
        this.renderBar();
      }
      this.savePosition(false);
      if (!this.audio.paused) {
        this.frame = requestAnimationFrame(step);
      }
    };
    this.frame = requestAnimationFrame(step);
  }

  savePosition(force) {
    const now = Date.now();
    if (force || now - this.lastSave >= SAVE_INTERVAL_MS) {
      this.lastSave = now;
      this.plugin.savePosition(this.file.basename, this.audio.currentTime);
    }
  }

  findPreview() {
    const renderer = this.view.previewMode && this.view.previewMode.renderer;
    return (renderer && renderer.previewEl) || this.view.contentEl.querySelector(".markdown-preview-view");
  }

  attachTo(preview) {
    this.detach();
    this.preview = preview;
    this.stream = null;
    this.spanIndex = null;
    this.follower = new ScrollFollower(findScrollContainer(preview));
    this.tapSeeker = new TapSeeker(preview, this.plugin.settings.seekOnTap, (x, y) => this.seekToPoint(x, y));
    this.observer = new MutationObserver(() => {
      this.scheduleRepaint();
      this.scheduleRemap();
    });
    this.observer.observe(preview, { childList: true, subtree: true, characterData: true });
    this.applyAppearance();
  }

  detach() {
    if (this.observer) {
      this.observer.disconnect();
    }
    if (this.follower) {
      this.follower.dispose();
    }
    if (this.tapSeeker) {
      this.tapSeeker.dispose();
    }
    this.clearAppearance();
    cancelAnimationFrame(this.repaintFrame);
    this.repaintFrame = null;
    this.observer = null;
    this.follower = null;
    this.tapSeeker = null;
    this.preview = null;
    this.painter.clear();
  }

  // Moving a section in or out of the page collapses the ranges inside it, so paint again right away.
  scheduleRepaint() {
    if (this.repaintFrame !== null) {
      return;
    }
    this.repaintFrame = requestAnimationFrame(() => {
      this.repaintFrame = null;
      this.render("quiet");
    });
  }

  scheduleRemap() {
    clearTimeout(this.remapTimer);
    this.remapTimer = setTimeout(() => {
      this.stream = null;
      this.spanIndex = null;
      this.currentIndex = -2;
      this.currentWord = -2;
      this.update("quiet");
    }, REMAP_DELAY_MS);
  }

  applyAppearance() {
    if (!this.preview) {
      return;
    }
    const settings = this.plugin.settings;
    this.preview.classList.remove(...STYLE_CLASSES);
    this.preview.classList.add(`spring-audio-style-${settings.highlightStyle}`);
    this.preview.classList.toggle("spring-audio-dim", settings.dimText && this.hasStarted);
    if (settings.highlightColor) {
      this.preview.style.setProperty("--spring-audio-accent", settings.highlightColor);
    } else {
      this.preview.style.removeProperty("--spring-audio-accent");
    }
  }

  clearAppearance() {
    if (this.preview) {
      this.preview.classList.remove("spring-audio-dim", ...STYLE_CLASSES);
      this.preview.style.removeProperty("--spring-audio-accent");
    }
  }

  setSeekMode(mode) {
    if (this.tapSeeker) {
      this.tapSeeker.mode = mode;
    }
  }

  ensureMapping() {
    const preview = this.findPreview();
    if (!preview) {
      this.detach();
      return false;
    }
    if (preview !== this.preview) {
      this.attachTo(preview);
    }
    if (this.stream && this.sectionsChanged()) {
      this.stream = null;
    }
    if (!this.stream) {
      const sections = previewSections(this.view);
      this.sections =
        sections &&
        sections.map((section) => ({ section, root: section.el, rendered: section.rendered, line: section.start.line, endLine: section.end.line }));
      this.stream = new TextStream(this.sections || preview);
      this.spans = new CueMapper().map(this.stream, this.cues);
      this.spanIndex = new SpanIndex(this.spans);
      this.wordOffsets.clear();
    }
    return this.stream.entries.length > 0;
  }

  sectionsChanged() {
    const sections = previewSections(this.view);
    if (!sections || !this.sections) {
      return Boolean(sections) !== Boolean(this.sections);
    }
    return (
      sections.length !== this.sections.length ||
      sections.some((section, index) => section.el !== this.sections[index].root || section.rendered !== this.sections[index].rendered)
    );
  }

  isReadingView() {
    return !this.view.getMode || this.view.getMode() === "preview";
  }

  wordOffsetsFor(cueIndex) {
    let offsets = this.wordOffsets.get(cueIndex);
    if (!offsets) {
      const span = this.spans[cueIndex];
      offsets = this.scheduleFor(cueIndex).align(this.stream.text.slice(span.start, span.end));
      this.wordOffsets.set(cueIndex, offsets);
    }
    return offsets;
  }

  logOnce(reason, key = `${reason}:${this.currentIndex}`) {
    const cue = this.cues[this.currentIndex];
    if (cue.text === CODE_PLACEHOLDER || this.logged.has(key)) {
      return;
    }
    this.logged.add(key);
    console.debug(`Spring Audio Follow: ${reason}`, { frase: this.currentIndex, linea: cue.line, texto: cue.text.slice(0, 80) });
  }

  reveal(span, force) {
    if (!this.sections || !this.isReadingView() || (!force && this.follower.isPaused())) {
      return;
    }
    const block = this.stream.blockAt(span.start);
    if (block.section.shown !== false && !this.stream.locateStart(span.start).node.isConnected) {
      this.view.previewMode.applyScroll(block.line);
    }
  }

  update(mode) {
    const time = this.audio.currentTime;
    const cueIndex = this.timeline.indexAt(time);
    const wordIndex = this.wordIndexAt(cueIndex, time);
    const changed = cueIndex !== this.currentIndex || wordIndex !== this.currentWord;
    if (!changed && mode !== "force") {
      return;
    }
    this.currentIndex = cueIndex;
    this.currentWord = wordIndex;
    this.render(mode);
  }

  scheduleFor(cueIndex) {
    let schedule = this.schedules.get(cueIndex);
    if (!schedule) {
      schedule = new WordSchedule(cueText(this.cues[cueIndex]));
      this.schedules.set(cueIndex, schedule);
    }
    return schedule;
  }

  wordIndexAt(cueIndex, time) {
    if (cueIndex < 0) {
      return -1;
    }
    const cue = this.cues[cueIndex];
    const duration = Math.max(cue.end - cue.start, 0.001);
    return this.scheduleFor(cueIndex).indexAt((time - cue.start) / duration);
  }

  render(mode) {
    if (this.currentIndex >= 0 && !this.isReadingView()) {
      this.logOnce("el resaltado solo funciona en la vista de lectura", "reading-view");
    }
    if (this.currentIndex < 0 || !this.ensureMapping()) {
      this.painter.clear();
      return;
    }
    let span = this.spans[this.currentIndex];
    if (span && !this.stream.holds(span)) {
      this.stream = null;
      span = this.ensureMapping() ? this.spans[this.currentIndex] : null;
    }
    if (!span) {
      this.painter.clear();
      if (mode !== "quiet" && this.isReadingView() && !(this.sections || []).some((block) => !block.rendered)) {
        this.logOnce("frase no encontrada en la nota");
      }
      return;
    }
    const follows = mode === "force" || (mode === "playing" && this.plugin.settings.autoScroll);
    if (follows) {
      this.reveal(span, mode === "force");
    }
    const sentence = this.createRange(span.start, span.end);
    if (!sentence) {
      this.painter.clear();
      if (mode !== "quiet") {
        this.logOnce("la frase no está en pantalla (rango no disponible)");
      }
      if (!this.sections) {
        this.scheduleRemap();
      }
      return;
    }
    const ranges = { sentence };
    if (this.currentWord >= 0) {
      const word = this.scheduleFor(this.currentIndex).span(this.currentWord, span, this.wordOffsetsFor(this.currentIndex));
      ranges.spoken = this.createRange(span.start, word.end);
      ranges.word = this.createRange(word.start, word.end);
    }
    this.painter.paint(ranges);
    if (follows) {
      this.follower.follow(ranges.word || sentence, mode === "force");
    }
  }

  createRange(startIndex, endIndex) {
    if (endIndex <= startIndex) {
      return null;
    }
    const start = this.stream.locateStart(startIndex);
    const end = this.stream.locateEnd(endIndex);
    if (!start.node.isConnected || !end.node.isConnected) {
      return null;
    }
    const range = document.createRange();
    range.setStart(start.node, start.offset);
    range.setEnd(end.node, end.offset);
    return range;
  }

  seekToPoint(x, y) {
    if (!this.ensureMapping()) {
      return;
    }
    const caret = caretFromPoint(x, y);
    const streamIndex = caret ? this.stream.indexOfPoint(caret.node, caret.offset) : -1;
    const cueIndex = streamIndex >= 0 ? this.spanIndex.cueAt(streamIndex) : -1;
    if (cueIndex < 0) {
      return;
    }
    const cue = this.cues[cueIndex];
    const schedule = this.scheduleFor(cueIndex);
    const wordIndex = schedule.wordAtOffset(Math.max(0, streamIndex - this.spans[cueIndex].start), this.wordOffsetsFor(cueIndex));
    this.audio.currentTime = cue.start + schedule.startFraction(wordIndex) * (cue.end - cue.start) + 0.01;
    if (this.audio.paused) {
      this.audio.play().catch(() => new Notice("No se pudo reproducir el audio."));
    }
    this.update("playing");
  }

  recenter() {
    this.currentIndex = -2;
    this.currentWord = -2;
    this.update("force");
  }

  onLayoutChange() {
    this.stream = null;
    this.spanIndex = null;
    this.currentIndex = -2;
    this.currentWord = -2;
    this.update("quiet");
  }

  destroy() {
    this.savePosition(true);
    this.audio.pause();
    cancelAnimationFrame(this.frame);
    clearTimeout(this.remapTimer);
    this.detach();
    this.bar.destroy();
    this.view.contentEl.classList.remove("spring-audio-host", "spring-audio-active");
    if ("mediaSession" in navigator) {
      navigator.mediaSession.metadata = null;
    }
    this.audio.removeAttribute("src");
    this.audio.load();
  }
}

class SpringAudioSettingTab extends PluginSettingTab {
  constructor(app, plugin) {
    super(app, plugin);
    this.plugin = plugin;
  }

  display() {
    const { containerEl } = this;
    containerEl.empty();
    new Setting(containerEl)
      .setName("Carpeta de audio")
      .setDesc("Dentro de la bóveda. Se buscan <nota>.mp3 y <nota>.timing.json.")
      .addText((text) =>
        text.setValue(this.plugin.settings.audioFolder).onChange(async (value) => {
          this.plugin.settings.audioFolder = value.trim() || DEFAULT_SETTINGS.audioFolder;
          await this.plugin.saveSettings();
        })
      );
    new Setting(containerEl)
      .setName("Estilo del resaltado")
      .setDesc("Cómo se marca la frase que suena.")
      .addDropdown((dropdown) =>
        dropdown
          .addOptions({ soft: "Fondo suave", text: "Solo texto", underline: "Subrayado" })
          .setValue(this.plugin.settings.highlightStyle)
          .onChange(async (value) => {
            this.plugin.settings.highlightStyle = value;
            await this.plugin.saveSettings();
            this.plugin.applyAppearance();
          })
      );
    new Setting(containerEl)
      .setName("Color del resaltado")
      .setDesc("Por defecto usa el color de acento de tu tema.")
      .addColorPicker((picker) =>
        picker.setValue(this.plugin.settings.highlightColor || "#6c8cd5").onChange(async (value) => {
          this.plugin.settings.highlightColor = value;
          await this.plugin.saveSettings();
          this.plugin.applyAppearance();
        })
      )
      .addExtraButton((button) =>
        button
          .setIcon("rotate-ccw")
          .setTooltip("Usar el color del tema")
          .onClick(async () => {
            this.plugin.settings.highlightColor = "";
            await this.plugin.saveSettings();
            this.plugin.applyAppearance();
            this.display();
          })
      );
    new Setting(containerEl)
      .setName("Atenuar el resto del texto")
      .setDesc("Solo la frase que suena se ve con el color normal.")
      .addToggle((toggle) =>
        toggle.setValue(this.plugin.settings.dimText).onChange(async (value) => {
          this.plugin.settings.dimText = value;
          await this.plugin.saveSettings();
          this.plugin.applyAppearance();
        })
      );
    new Setting(containerEl)
      .setName("Desplazamiento automático")
      .setDesc("Mantiene la frase actual en pantalla. Se pausa 4 segundos si tú te desplazas.")
      .addToggle((toggle) =>
        toggle.setValue(this.plugin.settings.autoScroll).onChange(async (value) => {
          this.plugin.settings.autoScroll = value;
          await this.plugin.saveSettings();
        })
      );
    new Setting(containerEl)
      .setName("Tocar una frase para saltar a ella")
      .addDropdown((dropdown) =>
        dropdown
          .addOptions({ off: "Desactivado", double: "Doble toque", single: "Un toque" })
          .setValue(this.plugin.settings.seekOnTap)
          .onChange(async (value) => {
            this.plugin.settings.seekOnTap = value;
            await this.plugin.saveSettings();
            this.plugin.applySeekMode();
          })
      );
    new Setting(containerEl)
      .setName("Separación inferior del reproductor (px)")
      .setDesc("Súbela si la barra inferior de Obsidian en el iPhone la tapa.")
      .addText((text) =>
        text.setValue(String(this.plugin.settings.bottomOffset)).onChange(async (value) => {
          const parsed = Number(value);
          if (Number.isFinite(parsed) && parsed >= 0) {
            this.plugin.settings.bottomOffset = parsed;
            await this.plugin.saveSettings();
          }
        })
      );
  }
}

class SpringAudioFollowPlugin extends Plugin {
  async onload() {
    await this.loadSettings();
    this.session = null;
    this.queue = Promise.resolve();
    this.addSettingTab(new SpringAudioSettingTab(this.app, this));
    this.addRibbonIcon("headphones", "Spring Audio: mostrar u ocultar el reproductor", () => this.toggleSession());
    this.registerEvent(this.app.workspace.on("file-open", () => this.refresh()));
    this.registerEvent(this.app.workspace.on("layout-change", () => this.onLayoutChange()));
    this.addSessionCommand("spring-audio-toggle", "Reproducir o pausar el audio del capítulo", (session) => session.toggle());
    this.addSessionCommand("spring-audio-back", "Retroceder 15 segundos", (session) => session.skip(-SKIP_BACK_SECONDS));
    this.addSessionCommand("spring-audio-forward", "Avanzar 30 segundos", (session) => session.skip(SKIP_FORWARD_SECONDS));
    this.addSessionCommand("spring-audio-rate", "Cambiar la velocidad", (session) => session.cycleRate());
    this.addSessionCommand("spring-audio-recenter", "Ir a la frase que suena", (session) => session.recenter());
    this.app.workspace.onLayoutReady(() => this.refresh());
  }

  onunload() {
    this.closeSession();
  }

  addSessionCommand(id, name, action) {
    this.addCommand({
      id,
      name,
      checkCallback: (checking) => {
        if (!this.session) {
          return false;
        }
        if (!checking) {
          action(this.session);
        }
        return true;
      },
    });
  }

  async loadSettings() {
    const stored = await this.loadData();
    this.settings = Object.assign({}, DEFAULT_SETTINGS, stored);
    if (this.settings.bottomOffset === null || this.settings.bottomOffset === undefined) {
      this.settings.bottomOffset = Platform.isMobile ? 64 : 12;
    }
  }

  async saveSettings() {
    await this.saveData(this.settings);
  }

  savePosition(name, time) {
    this.settings.positions[name] = time;
    this.saveSettings();
  }

  refresh() {
    this.queue = this.queue.then(() => this.refreshNow()).catch((error) => console.error("Spring Audio Follow", error));
    return this.queue;
  }

  async refreshNow() {
    const view = this.app.workspace.getActiveViewOfType(MarkdownView);
    if (!view || !view.file) {
      this.closeSession();
      return;
    }
    if (this.session && this.session.file === view.file && this.session.view === view) {
      return;
    }
    this.closeSession();
    await this.openSession(view, false);
  }

  applyAppearance() {
    if (this.session) {
      this.session.applyAppearance();
    }
  }

  applySeekMode() {
    if (this.session) {
      this.session.setSeekMode(this.settings.seekOnTap);
    }
  }

  onLayoutChange() {
    if (this.session) {
      this.session.onLayoutChange();
    }
    this.refresh();
  }

  toggleSession() {
    if (this.session) {
      this.closeSession();
      return;
    }
    const view = this.app.workspace.getActiveViewOfType(MarkdownView);
    if (view && view.file) {
      this.openSession(view, true);
    }
  }

  async openSession(view, announceMissing) {
    const base = `${this.settings.audioFolder}/${view.file.basename}`;
    const audioFile = this.app.vault.getAbstractFileByPath(`${base}.mp3`);
    const timingFile = this.app.vault.getAbstractFileByPath(`${base}.timing.json`);
    if (!(audioFile instanceof TFile) || !(timingFile instanceof TFile)) {
      if (announceMissing) {
        new Notice(`No hay audio para esta nota. Se esperaba ${base}.mp3 y ${base}.timing.json`);
      }
      return;
    }
    const timing = await this.readTiming(timingFile);
    if (!timing) {
      return;
    }
    this.session = new AudioSession(this, view, view.file, this.app.vault.getResourcePath(audioFile), timing.cues);
  }

  async readTiming(timingFile) {
    try {
      const timing = JSON.parse(await this.app.vault.read(timingFile));
      if (timing.version !== TIMING_VERSION || !Array.isArray(timing.cues)) {
        throw new Error("formato desconocido");
      }
      return timing;
    } catch (error) {
      new Notice(`No se pudo leer ${timingFile.path}: ${error.message}`);
      return null;
    }
  }

  closeSession() {
    if (this.session) {
      this.session.destroy();
      this.session = null;
    }
  }
}

module.exports = SpringAudioFollowPlugin;
module.exports.internals = { normalizeText, TextStream, CueMapper, CueTimeline, SpanIndex, WordSchedule, formatTime, AudioSession, TapSeeker };
