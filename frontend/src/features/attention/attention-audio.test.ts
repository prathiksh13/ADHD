import { afterEach, expect, it, vi } from "vitest";
import { AttentionChime } from "./attention-audio";

afterEach(() => vi.unstubAllGlobals());
it("preloads the digital buzzer once, plays at the selected volume and stops on recovery", async () => {
  const bytes = new ArrayBuffer(8);
  const buffer = {};
  const fetchAsset = vi.fn().mockResolvedValue({ ok: true, arrayBuffer: async () => bytes });
  vi.stubGlobal("fetch", fetchAsset);
  const source = { buffer: null, connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn() };
  const gain = { gain: { value: 0 }, connect: vi.fn(), disconnect: vi.fn() };
  const context = {
    state: "suspended", currentTime: 10, destination: {},
    resume: vi.fn(async () => { context.state = "running"; }), close: vi.fn(),
    decodeAudioData: vi.fn().mockResolvedValue(buffer),
    createBufferSource: () => source,
    createGain: () => gain,
  };
  vi.stubGlobal("AudioContext", class { constructor() { return context; } });
  const chime = new AttentionChime();
  await chime.play(); expect(source.start).not.toHaveBeenCalled();
  await chime.prime(); expect(context.resume).toHaveBeenCalledOnce(); expect(chime.ready).toBe(true);
  chime.setOptions({ volume: 0.25, preset: "chime" });
  await chime.play();
  expect(fetchAsset).toHaveBeenCalledExactlyOnceWith("/audio/distraction-buzzer.wav");
  expect(context.decodeAudioData).toHaveBeenCalledWith(bytes);
  expect(source.buffer).toBe(buffer);
  expect(gain.gain.value).toBe(0.25);
  expect(source.start).toHaveBeenCalledOnce();
  chime.stop();
  expect(source.stop).toHaveBeenCalledOnce();
  expect(chime.isPlaying).toBe(false);
  await chime.close(); expect(context.close).toHaveBeenCalledOnce(); expect(chime.ready).toBe(false);
});
