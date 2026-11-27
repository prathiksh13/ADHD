# EEG upload recovery — 2026-11-18

**Historical recovery record.** Current upload behavior, metadata requirements and classification safeguards are documented in [EEG montage harmonization](eeg-montage-harmonization.md).


The active upload route selected the older Firebase-upload-unavailable component,
although the newer EC/EO upload component and EEG processing modules were still
present. The checkout also contains OneDrive conflict copies and older active
backend configuration files. Recovery reconnects the existing implementation;
no raw recording or participant record was used for development.

## Restored flow

`/participant/upload` renders the real EC-required / EO-optional picker. It checks
`GET /health` before enabling analysis and sends multipart recordings to the
existing `/predict` API (or the existing owner/consent-scoped saved-summary API).
The classifier loads once at API startup. Each file is limited to 50 MiB; only
these multipart endpoints receive a larger total request-body limit.

Results show an unvalidated ADHD/Control research-model output, actual model
score/threshold, full biomarker breakdown and acquisition/quality limitations.
For EC and EO separately, accepted windows produce:

- Five MNE scalp relative-band-power maps on a shared 0–100% scale. Crosses mark
  interpolated electrodes; these are scalp electrical-power maps, not brain
  anatomy or diagnostic/localization images.
- Measured-channel mean Welch spectrum and relative-band-power graph.
- A selected measured waveform segment, with an option to view all measured
  channels and download waveform/scalp figures.

Results use a full-width responsive layout; wide scientific plots scroll inside
their containers. No invented traces or decorative heatmaps are substituted.

## Channel and metadata policy

The classifier has a fixed 26-electrode / 24-feature contract. Larger named
recordings are reduced to recognizable model electrodes and disclose excluded
channel counts. Standard 19-channel 10–20 coverage is the minimum accepted
measured montage; seven remaining target electrodes can be interpolated and are
explicitly identified. Legacy T3/T4/T5/T6 aliases map to T7/T8/P7/P8.

A recording with sparse/missing core coverage, duplicate electrode aliases,
unknown channel order or missing sampling-rate metadata returns Unscored with a
reason. Arbitrary channel counts do not guarantee model compatibility. MAT files
must include discoverable `labels`, `sfreq`/`srate` and `units` (V/mV/uV/nV); the
upload page no longer offers a manual metadata override. Declared voltage units
take precedence. Legacy numeric-range unit inference is disclosed; ambiguous ADC
counts are rejected rather than assigned an invented physical amplitude.

The supplied bundle lacks training scaler statistics and a validated threshold;
the separate graph encoder has no supplied model class and is not loaded. These
limitations remain visible. This restoration does not establish clinical
accuracy, validate 19-channel interpolation for diagnosis or certify regulatory
compliance. See the [NICE diagnostic assessment recommendations](https://www.nice.org.uk/guidance/ng87/chapter/Recommendations#diagnosis)
and [MNE interpolation documentation](https://mne.tools/stable/auto_examples/preprocessing/interpolate_to.html).

## Privacy and verification

Raw recordings, signal samples and plot PNGs are transient. Saved EEG summaries
require existing participant ownership and active research consent. Summaries
participate in the existing owner export/erasure flow; raw signals/plots are
excluded. There are no duplicate authoritative writes or Firebase rule/IAM changes.

The local verification service runs prediction-only with Firebase Admin project
access disabled. Account-summary saving still requires the existing approved
backend identity/persistence configuration; local prediction does not require
Firebase Admin credentials. No participant records or user EEG files were read. The EEG API URL no longer implicitly switches activity persistence to the Admin backend: existing direct Firestore activity saving remains the default unless `NEXT_PUBLIC_ACTIVITY_PERSISTENCE=backend` is explicitly selected. Current-visit EEG results are scoped to the signed-in UID and cleared on sign-out/user change.

Verification includes synthetic 19-channel EC / 64-channel EO browser uploads,
real local-classifier inference, PNG decoding, waveform/spectrum checks, mobile
layout, consent/ownership/export/erasure and request-size regression tests.
Whole-project TypeScript checking remains affected by pre-existing OneDrive
conflict copies and unrelated interface mismatches; targeted EEG diagnostics,
lint and runtime compilation are checked separately.
