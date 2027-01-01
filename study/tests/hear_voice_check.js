// Runs the real script of an Anki template against stubbed DOM, Audio and speech.
// Usage: node hear_voice_check.js <template.html>
'use strict';
const assert = require('assert');
const crypto = require('crypto');
const fs = require('fs');
const vm = require('vm');

const template = fs.readFileSync(process.argv[2], 'utf8');
const script = template.match(/<script>([\s\S]*?)<\/script>/)[1];
const switchCount = (template.match(/class="voice-switch"/g) || []).length;
const SPOKEN = 'Use @Primary on the bean.';
const JENNY = 'sr_jenny_' + crypto.createHash('sha1').update(SPOKEN).digest('hex') + '.mp3';
const tick = () => new Promise((resolve) => setImmediate(resolve));

class Node {
  constructor(tag, className, children) {
    this.tag = tag;
    this.classes = new Set((className || '').split(' ').filter(Boolean));
    this.children = children || [];
    this.hidden = false;
    for (const child of this.children) if (child instanceof Node) child.parentNode = this;
    this.classList = {
      add: (name) => this.classes.add(name),
      remove: (name) => this.classes.delete(name),
    };
  }
  matches(selector) {
    return selector.split(',').some((part) => {
      const names = part.trim().split('.');
      const tag = names.shift();
      return (!tag || tag === this.tag) && names.every((name) => this.classes.has(name));
    });
  }
  querySelectorAll(selector) {
    return this.children.flatMap((child) => (child instanceof Node
      ? (child.matches(selector) ? [child] : []).concat(child.querySelectorAll(selector))
      : []));
  }
  querySelector(selector) { return this.querySelectorAll(selector)[0] || null; }
  closest(selector) {
    for (let node = this; node; node = node.parentNode) if (node.matches(selector)) return node;
    return null;
  }
  cloneNode() {
    return new Node(this.tag, [...this.classes].join(' '),
      this.children.map((child) => (child instanceof Node ? child.cloneNode() : child)));
  }
  remove() { this.parentNode.children = this.parentNode.children.filter((child) => child !== this); }
  get textContent() {
    return this.children.map((child) => (child instanceof Node ? child.textContent : child)).join('');
  }
  set textContent(value) { this.children = [value]; }
}

function buildSide() {
  const speak = new Node('button', 'speak', ['Hear']);
  const switches = Array.from({ length: switchCount }, () => {
    const node = new Node('button', 'voice-switch', ['Voice: iPhone']);
    node.hidden = true;
    return node;
  });
  const sentence = new Node('div', 'sentence', [
    'Use ', new Node('code', '', ['@Primary']), ' on the bean.',
    new Node('pre', '', [new Node('code', 'language-java', ['class Hidden {}'])]),
    new Node('small', '', ['Spring Start Here']),
  ]);
  const root = new Node('body', '', [new Node('div', 'text-block', [sentence, speak, ...switches])]);
  return { root, speak, switches };
}

