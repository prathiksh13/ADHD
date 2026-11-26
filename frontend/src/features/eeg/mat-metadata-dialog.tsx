"use client";

import { useState } from "react";
import { Alert } from "@/components/ui/alert";
import { Badge } from "@/components/ui/badge";
import { Input, Label } from "@/components/ui/input";

export interface MatVariableInfo {
  name: string;
  shape: [number, number];
  dtype: string;
}

export interface MatInspectResponse {
  variables: MatVariableInfo[];
  detected: {
    data_variable: string | null;
    labels: string[] | null;
    sfreq: number | null;
    units: string | null;
    condition: string | null;
    reference: string | null;
  };
  missing: string[];
}

export interface MatMetadataOverride {
  data_variable: string;
  orientation: "auto" | "channels_by_samples" | "samples_by_channels";
  channels: string[];
  sfreq: number;
  units: "uV" | "mV" | "V" | "nV";
  condition: "Eyes Closed" | "Eyes Open";
  reference?: string;
  confirmed: boolean;
}

const MONTAGE_PRESETS: Record<string, { label: string; channels: string[] }> = {
  "19-10-20": {
    label: "Standard 19-channel 10-20 (Fp1..O2)",
    channels: [
      "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8",
      "T7", "C3", "Cz", "C4", "T8",
      "P7", "P3", "Pz", "P4", "P8", "O1", "O2",
    ],
  },
  "26-tdbrain": {
    label: "26-channel TDBRAIN 10-20",
    channels: [
      "Fp1", "Fp2", "F7", "F3", "Fz", "F4", "F8",
      "FC3", "FCz", "FC4", "T7", "C3", "Cz", "C4", "T8",
      "CP3", "CPz", "CP4", "P7", "P3", "Pz", "P4", "P8",
      "O1", "Oz", "O2",
    ],
  },
};

