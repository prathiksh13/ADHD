"""Plain-language and technical EEG explanations with an optional Llama provider.

Design rules:

* Only server-derived, aggregated signal features are sent to an external model.
  Raw EEG samples, uploaded files, names, emails, subject IDs and free text are
  never included in the prompt.
* An external model is used only when the caller has confirmed an active
  ``ai_explanation`` consent. Otherwise the deterministic explanation is used.
* The deterministic explanation is the reliability floor: it is always
  available and is also returned whenever the endpoint is unset, times out,
  returns invalid JSON or fails validation. No outcome is fabricated.
"""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from typing import Any
from urllib import error, request

from app.core.config import Settings
from app.eeg.inference import MODEL_LIMITATION

logger = logging.getLogger(__name__)

DETERMINISTIC_MODEL = "attune-deterministic-v1"
DISCLAIMER = (
    "This is a research description of recorded brain-signal features and model output. "
    "It is not a medical diagnosis, a clinical risk score, or treatment advice."
)
SYSTEM_PROMPT = (
    "You explain EEG signal analysis and research classifier output to a participant or parent. "
    "Use ONLY the numbers and facts supplied in the JSON summary. "
    "You must explain the existing classifier output; NEVER independently predict ADHD, "
    "change the supplied prediction or probability, invent measurements, or recommend treatment or medication. "
    "If classification_available is false, state clearly that no ADHD classification was produced. "
    "Reply with a single JSON object using exactly these keys: "
    '"simple" (2-4 everyday sentences for a parent or non-technical user avoiding unnecessary jargon), '
    '"what_eeg_showed" (2-4 sentences explaining the measured frequency bands, biomarkers, and connectivity patterns), '
    '"understanding_prediction" (2-4 sentences explaining the model score, threshold, uncertainty, and whether the inference mode is validated or unvalidated), '
    '"technical" (3-5 scientific sentences for researchers covering spectral power, PLV, RG-AGTL/XGBoost, and recording conditions), '
    '"key_findings" (array of 3-6 concise strings summarizing measured EEG characteristics and model findings), '
    '"limitations" (array of 3-6 concise strings explaining signal quality, model limitations, and why this cannot establish an ADHD diagnosis). '
    "Do not add other keys."
)


def _visualizations(result: dict[str, Any]) -> list[dict[str, Any]]:
    items = result.get("visualizations")
    return [item for item in items if isinstance(item, dict)] if isinstance(items, list) else []


def _recordings(result: dict[str, Any]) -> list[dict[str, Any]]:
    analysis = result.get("analysis")
    recordings = analysis.get("recordings") if isinstance(analysis, dict) else None
    return [item for item in recordings if isinstance(item, dict)] if isinstance(recordings, list) else []


def _mapping(item: dict[str, Any]) -> dict[str, Any]:
    mapping = item.get("mapping")
    return mapping if isinstance(mapping, dict) else {}


def _band_map(item: dict[str, Any]) -> dict[str, float]:
    bands, powers = item.get("bands"), item.get("relative_band_power_percent")
    if not isinstance(bands, list) or not isinstance(powers, list) or len(bands) != len(powers):
        return {}
    out: dict[str, float] = {}
    for band, value in zip(bands, powers, strict=False):
        if isinstance(value, int | float):
            out[str(band).strip().capitalize()] = round(float(value), 2)
    return out


def _dominant_band(item: dict[str, Any]) -> tuple[str | None, float | None]:
    bmap = _band_map(item)
    if not bmap:
        return None, None
    name, val = max(bmap.items(), key=lambda pair: pair[1])
    return name, val


def _band_power(item: dict[str, Any], name: str) -> float | None:
    target = name.strip().casefold()
    bands, powers = item.get("bands"), item.get("relative_band_power_percent")
    if not isinstance(bands, list) or not isinstance(powers, list):
        return None
    for index, band in enumerate(bands):
        if str(band).strip().casefold() == target and index < len(powers) and isinstance(powers[index], int | float):
            return round(float(powers[index]), 2)
    return None