// options: windows, noSpeech, speechFails, audio ('ok' | 'missing' | 'rejects'), storage, storageThrows
function createPhone(options) {
  const log = [];
  const utterances = [];
  const audios = [];
  const storage = options.storage || new Map();
  const window = {};
  let side;

  const sandbox = {
    window, setTimeout: (fn, ms) => setTimeout(fn, Math.min(ms, 1)), clearTimeout, Promise, AbortController, URL,
    navigator: { userAgent: options.windows ? 'Mozilla/5.0 (Windows NT 10.0)' : 'Mozilla/5.0 (iPhone)' },
    document: { querySelectorAll: (selector) => side.root.querySelectorAll(selector) },
    localStorage: {
      getItem(key) { if (options.storageThrows) throw new Error('SecurityError'); return storage.has(key) ? storage.get(key) : null; },
      setItem(key, value) { if (options.storageThrows) throw new Error('SecurityError'); storage.set(key, String(value)); },
    },
    SpeechSynthesisUtterance: function (text) { this.text = text; },
    Audio: function (src) {
      const audio = this;
      audio.played = false;
      let current = src;
      Object.defineProperty(audio, 'src', {
        get: () => current,
        // Browsers report an error when the source is emptied.
        set: (value) => { current = value; setImmediate(() => audio.onerror && audio.onerror()); },
      });
      audio.pause = () => log.push('pause');
      audio.play = () => {
        log.push('audio ' + src);
        if (options.audio === 'missing') {
          setImmediate(() => audio.onerror && audio.onerror());
          return Promise.reject(new Error('NotSupportedError'));
        }
        if (options.audio === 'rejects') return Promise.reject(new Error('NotAllowedError'));
        return Promise.resolve();
      };
      audios.push(audio);
    },
    fetch(url, init) {
      log.push('fetch ' + url + (init.body ? ' ' + init.body : ''));
      return Promise.resolve({ ok: true, headers: { get: () => 'application/json' }, json: () => Promise.resolve({ spoken: !options.helperFails }) });
    },
  };
  if (options.windows) sandbox.pycmd = function () {};
  if (!options.noSpeech) {
    let speaking = null;
    sandbox.speechSynthesis = window.speechSynthesis = {
      getVoices: () => options.voices || [],
      speak(utterance) {
        log.push('speech ' + utterance.text);
        utterances.push(utterance);
        speaking = utterance;
        if (options.speechFails) setImmediate(() => utterance.onerror());
      },
      // WebKit reports a cancelled utterance as an error.
      cancel() {
        const stopped = speaking;
        speaking = null;
        if (stopped) setImmediate(() => stopped.onerror && stopped.onerror());
      },
    };
  }
  vm.createContext(sandbox);
  return {
    log, utterances, audios, storage,
    get side() { return side; },
    render() { side = buildSide(); vm.runInContext(script, sandbox); },
    hear() { window.srSpeak(side.speak); },
    switchVoice() { window.srSwitchVoice(); },
    labels() { return side.switches.map((node) => node.textContent); },
    speaking() { return side.speak.classes.has('is-speaking'); },
    take() { return log.splice(0).filter((line) => line !== 'pause'); },
    async settle() { for (let i = 0; i < 12; i++) await tick(); },
  };
}

function phone(options) {
  const made = createPhone(options || {});
  made.render();
  return made;
}

