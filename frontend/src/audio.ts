import stonesUrl from "./sounds/stones.wav";
import { readSounds, saveSounds, tones, type SoundChoices, type SoundKind } from "./sound-options";

// 每组依次是四次落盘、单提和多提，每段 250 毫秒。
const CLIP = 0.25;
const PLACEMENTS = 4;
const GROUP = PLACEMENTS + 2;
const CAPTURE_DELAY = 0.12;

class Sfx {
  private ctx?: AudioContext;
  private loading?: Promise<void>;
  private samples?: AudioBuffer;
  private selected = readSounds();
  private last = { game: -1, preview: -1 };
  private captures = new Map<AudioBufferSourceNode, number>();
  private previews = new Set<AudioBufferSourceNode>();
  private previewId = 0;
  private disposed = false;

  get choices(): SoundChoices {
    return this.selected;
  }

  apply(choices: SoundChoices): boolean {
    this.stopPreview();
    if (choices.capture !== this.selected.capture) this.cancelCapture();
    this.selected = { ...choices };
    return saveSounds(this.selected);
  }

  private async load(ctx: AudioContext): Promise<void> {
    const response = await fetch(stonesUrl);
    if (!response.ok) return;
    const samples = await ctx.decodeAudioData(await response.arrayBuffer());
    if (this.ctx === ctx) this.samples = samples;
  }

  /** 试听与对局共用一次解码。仅试听等待音频，行棋始终立即返回。 */
  async prepare(): Promise<void> {
    if (this.disposed) return;
    try {
      const AC = window.AudioContext ??
        (window as unknown as { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!AC) return;
      const ctx = this.ctx ??= new AC();
      this.loading ??= this.load(ctx);
      await Promise.all([this.loading, ctx.state === "suspended" ? ctx.resume() : undefined]);
    } catch {
      // 系统限制音频时保持静音。
    }
  }

  private play(choices: SoundChoices, captured: number, mode: "game" | "preview", delay = 0): boolean {
    const { ctx, samples } = this;
    if (!samples || ctx?.state !== "running") return false;
    const now = ctx.currentTime + delay;
    const start = (index: number, when: number) => {
      const source = ctx.createBufferSource();
      source.buffer = samples;
      source.connect(ctx.destination);
      source.start(when, index * CLIP, CLIP);
      if (mode === "preview") {
        this.previews.add(source);
        source.onended = () => this.previews.delete(source);
      } else if (when > now) {
        this.captures.set(source, when);
        source.onended = () => this.captures.delete(source);
      }
    };
    try {
      if (choices.stone !== "off") {
        // 试听不改变实战的上一声，相邻两手避开相同录音。
        const step = 1 + Math.floor(Math.random() * (PLACEMENTS - 1));
        this.last[mode] = (this.last[mode] + step) % PLACEMENTS;
        start(tones.indexOf(choices.stone) * GROUP + this.last[mode], now);
      }
      if (captured && choices.capture !== "off") {
        const first = tones.indexOf(choices.capture) * GROUP + PLACEMENTS;
        start(captured === 1 ? first : first + 1, now + (choices.stone === "off" ? 0 : CAPTURE_DELAY));
      }
      return true;
    } catch {
      // 播放设备失效也要继续渲染这一手。
      return false;
    }
  }

  move(captured: number): void {
    this.play(this.selected, captured, "game");
  }

  /** 选项只试听自己的声音，组合试听依次演示单提与多提。 */
  async preview(choices: SoundChoices, kind?: SoundKind): Promise<boolean> {
    this.stopPreview();
    const id = this.previewId;
    const draft: SoundChoices = {
      stone: kind === "capture" ? "off" : choices.stone,
      capture: kind === "stone" ? "off" : choices.capture,
    };
    if (draft.stone === "off" && draft.capture === "off") return true;
    await this.prepare();
    if (id !== this.previewId) return true;
    if (!this.play(draft, 1, "preview")) return false;
    return draft.capture === "off" || this.play(draft, 2, "preview", kind ? 0.4 : 0.65);
  }

  stopPreview(): void {
    this.previewId++;
    for (const source of this.previews) source.stop();
    this.previews.clear();
  }

  cancelCapture(): void {
    // 仅撤销尚未响起的收子声，让已经播放的尾音自然衰减。
    for (const [source, when] of this.captures) {
      if (when > source.context.currentTime) source.stop();
    }
    this.captures.clear();
  }

  dispose(): void {
    this.disposed = true;
    this.stopPreview();
    this.cancelCapture();
    void this.ctx?.close().catch(() => {});
    this.ctx = undefined;
    this.samples = undefined;
  }
}

export const sfx = new Sfx();