def _facts(result: dict[str, Any]) -> dict[str, Any]:
    """The complete, sanitised fact set used by both explanation paths (no raw EEG or PII)."""
    recordings = _recordings(result)
    visualizations = _visualizations(result)
    rec_by_cond = {str(r.get("condition", "")): r for r in recordings}
    vis_by_cond = {str(v.get("condition", "")): v for v in visualizations}
    cond_names = list(dict.fromkeys([*vis_by_cond.keys(), *rec_by_cond.keys()]))

    conditions: list[dict[str, Any]] = []
    for cond_name in cond_names:
        vis = vis_by_cond.get(cond_name, {})
        rec = rec_by_cond.get(cond_name, {})
        mapping = _mapping(vis) or rec
        dominant, dominant_power = _dominant_band(vis) if vis else (None, None)
        bmap = _band_map(vis) if vis else {}
        interpolated_list = mapping.get("interpolated_channels") or rec.get("interpolated_channels") or []
        measured_list = mapping.get("measured_channels") or rec.get("measured_channels") or []
        conditions.append(
            {
                "condition": cond_name or "Recording",
                "input_channels": mapping.get("input_channel_count", rec.get("input_channel_count")),
                "processed_channels": 26,
                "measured_channels": len(measured_list),
                "interpolated_channels": len(interpolated_list),
                "interpolated_channel_names": list(interpolated_list)[:10],
                "excluded_channels": mapping.get("excluded_channel_count", rec.get("excluded_channel_count")),
                "windows_accepted": rec.get("windows_accepted"),
                "windows_rejected": rec.get("windows_rejected"),
                "sampling_frequency_hz": rec.get("final_sfreq_hz") or rec.get("input_sfreq_hz"),
                "signal_quality": rec.get("signal_quality"),
                "model_compatibility": rec.get("model_compatibility"),
                "dominant_band": dominant,
                "dominant_band_percent": dominant_power,
                "band_power_percent": bmap,
                "delta_percent": _band_power(vis, "delta") if vis else None,
                "theta_percent": _band_power(vis, "theta") if vis else None,
                "alpha_percent": _band_power(vis, "alpha") if vis else None,
                "beta_percent": _band_power(vis, "beta") if vis else None,
                "gamma_percent": _band_power(vis, "gamma") if vis else None,
                "mean_plv_by_band": rec.get("mean_plv_by_band"),
                "unit_source": mapping.get("voltage_unit_source"),
            }
        )

    alpha = {item["condition"]: item.get("alpha_percent") for item in conditions}
    theta = {item["condition"]: item.get("theta_percent") for item in conditions}
    beta = {item["condition"]: item.get("beta_percent") for item in conditions}
    ec_eo_differences: dict[str, float] = {}
    if isinstance(alpha.get("Eyes Closed"), int | float) and isinstance(alpha.get("Eyes Open"), int | float):
        ec_eo_differences["alpha_ec_minus_eo_percent"] = round(
            float(alpha["Eyes Closed"]) - float(alpha["Eyes Open"]), 2
        )
    if isinstance(theta.get("Eyes Closed"), int | float) and isinstance(theta.get("Eyes Open"), int | float):
        ec_eo_differences["theta_ec_minus_eo_percent"] = round(
            float(theta["Eyes Closed"]) - float(theta["Eyes Open"]), 2
        )
    if isinstance(beta.get("Eyes Closed"), int | float) and isinstance(beta.get("Eyes Open"), int | float):
        ec_eo_differences["beta_ec_minus_eo_percent"] = round(
            float(beta["Eyes Closed"]) - float(beta["Eyes Open"]), 2
        )

    is_scored = (
        result.get("status") != "Unscored"
        and result.get("prediction") in {"ADHD", "Control"}
        and isinstance(result.get("probability"), int | float)
    )
    analysis = result.get("analysis") if isinstance(result.get("analysis"), dict) else {}
    return {
        "status": result.get("status") or "Unscored",
        "classification_available": is_scored,
        "prediction": result.get("prediction") or "Unscored",
        "probability": round(float(result["probability"]), 4) if is_scored else None,
        "control_probability": (
            round(1.0 - float(result["probability"]), 4) if is_scored else None
        ),
        "threshold": result.get("threshold") if is_scored else None,
        "confidence_level": result.get("confidence_level") if is_scored else None,
        "inference_mode": result.get("inference_mode")
        or ("Combined EC/EO" if result.get("ec_eo_recording_used") else "Single condition"),
        "validation_status": result.get("validation_status") or analysis.get("validation_status"),
        "model_version": analysis.get("artifact_version"),
        "graph_encoder_used": analysis.get("graph_encoder_used"),
        "encoder_name": analysis.get("encoder_name"),
        "classifier_name": analysis.get("classifier_name"),
        "encoder_embedding_dim": analysis.get("encoder_embedding_dim"),
        "windows_analyzed": result.get("windows_analyzed"),
        "paired_ec_eo": bool(result.get("ec_eo_recording_used")),
        "conditions": conditions,
        "biomarker_highlights": result.get("biomarker_highlights") or {},
        "neurophysiological_biomarkers": result.get("biomarker_breakdown") or {},
        "ec_eo_differences": ec_eo_differences,
        "alpha_difference_ec_minus_eo_percent": ec_eo_differences.get("alpha_ec_minus_eo_percent"),
        "shap_contributions": analysis.get("shap_contributions"),
        "harmonization_version": analysis.get("harmonization_version"),
        "verified_limitations": analysis.get("limitations") or ([MODEL_LIMITATION] if not is_scored else []),
    }


