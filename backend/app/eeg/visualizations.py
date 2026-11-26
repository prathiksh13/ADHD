"""Transient plots derived from accepted EEG windows; no image/file persistence."""
from __future__ import annotations

import base64
import io
from threading import Lock

import mne
import numpy as np
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure
from scipy.signal import welch

from app.eeg.schema import BANDS, EXPECTED_CHANNELS

_PLOT_LOCK = Lock()


def recording_visualizations(recording, mapping: dict, condition: str) -> dict:
    windows = np.asarray(recording.windows, dtype=float)
    frequencies, power = welch(windows, fs=recording.sfreq, nperseg=min(512, windows.shape[-1]), axis=-1)
    power = power.mean(axis=0)
    bands = list(BANDS)
    absolute = np.stack([power[:, (frequencies >= lo) & (frequencies < hi)].sum(axis=-1) for lo, hi in BANDS.values()], axis=1)
    relative = absolute / np.maximum(absolute.sum(axis=1, keepdims=True), np.finfo(float).tiny) * 100
    measured = [EXPECTED_CHANNELS.index(name) for name in mapping["measured_channels"]]
    selected = (frequencies >= 1) & (frequencies <= 45)
    spectrum = np.maximum(power[measured].mean(axis=0)[selected] * 1e12, np.finfo(float).tiny)
    # Use the fixed montage for display, explicitly marking interpolated electrodes.
    info = mne.create_info(list(EXPECTED_CHANNELS), recording.sfreq, ch_types="eeg")
    info.set_montage(mne.channels.make_standard_montage("standard_1020"))
    with _PLOT_LOCK:
        figure = Figure(figsize=(14, 3.8), dpi=100, layout="constrained")
        FigureCanvasAgg(figure)
        axes = figure.subplots(1, len(bands))
        mask = np.asarray([name in mapping["interpolated_channels"] for name in EXPECTED_CHANNELS])
        for index, (name, axis) in enumerate(zip(bands, axes, strict=True)):
            image, _ = mne.viz.plot_topomap(relative[:, index], info, axes=axis, show=False,
                vlim=(0, 100), cmap="viridis", sensors=True, mask=mask,
                mask_params={"marker": "x", "markerfacecolor": "none", "markeredgecolor": "white", "markersize": 4})
            axis.set_title(name.capitalize())
        figure.colorbar(image, ax=list(axes), shrink=.65, label="Relative power (%)")
        figure.suptitle(f"{condition}: scalp band-power maps (white crosses = interpolated sensors)")
        output = io.BytesIO()
        figure.savefig(output, format="png", metadata={"Software": "Attune / MNE / Matplotlib"})
        encoded = base64.b64encode(output.getvalue()).decode("ascii")
        figure.clear()
    segment = windows[0, measured]
    # At most 1,000 points/channel in transient display data.
    step = max(1, int(np.ceil(segment.shape[-1] / 1000)))
    return {
        "condition": condition,
        "mapping": mapping,
        "topomap_png_base64": encoded,
        "bands": bands,
        "relative_band_power_percent": np.round(relative[measured].mean(axis=0), 4).tolist(),
        "spectrum_hz": np.round(frequencies[selected], 4).tolist(),
        "spectrum_db_uv2_hz": np.round(10 * np.log10(spectrum), 4).tolist(),
        "signal_preview": {
            "channels": mapping["measured_channels"], "samples": np.round(segment[:, ::step] * 1e6, 3).tolist(),
            "sample_rate_hz": recording.sfreq / step, "duration_seconds": segment.shape[-1] / recording.sfreq,
            "units": "microvolts", "description": f"Selected accepted {condition} window after preprocessing; measured channels only.",
        },
        "description": "Scalp electrical-power distribution averaged over accepted windows. Interpolation estimates missing sensors; this is not brain imaging or a diagnostic map.",
    }
