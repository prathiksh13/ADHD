import { Card, CardContent, CardHeader, CardTitle } from "@/components/ui/card";

const fields = [
  ["format", "Recording format"], ["montage", "Montage"], ["model_compatibility", "Compatibility"],
  ["input_channel_count", "Original channel count"], ["duration_seconds", "Duration (s)"],
  ["condition_source", "Condition label source"], ["original_sfreq_hz", "Original rate (Hz)"],
  ["final_sfreq_hz", "Analysis rate (Hz)"], ["reference", "Acquisition reference"],
  ["reference_compatibility", "Reference compatibility"], ["position_source", "Electrode positions"],
  ["voltage_unit_source", "Voltage calibration"], ["signal_quality", "Signal quality"],
  ["windows_accepted", "Accepted windows"], ["windows_rejected", "Rejected windows"],
  ["interpolation_method", "Interpolation method"], ["original_channels", "Original labels"],
  ["required_channels", "Target montage (26 electrodes)"], ["measured_channels", "Directly measured"],
  ["interpolated_channels", "Reconstructed"], ["missing_channels", "Unresolved targets"],
  ["donor_channels", "Interpolation donors"], ["bad_channels", "Bad channels"],
  ["excluded_channels", "Excluded channels"], ["unknown_channels", "Unrecognized labels"],
  ["max_nearest_angle_deg", "Largest target-to-donor angle (°)"], ["max_noise_gain", "Largest spline noise gain"],
  ["warnings", "Limitations"], ["reason", "Reason"],
] as const;

export type RecordingReport = { condition: string; entries: [string, string][] };

export function readRecordingReports(analysis: unknown): RecordingReport[] {
  if (!analysis || typeof analysis !== "object" || !("recordings" in analysis) || !Array.isArray(analysis.recordings)) return [];
  return analysis.recordings.slice(0, 2).flatMap((row) => {
    if (!row || !["Eyes Closed", "Eyes Open"].includes(row.condition)) return [];
    const entries: [string, string][] = [];
    for (const [key, label] of fields) {
      const value: unknown = row[key] ?? row.spatial_coverage?.[key];
      if (typeof value === "string" || (typeof value === "number" && Number.isFinite(value))) {
        entries.push([label, typeof value === "number" ? String(Number(value.toFixed(3))) : value]);
      } else if (Array.isArray(value) && value.every((item) => typeof item === "string")) {
        entries.push([label, value.join(", ") || "None"]);
      }
    }
    for (const band of ["delta", "theta", "alpha", "beta", "gamma"]) {
      const plv = row.mean_plv_by_band?.[band];
      if (typeof plv?.measured_pairs === "number") {
        let value = plv.measured_pairs.toFixed(3) + " measured pairs";
        if (typeof plv.pairs_with_estimates === "number") value += ", " + plv.pairs_with_estimates.toFixed(3) + " pairs including an estimate";
        entries.push([band + " mean PLV", value]);
      }
    }
    return [{ condition: row.condition, entries }];
  });
}

export function HarmonizationReport({ report }: { report: RecordingReport }) {
  return <Card>
    <CardHeader><CardTitle>{report.condition} montage report</CardTitle></CardHeader>
    <CardContent><dl className="grid gap-x-6 gap-y-2 text-sm sm:grid-cols-[auto_1fr]">
      {report.entries.map(([label, value]) => <div key={label} className="contents">
        <dt className="font-medium text-ink">{label}</dt><dd className="min-w-0 break-words text-ink-muted">{value}</dd>
      </div>)}
    </dl></CardContent>
  </Card>;
}
