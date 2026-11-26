export type AlertPreset = "chime" | "pulse" | "bell";

export interface AttentionChimeOptions {
  volume?: number;
  preset?: AlertPreset;
}

const PRESETS: Record<AlertPreset, ReadonlyArray<readonly [number, number, number]>> = {
  // [frequencyHz, startOffsetSec, durationSec]
  chime: [
    [440, 0, 0.27],
    [554, 0.23, 0.27],
  ],
  pulse: [
    [523.25, 0, 0.16],
    [523.25, 0.22, 0.16],
    [659.25, 0.44, 0.24],
  ],
  bell: [
    [587.33, 0, 0.35],
    [880, 0.08, 0.35],
  ],
};

/** Soft, configurable distraction alert cue, created/resumed from a user gesture. */
export class AttentionChime {
  private context: AudioContext | null = null;
  private voices = new Set<OscillatorNode>();
  private playing = false;
  private volume = 0.7;
  private preset: AlertPreset = "chime";

  get ready() {
    return this.context?.state === "running";
  }

  setOptions(options: AttentionChimeOptions) {
    if (typeof options.volume === "number" && Number.isFinite(options.volume)) {
      this.volume = Math.min(1, Math.max(0, options.volume));
    }
    if (options.preset && options.preset in PRESETS) {
      this.preset = options.preset;
    }
  }

  async prime() {
    if (typeof AudioContext === "undefined") return;
    if (!this.context || this.context.state === "closed") {
      this.context = new AudioContext({ latencyHint: "interactive" });
    }
    if (this.context.state === "suspended") {
      await this.context.resume();
    }
  }

  async play() {
    const ctx = this.context;
    if (!ctx || ctx.state !== "running" || this.volume <= 0) return;
    this.stop();
    this.playing = true;

    // Gentle but clearly audible gain range (0.02..0.24) so alerts are heard without startling.
    const peakGain = Math.max(0.02, Math.min(0.24, this.volume * 0.24));
    const notes = PRESETS[this.preset];
    let remaining = notes.length;

    for (const [frequency, offset, duration] of notes) {
      const oscillator = ctx.createOscillator();
      const gain = ctx.createGain();
      const start = ctx.currentTime + offset;
      oscillator.type = this.preset === "bell" ? "triangle" : "sine";
      oscillator.frequency.setValueAtTime(frequency, start);
      gain.gain.setValueAtTime(0.0001, start);
      gain.gain.exponentialRampToValueAtTime(peakGain, start + 0.025);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + Math.max(0.08, duration - 0.02));
      oscillator.connect(gain);
      gain.connect(ctx.destination);
      this.voices.add(oscillator);
      oscillator.onended = () => {
        this.voices.delete(oscillator);
        remaining -= 1;
        if (remaining <= 0) this.playing = false;
        oscillator.disconnect();
        gain.disconnect();
      };
      oscillator.start(start);
      oscillator.stop(start + duration);
    }
  }

  get isPlaying() {
    return this.playing;
  }

  stop() {
    this.playing = false;
    for (const voice of this.voices) {
      try {
        voice.stop();
      } catch {
        /* already ended */
      }
    }
    this.voices.clear();
  }

  async close() {
    this.stop();
    const context = this.context;
    this.context = null;
    if (context && context.state !== "closed") {
      await context.close();
    }
  }
}