const checks = {
  async 'iPhone is the default, skips pre and reads inline code'() {
    const p = phone();
    assert.deepStrictEqual(p.labels(), ['Voice: iPhone']);
    assert.strictEqual(p.side.switches[0].hidden, false);
    p.hear();
    assert.strictEqual(p.speaking(), true);
    p.utterances[0].onend();
    await p.settle();
    assert.deepStrictEqual(p.take(), ['speech ' + SPOKEN]);
    assert.strictEqual(p.speaking(), false);
  },
  async 'a default voice named Siri does not divert iPhone mode'() {
    const p = phone({ voices: [{ name: 'Siri', voiceURI: 'siri', lang: 'en-US', default: true }] });
    p.hear();
    await p.settle();
    assert.deepStrictEqual(p.take(), ['speech ' + SPOKEN]);
  },
  async 'Jenny mode plays the saved audio only'() {
    const p = phone();
    p.switchVoice();
    assert.deepStrictEqual(p.labels(), ['Voice: Jenny']);
    p.hear();
    await p.settle();
    assert.strictEqual(p.speaking(), true);
    p.audios[0].onended();
    assert.deepStrictEqual(p.take(), ['audio ' + JENNY]);
    assert.strictEqual(p.speaking(), false);
  },
  async 'iPhone mode falls back to Jenny once'() {
    for (const broken of [{ noSpeech: true }, { speechFails: true }]) {
      const p = phone(broken);
      p.hear();
      await p.settle();
      assert.deepStrictEqual(p.take().slice(-1), ['audio ' + JENNY]);
      assert.strictEqual(p.audios.length, 1);
      assert.strictEqual(p.speaking(), true);
    }
  },
  async 'Jenny mode falls back to speech once'() {
    for (const audio of ['missing', 'rejects']) {
      const p = phone({ audio });
      p.switchVoice();
      p.hear();
      await p.settle();
      assert.deepStrictEqual(p.take(), ['audio ' + JENNY, 'speech ' + SPOKEN]);
      assert.strictEqual(p.speaking(), true);
    }
  },
  async 'both voices failing stops after one try each'() {
    for (const start of ['iphone', 'jenny']) {
      const p = phone({ audio: 'missing', speechFails: true });
      if (start === 'jenny') p.switchVoice();
      p.hear();
      await p.settle();
      assert.strictEqual(p.take().length, 2);
      assert.strictEqual(p.speaking(), false);
    }
  },
  async 'changing the switch stops playback without starting the other voice'() {
    const p = phone();
    p.hear();
    p.switchVoice();
    await p.settle();
    assert.deepStrictEqual(p.take(), ['speech ' + SPOKEN]);
    assert.strictEqual(p.speaking(), false);
    p.hear();
    p.switchVoice();
    await p.settle();
    assert.ok(p.log.includes('pause'));
    assert.deepStrictEqual(p.take(), ['audio ' + JENNY]);
    assert.strictEqual(p.speaking(), false);
  },
  async 'tapping Hear twice restarts the same voice'() {
    for (const start of ['iphone', 'jenny']) {
      const p = phone();
      if (start === 'jenny') p.switchVoice();
      p.hear();
      p.hear();
      await p.settle();
      const line = start === 'jenny' ? 'audio ' + JENNY : 'speech ' + SPOKEN;
      assert.deepStrictEqual(p.take(), [line, line]);
      assert.strictEqual(p.speaking(), true);
    }
  },
  async 'turning the card stops the previous side'() {
    for (const start of ['iphone', 'jenny']) {
      const p = phone();
      if (start === 'jenny') p.switchVoice();
      p.hear();
      p.render();
      await p.settle();
      if (start === 'jenny') assert.ok(p.log.includes('pause'));
      assert.strictEqual(p.take().length, 1);
    }
  },
  async 'the choice survives a new card and an app restart'() {
    const p = phone();
    p.switchVoice();
    p.render();
    assert.deepStrictEqual(p.labels(), ['Voice: Jenny']);
    const restarted = phone({ storage: p.storage });
    assert.deepStrictEqual(restarted.labels(), ['Voice: Jenny']);
    restarted.switchVoice();
    assert.deepStrictEqual(phone({ storage: p.storage }).labels(), ['Voice: iPhone']);
  },
  async 'a blocked localStorage still keeps the choice in memory'() {
    const p = phone({ storageThrows: true });
    assert.deepStrictEqual(p.labels(), ['Voice: iPhone']);
    p.switchVoice();
    p.render();
    assert.deepStrictEqual(p.labels(), ['Voice: Jenny']);
    p.hear();
    await p.settle();
    assert.deepStrictEqual(p.take(), ['audio ' + JENNY]);
  },
  async 'Windows Desktop keeps the local helper and hides the switch'() {
    const p = phone({ windows: true, storage: new Map([['sr_hear_voice', 'jenny']]) });
    assert.strictEqual(p.side.switches[0].hidden, true);
    p.hear();
    await p.settle();
    const body = JSON.stringify({ text: SPOKEN });
    assert.deepStrictEqual(p.take(), ['fetch http://127.0.0.1:18765/health', 'fetch http://127.0.0.1:18765/speak ' + body]);
  },
};

(async () => {
  assert.strictEqual(switchCount, 1, 'one switch per side');
  let failed = 0;
  for (const [name, check] of Object.entries(checks)) {
    try { await check(); console.log('ok   ' + name); }
    catch (error) { failed++; console.log('FAIL ' + name + '\n' + error.stack); }
  }
  process.exit(failed ? 1 : 0);
})();
