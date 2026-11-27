export type AlertPreset = "chime" | "pulse" | "bell";

export interface AttentionChimeOptions {
  volume?: number;
  preset?: AlertPreset;
}

// The persisted "chime" preference selects the default digital alarm recording.
const PRESETS: Record<Exclude<AlertPreset, "chime">, ReadonlyArray<readonly [number, number, number]>> = {
  // [frequencyHz, startOffsetSec, durationSec]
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
  private voices = new Set<AudioScheduledSourceNode>();
  private buzzer: AudioBuffer | null = null;
  private loading: Promise<void> | null = null;
  private volume = 0.7;
  private preset: AlertPreset = "chime";

  get ready() {
    return this.context?.state === "running" && (this.preset !== "chime" || this.buzzer !== null);
  }

  setOptions(options: AttentionChimeOptions) {
    if (typeof options.volume === "number" && Number.isFinite(options.volume)) {
      this.volume = Math.min(1, Math.max(0, options.volume));
    }
    if (options.preset) {
      this.preset = options.preset;
      if (this.preset === "chime" && this.context?.state === "running") {
        void this.loadBuzzer(this.context).catch(() => {});
      }
    }
  }

  private async loadBuzzer(ctx: AudioContext): Promise<void> {
    if (this.buzzer) return;
    this.loading ??= fetch("/audio/distraction-buzzer.wav")
      .then(async (response) => {
        if (!response.ok) throw new Error("Distraction buzzer unavailable.");
        this.buzzer = await ctx.decodeAudioData(await response.arrayBuffer());
      })
      .finally(() => { this.loading = null; });
    return this.loading;
  }

  async prime() {
    if (typeof AudioContext === "undefined") return;
    if (!this.context || this.context.state === "closed") {
      this.context = new AudioContext({ latencyHint: "interactive" });
    }
    const ctx = this.context;
    const resumed = ctx.state === "suspended" ? ctx.resume() : undefined;
    await Promise.all([resumed, this.preset === "chime" ? this.loadBuzzer(ctx) : undefined]);
  }

  async play() {
    const ctx = this.context;
    if (!ctx || ctx.state !== "running" || this.volume <= 0) return;
    this.stop();
    if (this.preset === "chime") {
      if (!this.buzzer) return;
      const source = ctx.createBufferSource();
      const gain = ctx.createGain();
      source.buffer = this.buzzer;
      gain.gain.value = this.volume;
      source.connect(gain);
      gain.connect(ctx.destination);
      this.voices.add(source);
      source.onended = () => {
        this.voices.delete(source);
        source.disconnect();
        gain.disconnect();
      };
      source.start();
      return;
    }

    // Gentle but clearly audible gain range (0.02..0.24) so alerts are heard without startling.
    const peakGain = Math.max(0.02, Math.min(0.24, this.volume * 0.24));
    const notes = PRESETS[this.preset];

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
        oscillator.disconnect();
        gain.disconnect();
      };
      oscillator.start(start);
      oscillator.stop(start + duration);
    }
  }

  get isPlaying() {
    return this.voices.size > 0;
  }

  stop() {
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