def _fmt(value: Any, digits: int = 1) -> str:
    return "not available" if value is None else f"{float(value):.{digits}f}"


def _deterministic(facts: dict[str, Any]) -> dict[str, Any]:
    conditions = facts["conditions"]
    is_scored = bool(facts.get("classification_available"))
    prediction = facts.get("prediction")
    prob = facts.get("probability")
    threshold = facts.get("threshold")
    inference_mode = facts.get("inference_mode") or "EEG analysis"
    windows = facts.get("windows_analyzed")

    simple_parts: list[str] = []
    technical_parts: list[str] = []
    findings: list[str] = []
    limitations: list[str] = [
        "This research estimate cannot establish a medical diagnosis of ADHD or replace a clinical evaluation.",
        "Interpolated electrodes are mathematically reconstructed from neighboring sensors and are not direct measurements.",
        "A brief resting-state EEG recording does not capture day-to-day cognitive or physiological variability.",
    ]

    if is_scored and prob is not None:
        thresh_pct = float(threshold) * 100.0 if isinstance(threshold, int | float) else 50.0
        prob_pct = float(prob) * 100.0
        margin = str(facts.get("confidence_level") or "Moderate").lower()
        simple_parts.append(
            f"Using the {inference_mode} model across {windows or 0} quality-checked EEG windows, "
            f"the research classifier estimated a {prediction} pattern with an ADHD-class score of "
            f"{prob_pct:.1f}% (decision threshold {thresh_pct:.0f}%, {margin} margin). "
            "This is a statistical research pattern, not a medical diagnosis."
        )
        technical_parts.append(
            f"RG-AGTL graph encoding and XGBoost classification ({facts.get('model_version') or 'local bundle'}) "
            f"ran in '{inference_mode}' mode across {windows or 0} accepted 4-second windows "
            f"(p(ADHD)={prob:.4f}, threshold={threshold if threshold is not None else 0.5:.2f}, margin={margin})."
        )
        findings.append(
            f"Classifier estimate: {prediction} ({prob_pct:.1f}% score vs {thresh_pct:.0f}% threshold; {inference_mode})."
        )
        if facts.get("confidence_level") == "Borderline":
            limitations.insert(
                0,
                f"The model score ({prob_pct:.1f}%) is close to the {thresh_pct:.0f}% decision threshold (borderline margin).",
            )
    else:
        simple_parts.append(
            "Your recording was analysed as brain-signal data only. "
            f"{MODEL_LIMITATION} No ADHD prediction, probability or severity was produced."
        )
        technical_parts.append(
            "Recordings were harmonised to the 26-electrode target, filtered, resampled and split into "
            "quality-checked windows before spectral and connectivity feature extraction."
        )
        limitations.insert(0, MODEL_LIMITATION)

    for item in conditions:
        condition = item["condition"]
        measured = item.get("measured_channels")
        interpolated = item.get("interpolated_channels")
        dominant = item.get("dominant_band")
        dominant_power = item.get("dominant_band_percent")
        if dominant and dominant_power is not None:
            simple_parts.append(
                f"In the {condition.lower()} recording, {dominant} activity was the largest relative "
                f"frequency band at about {dominant_power:.1f}% of measured power."
            )
            findings.append(f"{condition}: dominant relative band is {dominant} ({dominant_power:.1f}%).")
        technical_parts.append(
            f"{condition}: {measured if measured is not None else 'unknown'} measured and "
            f"{interpolated if interpolated is not None else 'unknown'} interpolated electrodes; "
            f"delta {_fmt(item.get('delta_percent'))}%, theta {_fmt(item.get('theta_percent'))}%, "
            f"alpha {_fmt(item.get('alpha_percent'))}%, beta {_fmt(item.get('beta_percent'))}%, "
            f"gamma {_fmt(item.get('gamma_percent'))}%."
        )
        if interpolated:
            findings.append(f"{condition}: {interpolated} electrode(s) were reconstructed by interpolation.")
        if item.get("windows_rejected"):
            limitations.append(
                f"{condition}: {item['windows_rejected']} window(s) were rejected during artifact screening."
            )

    biomarkers = facts.get("neurophysiological_biomarkers") or {}
    tbr = biomarkers.get("theta_beta_ratio")
    fpg = biomarkers.get("frontal_posterior_theta_gradient")
    if isinstance(tbr, int | float):
        findings.append(f"Frontal theta/beta power ratio: {float(tbr):.2f}.")
    if isinstance(fpg, int | float):
        technical_parts.append(f"Frontal-posterior theta gradient was {float(fpg):+.3f}.")

    if windows is not None:
        findings.append(f"{windows} four-second windows passed quality checks.")

    difference = facts.get("alpha_difference_ec_minus_eo_percent")
    if difference is not None:
        direction = "higher" if difference >= 0 else "lower"
        simple_parts.append(
            f"Alpha relative power was {abs(difference):.1f} percentage points {direction} with eyes "
            "closed than with eyes open."
        )
        findings.append(f"Eyes-closed alpha was {abs(difference):.1f} points {direction} than eyes-open alpha.")
        technical_parts.append(
            f"Alpha reactivity (eyes closed minus eyes open) was {difference:+.2f} relative-power points."
        )

    if not conditions:
        simple_parts.append("No analysable recording was available, so no signal features are reported.")
        technical_parts.append("No condition produced an analysable feature set.")
        findings.append("No analysable windows were available.")

    what_eeg_showed = (
        " ".join(
            f"{item['condition']}: dominant {item['dominant_band']} ({item['dominant_band_percent']:.1f}%), "
            f"alpha {_fmt(item.get('alpha_percent'))}%, theta {_fmt(item.get('theta_percent'))}%, beta {_fmt(item.get('beta_percent'))}%."
            for item in conditions
            if item.get("dominant_band") and item.get("dominant_band_percent") is not None
        )
        or "No analysable EEG frequency bands were available."
    )
    if is_scored and prob is not None:
        thresh_pct = float(threshold) * 100.0 if isinstance(threshold, int | float) else 50.0
        prob_pct = float(prob) * 100.0
        margin = str(facts.get("confidence_level") or "Moderate").lower()
        val_note = (
            "Paired Eyes Closed + Eyes Open mode follows the TDBRAIN-aligned protocol."
            if facts.get("paired_ec_eo")
            else "Single-condition inference omits EC/EO reactivity and has not been separately validated."
        )
        understanding_prediction = (
            f"The model returned a {prob_pct:.1f}% ADHD-class score against a {thresh_pct:.0f}% decision threshold "
            f"({margin} margin). {val_note}"
        )
    else:
        understanding_prediction = "No ADHD classification score was produced because classification was withheld."

    return {
        "simple": " ".join(simple_parts),
        "what_eeg_showed": what_eeg_showed,
        "understanding_prediction": understanding_prediction,
        "technical": " ".join(technical_parts),
        "key_findings": findings[:6],
        "limitations": limitations[:6],
        "provider": "deterministic",
        "model": DETERMINISTIC_MODEL,
        "generated_at": datetime.now(UTC).isoformat(),
        "disclaimer": DISCLAIMER,
    }


