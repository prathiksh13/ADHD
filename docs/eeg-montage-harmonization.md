# EEG montage harmonization

Attune analyzes resting EEG on the following 26-electrode grid, in checkpoint order.

```text
Fp1 Fp2 F7 F3 Fz F4 F8 FC3 FCz FC4 T7 C3 Cz C4 T8 CP3 CPz CP4 P7 P3 Pz P4 P8 O1 Oz O2
```

## Phase 1. Artifact audit

| Evidence | Verified finding |
| --- | --- |
| Graph checkpoint | `models/best_graph_encoder.pt` contains a `model_state`, channel list, epoch and validation fields. Tensor keys include `band_logits`, `w_corr`, `x_mean`, `x_std`, spatial and transition branches, task embeddings, fusion and window scoring. The checkpoint and bundle agree on the electrode order. |
| XGBoost | The saved learner declares 24 inputs and has no feature names. The serving manifest names 24 descriptive features, has a null classifier scaler and labels the 0.5 threshold as a default. Encoder normalization buffers alone cannot establish classifier input scaling. |
| Project paper and one-page summary | Experiment B describes both EC and EO, 250 Hz, 0.5–45 Hz, mains notch, 8 s windows, 4 s stride, up to 32 windows, 400 µV rejection and a 64-dimensional subject embedding. The paper asks for confirmation against the training code. |
| Existing serving code | Common average reference, 1–45 Hz band-pass, 50 Hz notch where supported, resample to 250 Hz, 4 s windows, 2 s stride, absolute peak below 350 µV. Its five PLV features, regional power, gradients, ratios and two EC–EO reactivity measurements are explicitly named in `backend/app/eeg/schema.py`. |
| Missing evidence | The original training notebook or executable forward pass, reference and coordinate convention, verified filters and window order, graph construction, gate and attention equations, fusion and biomarker definitions, feature order and classifier scaling. The proposed 16 biomarkers and 32-input vector conflict with the shipped classifier width. |

SHA-256 for the audited graph checkpoint is `6d10f382cc8046e6dfd35214d218ce162dbf70e4c124bbd981f17d74d5dbdb8c`. The classifier hash is `eaebfc386dddb1194480f16cb1744292c3839ded6c442b28e10a453f0f62676f`. The archive contains the same three artifact filenames and no training code. The paper reports 0 of 6 ADHD participants detected in its 14-person held-out Experiment B test. Those participants were not reanalyzed here.

Current requests return signal analysis and an explicit classification abstention. Switching on the trained graph, computing clinical performance or setting a decision threshold requires a matched encoder implementation, feature manifest, training-only normalization, and reference inputs and expected outputs for parity testing.

## Phase 2. Uploads

Use the EC and EO fields to declare conditions from the same individual and session. Explicit conflicting condition tags or a second copy of the same harmonized signal prevent paired analysis. EC alone can produce plots. Comparison features require a distinct EO recording.

| Input | Required metadata or packaging |
| --- | --- |
| EDF/EDF+, BDF, GDF, single FIF | Continuous calibrated recording readable by the installed MNE reader. EDF/BDF channel-type prefixes are read. |
| EEGLAB | Continuous classic MAT-format SET with embedded data, or ZIP with the SET and its named FDT. |
| BrainVision | ZIP containing one VHDR, one EEG and one VMRK from the same recording. |
| MAT v5–v7.3 | Continuous 2D real voltage data, explicit electrode labels, sample rate and uniform calibrated units. A unique labelled axis is required. |
| CSV / NumPy | ZIP containing the recording and a same-stem JSON sidecar. CSV has a channel header and one sample per row. NPY has shape channels × samples, numeric dtype and no pickle. |
| EEG-BIDS | One recording per ZIP. Include its recording-specific EEG JSON, matching channels/events TSVs and one matching electrodes/coordsystem pair when available. Resolve dataset inheritance before packaging. CapTrak head coordinates support m, cm and mm. Multiple sessions, full dataset traversal and arbitrary MRI coordinate transformations are outside this importer. |

For example, package `rest.npy` with `rest.json`. Supply every actual channel in order.

```json
{"channels":["Fp1","Fp2","Fz"],"sfreq":250,"units":"uV","reference":"Cz","condition":"EC"}
```

