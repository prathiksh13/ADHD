"""Evaluate TDBRAIN through Attune's authenticated, stateless website pipeline.

Run with the existing backend virtualenv. Start with --limit-subjects 3.
Credentials and tokens stay in memory. Originals are read only.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from contextlib import contextmanager, ExitStack
import csv
from datetime import datetime, timezone
import hashlib
import math
import os
from pathlib import Path
import re
import shutil
import sys
import time
from uuid import uuid4

import httpx

PROJECT = Path(__file__).resolve().parent
DATASET = Path(r"C:\Users\Samsung\Downloads\TDBRAIN_Dataset_V3_1-20261127T150622Z-1-001")
OUTPUT = Path(r"C:\Users\Samsung\Downloads\tdbrain")
FIELDS = [
    "subject_id", "session_id", "run_id", "actual_label", "predicted_label",
    "model_score", "correctness", "status", "error", "split", "split_provenance",
    "metadata_label", "label_source", "label_sha256", "split_sha256",
    "ec_file", "eo_file", "ec_sha256", "eo_sha256", "threshold",
    "artifact_version", "pipeline_signature", "updated_at",
]
RECORDINGS = {".bdf", ".edf", ".gdf", ".fif", ".set", ".vhdr", ".mat"}
LABELS = {"ADHD": "ADHD", "HEALTHY": "Control", "CONTROL": "Control", "HEALTHY CONTROL": "Control"}


def sha256(filename):
    digest = hashlib.sha256()
    with Path(filename).open("rb") as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def subject_id(value):
    value = value.strip()
    if not value.startswith("sub-"):
        value = "sub-" + value
    if not re.fullmatch(r"sub-[A-Za-z0-9]+", value):
        raise ValueError("Invalid subject identifier in metadata.")
    return value


def load_labels(filename):
    labels = {}
    with filename.open(encoding="utf-8-sig", newline="") as stream:
        reader = csv.DictReader(stream, delimiter="\t")
        if not {"participant_id", "diagnosis"} <= set(reader.fieldnames or []):
            raise ValueError("participants.tsv must contain participant_id and diagnosis.")
        for row in reader:
            sid = subject_id(row["participant_id"])
            raw = row["diagnosis"].strip()
            value = (LABELS.get(raw.upper(), ""), raw)
            if sid in labels and labels[sid] != value:
                raise ValueError("Conflicting ground-truth labels for " + sid)
            labels[sid] = value
    return labels


def load_splits(filename):
    if filename is None:
        return {}, ""
    splits = {}
    with filename.open(encoding="utf-8-sig", newline="") as stream:
        for row in csv.DictReader(stream):
            sid = subject_id(row["subject_id"])
            split = row["split"].strip().lower()
            provenance = row.get("provenance", "").strip()
            if split in {"train", "training"}:
                split = "training"
            elif split in {"val", "validation"}:
                split = "validation"
            elif split in {"test", "held_out", "independent_held_out"}:
                if not provenance or row.get("verified_independent", "").lower() not in {"true", "1", "yes"}:
                    raise ValueError("Held-out membership requires provenance and verified_independent=true.")
                split = "independent_held_out"
            else:
                split = "exploratory"
            if sid in splits and splits[sid] != (split, provenance):
                raise ValueError("A subject appears in conflicting splits: " + sid)
            splits[sid] = (split, provenance)
    return splits, sha256(filename)


def discover(root):
    groups = defaultdict(lambda: {"EC": [], "EO": []})
    for folder in sorted(root.rglob("sub-*")):
        if not folder.is_dir() or not re.fullmatch(r"sub-[A-Za-z0-9]+", folder.name):
            continue
        sessions = [p for p in folder.iterdir() if p.is_dir() and p.name.startswith("ses-")]
        for session in sessions:
            groups[(folder.name, session.name, "")]
        for recording in sorted(folder.rglob("*")):
            if not recording.is_file() or recording.suffix.lower() not in RECORDINGS:
                continue
            if not recording.resolve().is_relative_to(root):
                raise ValueError("Recording points outside the dataset.")
            entities = dict(re.findall(r"(?:^|_)([A-Za-z]+)-([^_]+)", recording.stem))
            condition = {"restec": "EC", "resteo": "EO"}.get(entities.get("task", "").lower())
            if condition is None:
                continue
            sid = subject_id(entities.get("sub", folder.name))
            session_folder = next((p.name for p in recording.parents if p.name.startswith("ses-")), None)
            session = "ses-" + entities["ses"] if "ses" in entities else session_folder
            if sid != folder.name or not session or (session_folder and session != session_folder):
                raise ValueError("Subject/session identifiers disagree: " + recording.name)
            extra = "_".join(f"{key}-{value}" for key, value in sorted(entities.items()) if key not in {"sub", "ses", "task"})
            groups[(sid, session, extra)][condition].append(recording)
    # Empty folder placeholders are replaced by their actual acquisition/run groups.
    actual = {(sid, session) for sid, session, run in groups if run}
    return {key: value for key, value in sorted(groups.items()) if key[2] or key[:2] not in actual}


@contextmanager
def exclusive_output(output):
    with (output / ".batch.lock").open("a+b") as lock:
        lock.seek(0, 2)
        if lock.tell() == 0:
            lock.write(b"0")
            lock.flush()
        lock.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        try:
            yield
        finally:
            lock.seek(0)
            if os.name == "nt":
                msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
            else:
                fcntl.flock(lock, fcntl.LOCK_UN)


def write_csv(filename, rows):
    temporary = filename.with_suffix(".csv.tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=FIELDS)
        writer.writeheader()
        writer.writerows(sorted(rows, key=lambda r: (r["subject_id"], r["session_id"], r["run_id"])))
        stream.flush()
        os.fsync(stream.fileno())
    os.replace(temporary, filename)


def checkpoint(output, records):
    write_csv(output / "predictions.csv", records.values())
    write_csv(output / "failures.csv", [
        row for row in records.values() if row["status"] not in {"completed", "predicted"}
    ])


class FirebaseSession:
    def __init__(self, uid, token_file):
        self.token_file = token_file
        self.token = os.environ.get("ATTUNE_FIREBASE_ID_TOKEN", "")
        self.refresh_token = ""
        self.expires = 0
        from dotenv import dotenv_values
        self.api_key = dotenv_values(PROJECT / "frontend" / ".env.local").get("NEXT_PUBLIC_FIREBASE_API_KEY")
        self.admin = None
        if not token_file and not self.token:
            sys.path.insert(0, str(PROJECT / "backend"))
            from app.core.config import Settings
            from app.auth.firebase import _get_firebase_app
            from firebase_admin import auth
            settings = Settings()
            self.admin = _get_firebase_app(settings.firebase_project_id, settings.google_application_credentials)
            if not uid:
                page = auth.list_users(max_results=2, app=self.admin)
                if len(page.users) != 1 or page.next_page_token:
                    raise ValueError("Specify --firebase-uid for your existing Attune account.")
                uid = page.users[0].uid
            auth.get_user(uid, app=self.admin)  # Never create an account.
            self.uid = uid

    def bearer(self, client, force=False):
        if self.token_file:
            return self.token_file.read_text(encoding="utf-8-sig").strip()
        if self.token and not force and (not self.expires or time.time() < self.expires - 60):
            return self.token
        if not self.api_key:
            raise ValueError("Firebase Web API key is missing in frontend/.env.local.")
        if self.refresh_token:
            response = client.post("https://securetoken.googleapis.com/v1/token", params={"key": self.api_key},
                                   data={"grant_type": "refresh_token", "refresh_token": self.refresh_token}, timeout=30)
            if response.status_code != 200:
                raise RuntimeError("Firebase token refresh failed; sign in again.")
            data = response.json()
            self.token, self.refresh_token = data["id_token"], data["refresh_token"]
            self.expires = time.time() + int(data["expires_in"])
        elif self.admin:
            from firebase_admin import auth
            custom = auth.create_custom_token(self.uid, app=self.admin).decode()
            response = client.post("https://identitytoolkit.googleapis.com/v1/accounts:signInWithCustomToken",
                                   params={"key": self.api_key}, json={"token": custom, "returnSecureToken": True}, timeout=30)
            if response.status_code != 200:
                raise RuntimeError("Firebase sign-in failed; check the existing account and project.")
            data = response.json()
            self.token, self.refresh_token = data["idToken"], data["refreshToken"]
            self.expires = time.time() + int(data["expiresIn"])
        else:
            raise RuntimeError("The supplied Firebase ID token expired. Supply a fresh token.")
        return self.token


class AuthenticationFailure(RuntimeError):
    pass


def predict(client, base, session, ec, eo):
    for attempt in range(3):
        with ExitStack() as stack:
            files = {"restEC_file": (ec.name, stack.enter_context(ec.open("rb")), "application/octet-stream"),
                     "restEO_file": (eo.name, stack.enter_context(eo.open("rb")), "application/octet-stream")}
            try:
                response = client.post(base + "/api/v1/eeg/batch-predict", files=files,
                                       headers={"Authorization": "Bearer " + session.bearer(client, force=attempt > 0)})
            except httpx.RequestError:
                if attempt == 2:
                    raise RuntimeError("Prediction request failed or timed out.")
                time.sleep(2)
                continue
        if response.status_code == 401 and attempt < 2:
            continue
        if response.status_code in {401, 403}:
            raise AuthenticationFailure("Firebase authentication was rejected; update the signed-in token before resuming.")
        if response.status_code in {429, 502, 503, 504} and attempt < 2:
            time.sleep(min(30, 2 ** (attempt + 1)))
            continue
        if response.status_code != 200:
            raise RuntimeError("Prediction API HTTP " + str(response.status_code))
        return response.json()
    raise RuntimeError("Firebase authentication failed.")


def copy_recordings(output, root, row, existing):
    label, sid = row["predicted_label"], row["subject_id"]
    classifications = {r["predicted_label"] for r in existing
                       if r["subject_id"] == sid and r["status"] == "completed"}
    classifications |= {name for name in ("ADHD", "Control") if (output / name / sid).exists()}
    if classifications - {label}:
        raise ValueError("Subject has conflicting session classifications; existing copies are preserved.")
    for condition in ("ec", "eo"):
        source = root / row[condition + "_file"]
        relative = source.relative_to(next(p for p in source.parents if p.name == sid))
        destination = output / label / sid / relative
        if not destination.resolve().is_relative_to(output):
            raise ValueError("Output path escapes its directory.")
        if destination.exists():
            if sha256(destination) != row[condition + "_sha256"]:
                raise ValueError("A destination file differs from the original; it was not overwritten.")
            continue
        staging = output / (".copy-" + uuid4().hex + ".tmp")
        try:
            shutil.copy2(source, staging)
            if sha256(staging) != row[condition + "_sha256"]:
                raise ValueError("Copy verification failed.")
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(staging, destination)
        finally:
            staging.unlink(missing_ok=True)


def metrics(rows):
    rows = [r for r in rows if r["actual_label"] in {"ADHD", "Control"} and r["predicted_label"] in {"ADHD", "Control"} and r["model_score"] != ""]
    tp = sum(r["actual_label"] == r["predicted_label"] == "ADHD" for r in rows)
    tn = sum(r["actual_label"] == r["predicted_label"] == "Control" for r in rows)
    fp = sum(r["actual_label"] == "Control" and r["predicted_label"] == "ADHD" for r in rows)
    fn = sum(r["actual_label"] == "ADHD" and r["predicted_label"] == "Control" for r in rows)
    def ratio(a, b):
        return a / b if b else None
    ordered = sorted(rows, key=lambda r: float(r["model_score"]))
    positive_rank_sum, index = 0.0, 0
    while index < len(ordered):
        end = index + 1
        while end < len(ordered) and float(ordered[end]["model_score"]) == float(ordered[index]["model_score"]):
            end += 1
        average_rank = (index + 1 + end) / 2
        positive_rank_sum += average_rank * sum(r["actual_label"] == "ADHD" for r in ordered[index:end])
        index = end
    positives, negatives = tp + fn, tn + fp
    return {"pairs": len(rows), "subjects": len({r["subject_id"] for r in rows}),
            "accuracy": ratio(tp + tn, len(rows)), "precision": ratio(tp, tp + fp),
            "recall": ratio(tp, positives), "specificity": ratio(tn, negatives),
            "F1-score": ratio(2 * tp, 2 * tp + fp + fn),
            "ROC-AUC": ratio(positive_rank_sum - positives * (positives + 1) / 2, positives * negatives),
            "TN": tn, "FP": fp, "FN": fn, "TP": tp}


def report(output, records, signature):
    rows = list(records.values())
    text = ["# TDBRAIN evaluation", "", "Evaluation unit is a matched EC/EO recording pair. Repeated sessions are not independent subjects.",
            "Scores are the API's ADHD-class scores. Labels are copied from participants.tsv; HEALTHY maps to Control.",
            "Unknown split membership is exploratory. The model metadata identifies TDBRAIN as training data; independence must not be assumed.",
            "Copy conflicts remain in prediction metrics to avoid selecting only convenient predictions.",
            "", "Pipeline signature " + signature, "", "## Processing status", ""]
    text += [f"- {key}: {value}" for key, value in sorted(Counter(r["status"] for r in rows).items())]
    for label, subset in [("Overall descriptive results", rows)] + [
        (split, [r for r in rows if r["split"] == split])
        for split in ("independent_held_out", "training", "validation", "exploratory")
    ]:
        if not subset:
            continue
        values = metrics(subset)
        text += ["", "## " + label, "", f"Scored labelled pairs {values['pairs']}; distinct subjects {values['subjects']}.", "",
                 "| Metric | Value |", "| --- | ---: |"]
        for key in ("accuracy", "precision", "recall", "specificity", "F1-score", "ROC-AUC"):
            value = values[key]
            text.append(f"| {key} | " + (f"{value:.6f}" if value is not None else "Undefined") + " |")
        text += ["", "Confusion matrix. Rows are actual labels and columns are predicted labels.", "",
                 "| Actual / predicted | Control | ADHD |", "| --- | ---: | ---: |",
                 f"| Control | {values['TN']} | {values['FP']} |",
                 f"| ADHD | {values['FN']} | {values['TP']} |"]
    text += ["", "Undefined metrics have a zero denominator or require a second actual class.",
             "Missing or unscored pairs and unknown actual labels are excluded from classification metrics.",
             "This is a research evaluation, not a clinical validation or diagnosis.", ""]
    temporary = output / "evaluation_report.md.tmp"
    temporary.write_text("\n".join(text), encoding="utf-8")
    os.replace(temporary, output / "evaluation_report.md")


def run(args):
    root = args.dataset.resolve()
    if not (root / "participants.tsv").is_file():
        candidates = list(root.rglob("participants.tsv"))
        if len(candidates) != 1:
            raise ValueError("Specify the dataset directory containing the verified participants.tsv.")
        root = candidates[0].parent.resolve()
    output = args.output.resolve()
    if output.is_relative_to(root) or root.is_relative_to(output):
        raise ValueError("Dataset and output directories must be separate.")
    labels_file = root / "participants.tsv"
    labels, label_hash = load_labels(labels_file), sha256(labels_file)
    splits, split_hash = load_splits(args.split_file)
    groups = discover(root)
    pairs = {key: value for key, value in groups.items() if len(value["EC"]) == len(value["EO"]) == 1}
    subjects = sorted({key[0] for key in pairs})
    if not subjects:
        raise ValueError("No unambiguous matched EC/EO recording pairs were found.")
    output.mkdir(parents=True, exist_ok=True)
    with exclusive_output(output), httpx.Client(timeout=httpx.Timeout(args.timeout, connect=15)) as client:
        session = FirebaseSession(args.firebase_uid, args.token_file)
        base = args.api_url.rstrip("/")
        status = client.get(base + "/api/v1/eeg/batch-status",
                            headers={"Authorization": "Bearer " + session.bearer(client)})
        if status.status_code != 200:
            raise RuntimeError("Authenticated batch-status API HTTP " + str(status.status_code) + ". Start the updated Attune backend.")
        info = status.json()
        if not info["classification_available"]:
            raise ValueError("The website's classifier is unavailable. Batch processing cannot change that.")
        signature = info["pipeline_signature"]
        records = {}
        checkpoint_file = output / "predictions.csv"
        if checkpoint_file.exists():
            with checkpoint_file.open(encoding="utf-8-sig", newline="") as stream:
                reader = csv.DictReader(stream)
                if reader.fieldnames != FIELDS:
                    raise ValueError("The existing predictions.csv has an incompatible schema. Use a fresh output directory.")
                for row in reader:
                    if row["pipeline_signature"] != signature or row["label_sha256"] != label_hash or row["split_sha256"] != split_hash:
                        raise ValueError("Pipeline, labels or split manifest changed. Use a fresh output directory to avoid conflicting classifications.")
                    key = (row["subject_id"], row["session_id"], row["run_id"])
                    if key in records:
                        raise ValueError("Duplicate checkpoint rows were found.")
                    records[key] = row
        completed = {r["subject_id"] for r in records.values() if r["status"] == "completed"}
        tested = {r["subject_id"] for r in records.values() if r["status"] in {"completed", "incompatible", "copy_conflict", "predicted"}}
        if args.limit_subjects is None and len(tested) < min(3, len(subjects)):
            raise ValueError("Run --limit-subjects 3 and verify the pilot before the full run.")
        selected = set(subjects[:args.limit_subjects] if args.limit_subjects else subjects)
        print(f"Found {len(labels)} metadata subjects; {len(subjects)} subjects with complete pairs; processing {len(selected)}.", flush=True)
        try:
            for key, files in groups.items():
                sid, visit, run_id = key
                paired = key in pairs
                if paired and sid not in selected:
                    continue
                row = {name: "" for name in FIELDS}
                row.update(subject_id=sid, session_id=visit, run_id=run_id,
                           actual_label=labels.get(sid, ("", ""))[0], metadata_label=labels.get(sid, ("", ""))[1],
                           label_source=str(labels_file), label_sha256=label_hash, split_sha256=split_hash,
                           split=splits.get(sid, ("exploratory", ""))[0], split_provenance=splits.get(sid, ("", ""))[1],
                           pipeline_signature=signature, artifact_version=info["artifact_version"],
                           updated_at=datetime.now(timezone.utc).isoformat())
                if not paired:
                    row.update(status="missing_pair" if len(files["EC"]) <= 1 and len(files["EO"]) <= 1 else "ambiguous_pair",
                               error=f"Found {len(files['EC'])} EC and {len(files['EO'])} EO recordings for this session/run.")
                    records.setdefault(key, row)
                    continue
                ec, eo = files["EC"][0], files["EO"][0]
                row.update(ec_file=str(ec.relative_to(root)), eo_file=str(eo.relative_to(root)),
                           ec_sha256=sha256(ec), eo_sha256=sha256(eo))
                previous = records.get(key)
                if previous:
                    if previous["ec_sha256"] and (previous["ec_sha256"], previous["eo_sha256"]) != (row["ec_sha256"], row["eo_sha256"]):
                        raise ValueError("Source recordings changed for " + sid + ". Use a fresh output directory.")
                    if previous["predicted_label"] in {"ADHD", "Control"}:
                        row = previous.copy()
                    elif previous["status"] in {"failed", "incompatible"} and not args.retry_failed:
                        continue
                try:
                    if row["predicted_label"] not in {"ADHD", "Control"}:
                        result = predict(client, base, session, ec, eo)
                        score = result.get("probability")
                        if result.get("status") != "Scored" or result.get("prediction") not in {"ADHD", "Control"} or not isinstance(score, (int, float)) or not math.isfinite(score) or not 0 <= score <= 1:
                            row.update(status="incompatible", error=str(result.get("reason") or "Website returned no compatible classification."))
                            records[key] = row
                            checkpoint(output, records)
                            print(f"{sid} {visit}: INCOMPATIBLE; completed subjects {len(completed)}/{len(selected)}", flush=True)
                            continue
                        row.update(predicted_label=result["prediction"], model_score=str(score),
                                   threshold=str(result.get("threshold", "")), status="predicted",
                                   correctness=str(row["actual_label"] == result["prediction"]) if row["actual_label"] else "")
                        records[key] = row
                        checkpoint(output, records)  # Commit actual model output before any copies.
                    copy_recordings(output, root, row, records.values())
                    row.update(status="completed", error="")
                    completed.add(sid)
                    print(f"{sid} {visit} {run_id}: {row['predicted_label']} score={float(row['model_score']):.6f}; completed subjects {len(completed & selected)}/{len(selected)}", flush=True)
                except AuthenticationFailure:
                    raise
                except (RuntimeError, ValueError, OSError) as exc:
                    row.update(status="copy_conflict" if row["predicted_label"] else "failed", error=str(exc)[:400])
                    print(f"{sid} {visit}: {row['status']}; {row['error']}", flush=True)
                records[key] = row
                checkpoint(output, records)
                report(output, records, signature)
        finally:
            checkpoint(output, records)
            report(output, records, signature)
        print("Finished. Check predictions.csv, failures.csv and evaluation_report.md in " + str(output), flush=True)
        return 0 if all(records.get(key, {}).get("status") == "completed" for key in pairs if key[0] in selected) else 2


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument("--api-url", default="http://127.0.0.1:8000")
    parser.add_argument("--firebase-uid", default=os.environ.get("ATTUNE_FIREBASE_UID"))
    parser.add_argument("--token-file", type=Path, help="Private text file containing an existing Firebase ID token.")
    parser.add_argument("--split-file", type=Path, help="CSV with subject_id, split, provenance and verified_independent.")
    parser.add_argument("--limit-subjects", type=int)
    parser.add_argument("--retry-failed", action="store_true")
    parser.add_argument("--timeout", type=float, default=300)
    args = parser.parse_args()
    if args.limit_subjects is not None and args.limit_subjects < 1:
        parser.error("--limit-subjects must be positive.")
    try:
        return run(args)
    except (ValueError, RuntimeError, OSError, httpx.HTTPError) as exc:
        print("Batch stopped: " + str(exc), file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted. Resume with the same command and output directory.", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