def _endpoint(settings: Settings) -> str | None:
    url = (settings.llama_api_url or "").strip()
    if not url:
        return None
    if url.rstrip("/").endswith("/chat/completions"):
        return url
    return f"{url.rstrip('/')}/chat/completions"


def _parse_json(text: str) -> dict[str, Any] | None:
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```[a-zA-Z]*\s*|\s*```$", "", cleaned)
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end <= start:
        return None
    try:
        parsed = json.loads(cleaned[start : end + 1])
    except (ValueError, TypeError):
        return None
    return parsed if isinstance(parsed, dict) else None


def _clean_list(value: Any, limit: int = 6) -> list[str] | None:
    if not isinstance(value, list):
        return None
    items = [str(item).strip() for item in value if isinstance(item, str) and item.strip()]
    if not items or len(items) > limit or any(len(item) > 500 for item in items):
        return None
    return items


def _validated(payload: dict[str, Any], fallback: dict[str, Any], settings: Settings) -> dict[str, Any]:
    simple, technical = payload.get("simple"), payload.get("technical")
    findings = _clean_list(payload.get("key_findings"))
    limitations = _clean_list(payload.get("limitations"))
    if not isinstance(simple, str) or not isinstance(technical, str):
        return fallback
    if not (20 <= len(simple) <= 4000 and 20 <= len(technical) <= 4000):
        return fallback
    if findings is None or limitations is None:
        return fallback
    what_eeg_showed = payload.get("what_eeg_showed")
    understanding_prediction = payload.get("understanding_prediction")
    return {
        "simple": simple.strip(),
        "what_eeg_showed": (
            what_eeg_showed.strip()
            if isinstance(what_eeg_showed, str) and what_eeg_showed.strip()
            else fallback.get("what_eeg_showed", "")
        ),
        "understanding_prediction": (
            understanding_prediction.strip()
            if isinstance(understanding_prediction, str) and understanding_prediction.strip()
            else fallback.get("understanding_prediction", "")
        ),
        "technical": technical.strip(),
        "key_findings": findings,
        "limitations": limitations,
        "provider": "llama",
        "model": settings.llama_model,
        "generated_at": datetime.now(UTC).isoformat(),
        "disclaimer": DISCLAIMER,
    }


