import { describe, expect, it } from "vitest";
import { readEegVisualizations } from "./eeg-analysis-plots";
const value = {
  condition: "Eyes Closed", description: "Measured scalp signal power",
  mapping: { input_channel_count: 19, measured_channels: ["Fp1"], interpolated_channels: [], excluded_channel_count: 0 },
  topomap_png_base64: "iVBORw0KGgoAAAANSUhEUg==", bands: ["delta", "theta", "alpha", "beta", "gamma"],
  relative_band_power_percent: [10, 40, 30, 15, 5], spectrum_hz: [1, 6, 10], spectrum_db_uv2_hz: [0, 10, 2],
  signal_preview: { channels: ["Fp1"], samples: [[1, 2, 1]], sample_rate_hz: 125, duration_seconds: .024, description: "Measured segment" },
};
describe("transient EEG analysis plots", () => {
  it("accepts finite EEG data with a local PNG image", () => expect(readEegVisualizations([value])).toHaveLength(1));
  it("restores historical numeric charts and plot images without raw signal samples", () => {
    const { signal_preview, topomap_png_base64, ...stored } = value;
    void signal_preview;
    expect(readEegVisualizations([stored])).toHaveLength(1);
    expect(readEegVisualizations([{ ...stored, topomap_png_base64, waveform_png_base64: topomap_png_base64 }])).toHaveLength(1);
  });
  it("rejects malformed spectra, nonfinite power and remote image URLs", () => {
    expect(readEegVisualizations([{ ...value, spectrum_hz: [1] }])).toEqual([]);
    expect(readEegVisualizations([{ ...value, relative_band_power_percent: [NaN, 1, 2, 3, 4] }])).toEqual([]);
    expect(readEegVisualizations([{ ...value, topomap_png_base64: "https://example.test/participant-image" }])).toEqual([]);
    expect(readEegVisualizations([{ ...value, description: {} }])).toEqual([]);
  });
});
