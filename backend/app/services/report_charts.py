"""Matplotlib chart generators for Attune EEG PDF reports (blue-and-white theme)."""

from __future__ import annotations

import base64
import io
from threading import Lock
from typing import Any

import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

_CHART_LOCK = Lock()

_BLUE = "#2563EB"
_NAVY = "#1E3A8A"
_SKY = "#60A5FA"
_SLATE = "#64748B"


def decode_topomap_images(visualizations: list[dict[str, Any]]) -> list[dict[str, Any]]:
    images: list[dict[str, Any]] = []
    for item in visualizations:
        b64 = item.get("topomap_png_base64")
        if not isinstance(b64, str) or not b64.strip():
            continue
        try:
            raw = base64.b64decode(b64)
        except Exception:
            continue
        cond = str(item.get("condition") or "Recording")
        images.append(
            {
                "bytes": raw,
                "caption": f"{cond}: scalp relative band-power topographic maps (white crosses = interpolated electrodes).",
                "max_height": 150.0,
            }
        )
    return images


def render_waveform_chart(visualizations: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in visualizations:
        preview = item.get("signal_preview")
        if not isinstance(preview, dict):
            continue
        channels = preview.get("channels")
        samples = preview.get("samples")
        sfreq = preview.get("sample_rate_hz")
        if (
            not isinstance(channels, list)
            or not isinstance(samples, list)
            or not isinstance(sfreq, int | float)
            or sfreq <= 0
            or not samples
        ):
            continue
        count = min(6, len(channels), len(samples))
        if count == 0:
            continue
        cond = str(item.get("condition") or "Recording")
        with _CHART_LOCK:
            fig = Figure(figsize=(7.2, 2.8), dpi=140, layout="constrained")
            FigureCanvasAgg(fig)
            ax = fig.subplots(1, 1)
            for idx in range(count):
                trace = np.asarray(samples[idx], dtype=float)
                if trace.size == 0:
                    continue
                t = np.arange(trace.size) / float(sfreq)
                scale = max(float(np.percentile(np.abs(trace), 95)), 10.0)
                offset = (count - 1 - idx) * 3.0
                ax.plot(t, trace / scale + offset, color=_BLUE if idx % 2 == 0 else _NAVY, linewidth=0.8)
            ax.set_yticks([(count - 1 - idx) * 3.0 for idx in range(count)])
            ax.set_yticklabels([str(channels[idx]) for idx in range(count)], fontsize=8)
            ax.set_xlabel("Time (seconds)", fontsize=8)
            ax.set_title(f"{cond}: Preprocessed EEG Waveform Preview (first {count} measured channels)", fontsize=9.5, color=_NAVY)
            ax.grid(axis="x", linestyle=":", alpha=0.4)
            buf = io.BytesIO()
            fig.savefig(buf, format="png")
            fig.clear()
        return {
            "bytes": buf.getvalue(),
            "caption": f"{cond}: selected accepted EEG window (normalized per channel for display).",
            "max_height": 175.0,
        }
    return None


def render_psd_chart(visualizations: list[dict[str, Any]]) -> dict[str, Any] | None:
    series: list[tuple[str, np.ndarray, np.ndarray]] = []
    for item in visualizations:
        hz = item.get("spectrum_hz")
        db = item.get("spectrum_db_uv2_hz")
        if isinstance(hz, list) and isinstance(db, list) and len(hz) == len(db) and len(hz) > 1:
            series.append((str(item.get("condition") or "Recording"), np.asarray(hz, dtype=float), np.asarray(db, dtype=float)))
    if not series:
        return None
    with _CHART_LOCK:
        fig = Figure(figsize=(7.2, 2.6), dpi=140, layout="constrained")
        FigureCanvasAgg(fig)
        ax = fig.subplots(1, 1)
        colors = [_BLUE, _NAVY, _SKY]
        for idx, (label, hz, db) in enumerate(series):
            ax.plot(hz, db, label=label, color=colors[idx % len(colors)], linewidth=1.6)
        ax.set_xlabel("Frequency (Hz)", fontsize=8.5)
        ax.set_ylabel("Power (dB uV^2/Hz)", fontsize=8.5)
        ax.set_title("Power Spectral Density (1-45 Hz)", fontsize=9.5, color=_NAVY)
        ax.grid(True, linestyle=":", alpha=0.45)
        ax.legend(fontsize=8, frameon=True)
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        fig.clear()
    return {
        "bytes": buf.getvalue(),
        "caption": "Welch power spectral density averaged across directly measured electrodes.",
        "max_height": 170.0,
    }


def render_ec_eo_comparison_chart(visualizations: list[dict[str, Any]]) -> dict[str, Any] | None:
    by_cond: dict[str, tuple[list[str], list[float]]] = {}
    for item in visualizations:
        bands = item.get("bands")
        powers = item.get("relative_band_power_percent")
        cond = str(item.get("condition") or "")
        if isinstance(bands, list) and isinstance(powers, list) and len(bands) == len(powers) and cond:
            by_cond[cond] = ([str(b).capitalize() for b in bands], [float(p) for p in powers])
    if "Eyes Closed" not in by_cond or "Eyes Open" not in by_cond:
        return None
    labels, ec_vals = by_cond["Eyes Closed"]
    _, eo_vals = by_cond["Eyes Open"]
    x = np.arange(len(labels))
    width = 0.36
    with _CHART_LOCK:
        fig = Figure(figsize=(7.2, 2.6), dpi=140, layout="constrained")
        FigureCanvasAgg(fig)
        ax = fig.subplots(1, 1)
        ax.bar(x - width / 2, ec_vals, width, label="Eyes Closed", color=_NAVY)
        ax.bar(x + width / 2, eo_vals, width, label="Eyes Open", color=_SKY)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8.5)
        ax.set_ylabel("Relative Power (%)", fontsize=8.5)
        ax.set_title("Eyes Closed vs Eyes Open Relative Band Power", fontsize=9.5, color=_NAVY)
        ax.grid(axis="y", linestyle=":", alpha=0.45)
        ax.legend(fontsize=8, frameon=True)
        buf = io.BytesIO()
        fig.savefig(buf, format="png")
        fig.clear()
    return {
        "bytes": buf.getvalue(),
        "caption": "Condition comparison across Delta, Theta, Alpha, Beta, and Gamma relative band power.",
        "max_height": 170.0,
    }