def _chat_completion_with_reason(
    settings: Settings, messages: list[dict[str, str]], *, max_tokens: int = 900
) -> tuple[str | None, str]:
    """Send an OpenAI-compatible chat request; return (text, status_reason)."""
    endpoint = _endpoint(settings)
    if not settings.llama_enabled or endpoint is None:
        return None, "not_configured"
    body = {
        "model": settings.llama_model,
        "temperature": 0.2,
        "max_tokens": max_tokens,
        "messages": messages,
    }
    headers = {
        "Content-Type": "application/json",
        "Accept": "application/json",
        "User-Agent": "Attune-Backend/0.1",
    }
    if settings.llama_api_key:
        headers["Authorization"] = f"Bearer {settings.llama_api_key}"
    req = request.Request(
        endpoint,
        data=json.dumps(body).encode("utf-8"),
        headers=headers,
        method="POST",
    )
    try:
        with request.urlopen(req, timeout=settings.llama_timeout_seconds) as response:
            status_code = getattr(response, "status", 200)
            raw = response.read(1_000_000).decode("utf-8", "replace")
            logger.info("llama_response status=%s model=%s", status_code, settings.llama_model)
    except error.HTTPError as exc:
        code = exc.code
        if code in (401, 403):
            reason = f"auth_failed_{code}"
        elif code in (400, 404):
            reason = f"model_or_request_error_{code}"
        elif code == 429:
            reason = "rate_limited_429"
        else:
            reason = f"http_error_{code}"
        logger.warning("llama_http_error status=%s reason=%s model=%s", code, reason, settings.llama_model)
        return None, reason
    except TimeoutError:
        logger.warning("llama_timeout timeout_s=%s model=%s", settings.llama_timeout_seconds, settings.llama_model)
        return None, "timeout"
    except (error.URLError, ValueError, OSError) as exc:
        logger.warning("llama_unavailable error_type=%s", type(exc).__name__)
        return None, f"network_error_{type(exc).__name__}"
    try:
        payload = json.loads(raw)
        content = payload["choices"][0]["message"]["content"]
    except (ValueError, KeyError, IndexError, TypeError):
        logger.warning("llama_invalid_response model=%s", settings.llama_model)
        return None, "invalid_response"
    if not isinstance(content, str) or not content.strip():
        logger.warning("llama_empty_content model=%s", settings.llama_model)
        return None, "empty_response"
    return content, "ok"