export function MatMetadataDialog({
  title,
  defaultCondition,
  inspected,
  value,
  onChange,
}: {
  title: string;
  defaultCondition: "Eyes Closed" | "Eyes Open";
  inspected: MatInspectResponse;
  value: MatMetadataOverride;
  onChange: (next: MatMetadataOverride) => void;
}) {
  const [presetKey, setPresetKey] = useState<string>("custom");
  const [channelText, setChannelText] = useState<string>(() =>
    value.channels.join(", "),
  );

  function applyPreset(key: string) {
    setPresetKey(key);
    if (key in MONTAGE_PRESETS) {
      const channels = MONTAGE_PRESETS[key].channels;
      setChannelText(channels.join(", "));
      onChange({ ...value, channels, confirmed: false });
    }
  }

  function handleChannelInput(raw: string) {
    setChannelText(raw);
    setPresetKey("custom");
    const parsed = raw
      .split(/[\s,;]+/)
      .map((item) => item.trim())
      .filter(Boolean);
    onChange({ ...value, channels: parsed });
  }

  const selectedVar = inspected.variables.find(
    (v) => v.name === value.data_variable,
  );

  return (
    <div className="space-y-4 rounded-xl border border-brand-200 bg-brand-50/40 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <p className="text-sm font-semibold text-ink">
            Manual MAT Metadata — {title}
          </p>
          <p className="text-xs text-ink-muted">
            Supply missing metadata so the recording can pass 26-channel harmonization.
          </p>
        </div>
        <Badge tone={value.confirmed ? "success" : "warning"}>
          {value.confirmed ? "Confirmed" : "Confirmation required"}
        </Badge>
      </div>

      {inspected.missing.length > 0 ? (
        <Alert tone="info" title="Missing embedded metadata">
          Not found in file: {inspected.missing.join(", ")}. Confirm the fields below before analyzing.
        </Alert>
      ) : null}

      <div className="grid gap-3 sm:grid-cols-2">
        <div className="space-y-1">
          <Label htmlFor={`${title}-var`}>EEG data variable</Label>
          <select
            id={`${title}-var`}
            value={value.data_variable}
            onChange={(e) => onChange({ ...value, data_variable: e.target.value })}
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
          >
            {inspected.variables.map((v) => (
              <option key={v.name} value={v.name}>
                {v.name} ({v.shape[0]} × {v.shape[1]}, {v.dtype})
              </option>
            ))}
          </select>
        </div>

        <div className="space-y-1">
          <Label htmlFor={`${title}-orient`}>Channel orientation</Label>
          <select
            id={`${title}-orient`}
            value={value.orientation}
            onChange={(e) =>
              onChange({
                ...value,
                orientation: e.target.value as MatMetadataOverride["orientation"],
              })
            }
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
          >
            <option value="auto">Auto-detect from channel count</option>
            <option value="samples_by_channels">
              Samples × Channels{selectedVar ? ` (${selectedVar.shape[1]} ch)` : ""}
            </option>
            <option value="channels_by_samples">
              Channels × Samples{selectedVar ? ` (${selectedVar.shape[0]} ch)` : ""}
            </option>
          </select>
        </div>

        <div className="space-y-1">
          <Label htmlFor={`${title}-sfreq`}>Sampling frequency (Hz)</Label>
          <Input
            id={`${title}-sfreq`}
            type="number"
            min={1}
            max={100000}
            step="any"
            value={value.sfreq || ""}
            onChange={(e) =>
              onChange({ ...value, sfreq: Number(e.target.value) || 0 })
            }
          />
        </div>

        <div className="space-y-1">
          <Label htmlFor={`${title}-units`}>Voltage units</Label>
          <select
            id={`${title}-units`}
            value={value.units}
            onChange={(e) =>
              onChange({
                ...value,
                units: e.target.value as MatMetadataOverride["units"],
              })
            }
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
          >
            <option value="uV">Microvolts (uV)</option>
            <option value="mV">Millivolts (mV)</option>
            <option value="V">Volts (V)</option>
            <option value="nV">Nanovolts (nV)</option>
          </select>
        </div>

        <div className="space-y-1">
          <Label htmlFor={`${title}-cond`}>Recording condition</Label>
          <select
            id={`${title}-cond`}
            value={value.condition || defaultCondition}
            onChange={(e) =>
              onChange({
                ...value,
                condition: e.target.value as "Eyes Closed" | "Eyes Open",
              })
            }
            className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
          >
            <option value="Eyes Closed">Eyes Closed</option>
            <option value="Eyes Open">Eyes Open</option>
          </select>
        </div>

        <div className="space-y-1">
          <Label htmlFor={`${title}-ref`}>Reference scheme (optional)</Label>
          <Input
            id={`${title}-ref`}
            placeholder="e.g. Average, Cz, Linked ears"
            value={value.reference ?? ""}
            onChange={(e) => onChange({ ...value, reference: e.target.value })}
          />
        </div>
      </div>

      <div className="space-y-2">
        <Label htmlFor={`${title}-preset`}>Montage preset</Label>
        <select
          id={`${title}-preset`}
          value={presetKey}
          onChange={(e) => applyPreset(e.target.value)}
          className="w-full rounded-lg border border-line bg-surface px-3 py-2 text-sm text-ink"
        >
          <option value="custom">Custom channel order</option>
          {Object.entries(MONTAGE_PRESETS).map(([key, preset]) => (
            <option key={key} value={key}>
              {preset.label}
            </option>
          ))}
        </select>

        <Label htmlFor={`${title}-channels`}>
          Channel names in exact column/row order ({value.channels.length} specified)
        </Label>
        <textarea
          id={`${title}-channels`}
          rows={2}
          value={channelText}
          onChange={(e) => handleChannelInput(e.target.value)}
          placeholder="Fp1, Fp2, F7, F3, Fz, F4, F8, ..."
          className="w-full rounded-lg border border-line bg-surface px-3 py-2 font-mono text-xs text-ink"
        />
      </div>

      <label className="flex cursor-pointer items-start gap-2.5 text-xs leading-5 text-ink">
        <input
          type="checkbox"
          checked={value.confirmed}
          onChange={(e) => onChange({ ...value, confirmed: e.target.checked })}
          className="mt-0.5 size-4 accent-brand-600"
        />
        <span>
          I confirm that the selected electrode montage, channel order, sampling frequency, and
          voltage units match this recording.
        </span>
      </label>
    </div>
  );
}
