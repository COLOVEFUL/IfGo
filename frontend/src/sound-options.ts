// 顺序与录音分组一致，静音没有对应的音频片段。
export const tones = ["classic", "wood", "bright", "soft", "off"] as const;
export const soundKinds = ["stone", "capture"] as const;
export type Tone = typeof tones[number];
export type SoundKind = typeof soundKinds[number];
export type SoundChoices = Readonly<Record<SoundKind, Tone>>;
export const defaultSounds: SoundChoices = { stone: "classic", capture: "classic" };
const key = "ifgo.sounds";

export function readSounds(): SoundChoices {
  try {
    const value = JSON.parse(localStorage.getItem(key) ?? "null");
    return {
      stone: tones.includes(value?.stone) ? value.stone : defaultSounds.stone,
      capture: tones.includes(value?.capture) ? value.capture : defaultSounds.capture,
    };
  } catch {
    return defaultSounds;
  }
}

export function saveSounds(value: SoundChoices): boolean {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}
