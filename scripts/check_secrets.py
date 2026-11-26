"""Local staged-changes secret and conflict-file scanner for Attune."""

from __future__ import annotations

import re
import subprocess
import sys

FORBIDDEN_PATHS = (
    re.compile(r"(^|/)(\.env(\..+)?)$", re.IGNORECASE),
    re.compile(r"client_secret.*\.json$", re.IGNORECASE),
    re.compile(r"service[-_]?account.*\.json$", re.IGNORECASE),
    re.compile(r"firebase-adminsdk.*\.json$", re.IGNORECASE),
    re.compile(r"-LAPTOP-1T9IQSEB", re.IGNORECASE),
)

ALLOWED_ENV_TEMPLATES = re.compile(r"\.env\.example$", re.IGNORECASE)

SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Groq API key", re.compile(r"gsk_[A-Za-z0-9]{20,}")),
    ("OpenAI-style key", re.compile(r"sk-[A-Za-z0-9_-]{20,}")),
    ("Google OAuth client secret", re.compile(r"GOCSPX-[A-Za-z0-9_-]{15,}")),
    ("Google API key", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    ("Private key block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("GitHub token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
)


def main() -> int:
    staged = subprocess.check_output(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACMR"],
        text=True,
    ).splitlines()

    violations: list[str] = []
    for rel_path in staged:
        if not rel_path:
            continue
        if not ALLOWED_ENV_TEMPLATES.search(rel_path):
            for pattern in FORBIDDEN_PATHS:
                if pattern.search(rel_path):
                    violations.append(f"Forbidden staged file: {rel_path}")
                    break

        try:
            diff_text = subprocess.check_output(
                ["git", "diff", "--cached", "-U0", "--", rel_path],
                text=True,
                errors="replace",
            )
        except subprocess.CalledProcessError:
            continue

        for line in diff_text.splitlines():
            if not line.startswith("+") or line.startswith("+++"):
                continue
            for label, regex in SECRET_PATTERNS:
                if regex.search(line):
                    violations.append(f"Potential {label} detected in staged diff: {rel_path}")

    if violations:
        print("COMMIT BLOCKED by Attune secret & conflict scanner:", file=sys.stderr)
        for item in violations:
            print(f"  - {item}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