This three-label example illustrates the metadata format. Spatial coverage is checked separately. Optional `types` identifies non-EEG channels. Limits include 50 MiB per upload, 50 MiB expanded per ZIP and 24 archive members. Package one primary recording and only its sidecars. BIDS head-coordinate conventions are defined in the [BIDS coordinate-system specification](https://bids-specification.readthedocs.io/en/stable/appendices/coordinate-systems.html).

## Phase 3. Mapping and signal quality

1. Normalize case, surrounding whitespace, EEG prefixes and common reference suffixes. Map T3/T4/T5/T6 to T7/T8/P7/P8. Exclude non-EEG channels, reference electrodes and auxiliary labels. Reject duplicate mappings, incompatible bipolar or mixed references, and unsupported spatial derivations. An unspecified acquisition reference remains visible as unverified.
2. Select the 26 target electrodes directly when present. Preserve their samples up to the later referencing and filtering step. Mark header-bad, non-finite or flat electrodes as unusable. Extra identifiable scalp electrodes may supply interpolation donors.
3. Prefer complete head-frame positions in metres. When recordings lack digitization, recognized electrode names can use MNE's standard 10–20 head template. For recorded donor positions, align missing template targets using a proper similarity transform fitted to at least four noncoplanar shared anchors. Reject degenerate, implausibly scaled, partial or poorly aligned geometry. Numbered hardware electrodes require coordinates and shared anatomical anchors.
4. Fit a sphere to donor positions and compute MNE regularized spherical-spline weights at missing targets. The output at each time point is the weighted sum of measured donor potentials. Direct targets bypass this operator. Check for coincident donors, scalp coverage and excessive extrapolation. Each target must be within 1.5 times its nearest donor's local spacing. Verify finite weights, constant-field reproduction and row norm at most 3. These are numerical and geometric safeguards for descriptive use. They have no established ADHD prediction operating characteristics. See [MNE montage interpolation](https://mne.tools/stable/auto_examples/preprocessing/interpolate_to.html).
5. Apply the existing serving filter order reported above. Reject input rates at or below 90 Hz and report original and final sample rates. Windows crossing BAD annotations, non-finite or flat channels, or the configured peak limit are excluded. Low-amplitude fallback is disabled for uploads. If no windows survive, the report gives the reason.
6. Calculate periodograms with Welch's method. Descriptive bands span 1–4, 4–8, 8–13, 13–30 and 30–45 Hz. Scalp plots mark estimated targets. Waveforms, mean spectrum and power bars use directly measured targets after preprocessing. Referencing to the entire harmonized grid can also affect traces from measured electrodes.
7. Compute five complete 26 × 26 PLV matrices directly from each harmonized window. For each band and channel pair, PLV is the magnitude of the mean unit phasor of their Hilbert phase difference. Report amplitude-weighted mean PLV separately for measured pairs and pairs containing an estimate. Reconstructed electrodes can share source signal, increasing apparent synchrony. The descriptive amplitude weights belong to the serving feature extractor. The learned RG-AGTL reliability gate requires its original forward pass.

## Phase 4. Validation

From `backend/`, run `python -m scripts.evaluate_montages --synthetic` to reproduce this engineering comparison. Each of four synthetic participants has distinct EC and EO signals containing smooth spatial components plus independent noise. Two participants form the development group and two form the held-out group. Directly measured signals in the full recording supply ground truth.

| Held-out synthetic montage | RMSE (µV) | Normalized RMSE | Pearson r | PSD mean absolute difference (dB) | Theta PLV edge MAE |
| --- | ---: | ---: | ---: | ---: | ---: |
| Native 26 | 0 | 0 | 1.000 | 0 | 0 |
| Standard 19 → 26 | 2.619 | 0.267 | 0.964 | 2.198 | 0.0100 |
| Standard 21 → 26 | 2.627 | 0.275 | 0.962 | 2.174 | 0.0082 |
| Dense 32 → direct 26 | 0 | 0 | 1.000 | 0 | 0 |

Waveform error and correlation are measured at withheld electrodes before re-referencing. Normalized RMSE divides each electrode's RMSE by its measured standard deviation. Spectral comparisons use common accepted windows after full preprocessing. The evaluator also reports each band's power difference and full off-diagonal PLV difference, changes in descriptive weighting and each available serving biomarker. It averages by condition and then by participant to avoid weighting participants by window count.

For an approved external dataset, run `python -m scripts.evaluate_montages --manifest path/to/study.json`. Each participant must have complete measured ground truth for EC and EO. The manifest supplies `participants` with unique `id`, preassigned `split` (`development` or `test`), and relative `EC` and `EO` file paths. Its `montages` object maps a layout name to an ordered list of original sensor labels or null for the full recording. The optional `development_nrmse_quantile` selects a preliminary development-only error bound (default 0.95). Test results report the fraction within the frozen development bound. Duplicate recordings or participant reuse stop evaluation.

Human montage acceptance thresholds remain unset. Embedding similarity, classification agreement, accuracy, sensitivity, specificity, F1 and ROC-AUC remain unavailable for harmonized recordings. They require the verified predictor, labeled independent participants and paired predictions. The synthetic results measure implementation behavior only.

## Storage

The transient API returns plots and waveform samples in the response. An explicitly saved summary uses the existing owner- and research-consent-checked Firestore transaction, including a consent recheck at write time. The saved document contains the compatibility decision, method version, per-condition mapping, quality and derived values. Raw recordings, thumbnails, full PLV matrices and waveforms stay out of Firestore. Existing participant export and erasure cover these summaries.
