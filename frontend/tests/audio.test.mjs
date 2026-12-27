import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";
import { createServer } from "vite";
import { defaultSounds, readSounds, tones } from "../src/sound-options.ts";

test("声音偏好按项容错，外观偏好不参与选音", () => {
  globalThis.localStorage = {
    getItem(key) {
      assert.equal(key, "ifgo.sounds");
      return '{"stone":"__proto__","capture":"soft"}';
    },
  };
  assert.deepEqual(readSounds(), { stone: "classic", capture: "soft" });
  for (const stone of tones) for (const capture of tones) {
    localStorage.getItem = () => JSON.stringify({ stone, capture });
    assert.deepEqual(readSounds(), { stone, capture });
  }
  for (const raw of [null, "null", "bad", "{}", '{"stone":0,"capture":false}']) {
    localStorage.getItem = () => raw;
    assert.deepEqual(readSounds(), defaultSounds);
  }
  localStorage.getItem = () => { throw new Error("blocked"); };
  assert.deepEqual(readSounds(), defaultSounds);
});

test("离线录音的落子、单提和多提片段完整且音量有别", () => {
  const wav = readFileSync("src/sounds/stones.wav");
  assert.equal(wav.toString("ascii", 0, 4), "RIFF");
  assert.equal(wav.readUInt16LE(22), 1);
  assert.equal(wav.readUInt32LE(24), 32000);
  assert.equal(wav.readUInt16LE(34), 16);
  const length = 8000 * 2;
  const data = wav.subarray(wav.indexOf("data") + 8);
  assert.equal(data.length, (tones.length - 1) * 6 * length);
  const clips = new Set();
  const stone = [], capture = [];
  for (let p = 0; p < data.length; p += length) {
    const clip = data.subarray(p, p + length);
    clips.add(clip.toString("base64"));
    assert.equal(clip.readInt16LE(0), 0);
    assert.equal(clip.readInt16LE(length - 2), 0);
    let energy = 0;
    for (let i = 0; i < length; i += 2) energy += clip.readInt16LE(i) ** 2;
    assert.ok(energy > 0);
    ((p / length) % 6 < 4 ? stone : capture).push(energy);
  }
  assert.equal(clips.size, 24);
  assert.ok(Math.max(...capture) < Math.min(...stone));
});

test("慢解码只播放最后的试听，组合、静音、取消和实战互不串音", async () => {
  const vite = await createServer({configFile:false,server:{middlewareMode:true,ws:false,hmr:false,watch:null},
    optimizeDeps:{noDiscovery:true}});
  const { sfx } = await vite.ssrLoadModule("/src/audio.ts");
  await vite.close();
  const calls = [];
  const ready = Promise.withResolvers();
  let requests = 0;
  globalThis.fetch = async () => {
    requests++;
    return { ok: true, arrayBuffer: () => ready.promise };
  };
  globalThis.window = { AudioContext: class {
    state = "running";
    currentTime = 0;
    async decodeAudioData() { return {}; }
    createBufferSource() {
      return {
        context: this, connect() {},
        start(time, offset) { calls.push({ time, offset, source: this }); },
        stop() { this.stopped = true; },
      };
    }
    async close() {}
  }};
  const pair = { stone: "wood", capture: "bright" };
  const first = sfx.preview(defaultSounds, "stone");
  const second = sfx.preview(pair, "capture");
  ready.resolve();
  await Promise.all([first, second]);
  assert.equal(requests, 1);
  assert.deepEqual(calls.map(c => c.offset), [4, 4.25]);
  sfx.stopPreview();
  assert.ok(calls.every(c => c.source.stopped));
  calls.length = 0;
  sfx.move(1);
  assert.equal(calls[1].offset, 1);
  await sfx.preview(pair);
  sfx.stopPreview();
  assert.ok(calls.length === 6 && !calls[1].source.stopped);
  assert.ok(calls.slice(2).every(c => c.source.stopped));
  assert.equal(calls[3].offset, 4);
  assert.equal(calls[5].offset, 4.25);
  calls.length = 0;
  sfx.apply({ ...pair, stone: "off" });
  sfx.move(0);
  sfx.move(3);
  assert.deepEqual(calls.map(c => c.offset), [4.25]);
  sfx.apply({ ...pair, capture: "off" });
  sfx.move(2);
  assert.equal(calls.length, 2);
  assert.ok(calls[1].offset >= 1.5 && calls[1].offset < 2.5);
  sfx.apply({ stone: "off", capture: "off" });
  sfx.move(1);
  const pending = sfx.preview(pair);
  sfx.dispose();
  await pending;
  assert.equal(calls.length, 2);
});
