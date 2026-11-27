"use client";
import Image from "next/image";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { chartColors } from "@/components/charts/chart-tokens";
import { EegSignalPlot, readSignalPreview, type SignalPreview } from "./eeg-signal-plot";

export interface EegVisualization {
  condition: string;
  mapping: { input_channel_count: number; measured_channels: string[]; interpolated_channels: string[]; excluded_channel_count: number; voltage_unit_source?: string };
  topomap_png_base64?: string;
  waveform_png_base64?: string;
  bands: string[];
  relative_band_power_percent: number[];
  spectrum_hz: number[];
  spectrum_db_uv2_hz: number[];
  signal_preview?: SignalPreview;
  description: string;
}
const numbers = (value: unknown): value is number[] => Array.isArray(value) && value.length > 0 && value.length <= 10000 && value.every(n => typeof n === "number" && Number.isFinite(n));
const names = (value: unknown): value is string[] => Array.isArray(value) && value.length <= 256 && value.every(n => typeof n === "string" && n.length <= 64);
const png = (value: unknown) => value === undefined || (typeof value === "string" && value.length <= 4000000 && /^iVBORw0KGgo[A-Za-z0-9+/=]+$/.test(value));
export function readEegVisualizations(value: unknown): EegVisualization[] {
  if (!Array.isArray(value)) return [];
  return value.slice(0, 2).flatMap(item => {
    if (!item || typeof item !== "object") return [];
    const v = item as Record<string, unknown>, m = v.mapping as EegVisualization["mapping"] | undefined;
    const preview = readSignalPreview(v.signal_preview);
    if ((v.signal_preview !== undefined && !preview) || !m || (m.voltage_unit_source !== undefined && typeof m.voltage_unit_source !== "string") || typeof v.description !== "string" || v.description.length > 2000 || !["Eyes Closed", "Eyes Open"].includes(String(v.condition)) || !names(m.measured_channels) || !names(m.interpolated_channels) || !Number.isInteger(m.input_channel_count) || !Number.isInteger(m.excluded_channel_count)
      || typeof v.condition !== "string" || !names(v.bands) || v.bands.length !== 5
      || !numbers(v.relative_band_power_percent) || v.relative_band_power_percent.length !== 5 || v.relative_band_power_percent.some(n => n < 0 || n > 100)
      || !numbers(v.spectrum_hz) || !numbers(v.spectrum_db_uv2_hz) || v.spectrum_hz.length !== v.spectrum_db_uv2_hz.length
      || !png(v.topomap_png_base64) || !png(v.waveform_png_base64)) return [];
    return [{ ...v, signal_preview: preview ?? undefined } as unknown as EegVisualization];
  });
}
function RecordingPlots({ value }: { value: EegVisualization }) {
  const [allChannels, setAllChannels] = useState(false);
  const preview = value.signal_preview && (allChannels ? value.signal_preview : { ...value.signal_preview, channels: value.signal_preview.channels.slice(0, 8), samples: value.signal_preview.samples.slice(0, 8) });
  const bands = value.bands.map((name, index) => ({ name, power: value.relative_band_power_percent[index] }));
  const spectrum = value.spectrum_hz.map((hz, index) => ({ hz, power: value.spectrum_db_uv2_hz[index] }));
  const image = `data:image/png;base64,${value.topomap_png_base64}`;
  return <section className="min-w-0 max-w-full space-y-4 rounded-xl border border-line bg-surface p-4" aria-label={`${value.condition} signal analysis`}>
    <h3 className="text-lg font-semibold">{value.condition}: waves, scalp maps and frequency analysis</h3>
    <p className="text-sm text-ink-muted">{value.mapping.input_channel_count} input channels · {value.mapping.measured_channels.length} measured model electrodes · {value.mapping.interpolated_channels.length} interpolated · {value.mapping.excluded_channel_count} channels outside the directly measured target set.</p>
    {value.mapping.voltage_unit_source ? <p className="text-xs text-ink-muted">Voltage scaling: {value.mapping.voltage_unit_source}</p> : null}
    <details className="text-sm text-ink-muted"><summary className="cursor-pointer">Electrodes in the analysis</summary><p className="mt-2">Measured: {value.mapping.measured_channels.join(", ")}</p><p>Interpolated: {value.mapping.interpolated_channels.join(", ") || "None"}</p></details>
    {value.topomap_png_base64 && <div className="min-w-0 max-w-full overflow-x-auto rounded-lg border border-line bg-white"><Image unoptimized src={image} alt={`${value.condition} scalp maps of delta, theta, alpha, beta and gamma relative power; crosses mark interpolated electrodes`} width={1400} height={380} className="min-w-[900px] w-full" /></div>}
    <p className="text-xs leading-5 text-ink-muted">{value.description}</p>
    {value.topomap_png_base64 && <a href={image} download={`scalp-power-${value.condition.replaceAll(" ", "-").toLowerCase()}.png`} className="inline-block rounded-lg border border-line-strong px-3 py-2 text-sm font-medium hover:bg-brand-50">Download scalp maps (PNG)</a>}
    <div className="grid min-w-0 gap-4 xl:grid-cols-2">
      <div className="min-w-0" role="img" aria-label={`${value.condition} mean measured-channel band power chart`}><h4 className="mb-2 text-sm font-semibold">Mean relative band power (%)</h4><ResponsiveContainer width="100%" height={240}><BarChart data={bands}><CartesianGrid stroke={chartColors.grid} vertical={false} /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis domain={[0, 100]} tick={{ fontSize: 11 }} /><Tooltip formatter={value => `${Number(value).toFixed(2)}%`} /><Bar dataKey="power" name="Relative power" fill={chartColors.brand} radius={[4, 4, 0, 0]} /></BarChart></ResponsiveContainer></div>
      <div className="min-w-0" role="img" aria-label={`${value.condition} power spectral density chart`}><h4 className="mb-2 text-sm font-semibold">Power spectrum (dB µV²/Hz; 1–45 Hz)</h4><ResponsiveContainer width="100%" height={240}><LineChart data={spectrum}><CartesianGrid stroke={chartColors.grid} /><XAxis type="number" dataKey="hz" domain={[1, 45]} tick={{ fontSize: 11 }} unit=" Hz" /><YAxis tick={{ fontSize: 11 }} /><Tooltip labelFormatter={value => `${Number(value).toFixed(1)} Hz`} formatter={value => `${Number(value).toFixed(2)} dB µV²/Hz`} /><Line dataKey="power" name="Mean measured-channel PSD" type="linear" stroke={chartColors.brand} strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div>
    </div>
    {preview && <><label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={allChannels} onChange={event => setAllChannels(event.target.checked)} />Show all {value.signal_preview!.channels.length} measured channels in the waveform</label>
    <EegSignalPlot preview={preview} /></>}
    {!preview && value.waveform_png_base64 && <Image unoptimized src={"data:image/png;base64," + value.waveform_png_base64} width={1200} height={650} className="h-auto w-full" alt={value.condition + " saved EEG waveform plot"}/>}
  </section>;
}
export function EegAnalysisPlots({ values }: { values: EegVisualization[] }) {
  return <div className="min-w-0 space-y-6">{values.map(value => <RecordingPlots key={value.condition} value={value} />)}</div>;
}