def render_plv_chart(recordings: list[dict[str, Any]]) -> dict[str, Any] | None:
    for item in recordings:
        plv = item.get("mean_plv_by_band")
        if not isinstance(plv, dict) or not plv:
            continue
        bands = list(plv.keys())
        measured_vals = [
            float(plv[b]["measured_pairs"]) if isinstance(plv[b], dict) and isinstance(plv[b].get("measured_pairs"), int | float) else 0.0
            for b in bands
        ]
        if not any(measured_vals):
            continue
        cond = str(item.get("condition") or "Recording")
        x = np.arange(len(bands))
        with _CHART_LOCK:
            fig = Figure(figsize=(7.2, 2.3), dpi=140, layout="constrained")
            FigureCanvasAgg(fig)
            ax = fig.subplots(1, 1)
            ax.bar(x, measured_vals, width=0.5, color=_BLUE)
            ax.set_xticks(x)
            ax.set_xticklabels([b.capitalize() for b in bands], fontsize=8.5)
            ax.set_ylim(0, min(1.0, max(measured_vals) * 1.25 + 0.05))
            ax.set_ylabel("Mean PLV", fontsize=8.5)
            ax.set_title(f"{cond}: Mean Phase Locking Value (Measured Electrode Pairs)", fontsize=9.5, color=_NAVY)
            ax.grid(axis="y", linestyle=":", alpha=0.45)
            buf = io.BytesIO()
            fig.savefig(buf, format="png")
            fig.clear()
        return {
            "bytes": buf.getvalue(),
            "caption": f"{cond}: mean inter-electrode PLV connectivity across measured electrode pairs.",
            "max_height": 155.0,
        }
    return None