def chat_completion(
    settings: Settings, messages: list[dict[str, str]], *, max_tokens: int = 900
) -> str | None:
    """Send an OpenAI-compatible chat request; return text or None on any failure."""
    content, _ = _chat_completion_with_reason(settings, messages, max_tokens=max_tokens)
    return content


def _call_llama(settings: Settings, facts: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    content, reason = _chat_completion_with_reason(
        settings,
        [
            {"role": "system", "content": SYSTEM_PROMPT},
            {
                "role": "user",
                "content": "Sanitized EEG analysis summary (no raw EEG or personal data):\n"
                + json.dumps(facts, ensure_ascii=False),
            },
        ],
        max_tokens=1200,
    )
    if not content:
        return None, reason
    parsed = _parse_json(content)
    if parsed is None:
        logger.warning("llama_json_parse_failed model=%s", settings.llama_model)
        return None, "json_parse_failed"
    return parsed, "ok"


def generate_explanation(
    result: dict[str, Any], settings: Settings, *, allow_external: bool
) -> dict[str, Any]:
    """Return a validated explanation; never raises for provider failures."""
    facts = _facts(result)
    fallback = _deterministic(facts)
    if not allow_external:
        fallback["provider_detail"] = "consent_not_granted"
        return fallback
    endpoint = _endpoint(settings)
    if not settings.llama_enabled or endpoint is None:
        fallback["provider_detail"] = "not_configured"
        return fallback
    if "groq.com" in endpoint and not (settings.llama_api_key or "").strip():
        logger.warning("llama_missing_api_key endpoint=%s", endpoint)
        fallback["provider_detail"] = "missing_api_key"
        return fallback
    payload, reason = _call_llama(settings, facts)
    if payload is None:
        fallback["provider_detail"] = reason
        return fallback
    explanation = _validated(payload, fallback, settings)
    if explanation is fallback:
        fallback["provider_detail"] = "validation_failed"
    else:
        explanation["provider_detail"] = "llama_api"
    return explanation
