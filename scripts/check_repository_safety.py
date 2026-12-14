"""Fail CI when tracked repository paths contain market data or secret artifacts.

This is a narrow tracked-path safeguard, not a replacement for secret scanning
or a review of Git history. Ignore rules alone cannot protect against git add -f.
"""
from pathlib import Path, PurePosixPath
import re
import subprocess
import sys


PROTECTED_DIRECTORIES = ("data/raw/", "data/processed/", "data/sample/", "outputs/")
PROTECTED_SUFFIXES = {
    ".csv", ".tsv", ".xls", ".xlsx", ".parquet", ".feather", ".arrow",
    ".zip", ".gz", ".7z", ".pickle", ".pkl", ".sqlite", ".db",
    ".pem", ".key", ".ipynb",
}
PROTECTED_NAMES = {
    ".pypirc", "credentials.json", "token.json", "secrets.toml",
    "id_rsa", "id_ed25519",
}



# Catch high-confidence credential formats in allowed tracked source/doc files.
# This deliberately does not claim comprehensive secret detection.
TEXT_SUFFIXES = {".py", ".md", ".toml", ".yml", ".yaml", ".txt",
                 ".json", ".sh", ".ini", ".cfg"}
TEXT_FILENAMES = {".gitignore", ".gitattributes", "Dockerfile", "Makefile"}
MAX_TEXT_SIZE = 2 * 1024 * 1024
SECRET_PATTERNS = {
    "AWS access key": re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"),
    "GitHub token": re.compile(
        r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9_])"
    ),
    "private key header": re.compile(r"-----BEGIN (?:(?:RSA|EC|OPENSSH) )?PRIVATE KEY-----"),
}


def detect_secret_signatures(content):
    """Return pattern names only. Never print or return secret contents."""
    return [label for label, regex in SECRET_PATTERNS.items()
            if regex.search(content)]


def scan_tracked_text(paths, root):
    """Scan small tracked text files; fail closed on unreadable or oversized files."""
    root = Path(root)
    failures = []
    for raw in paths:
        path = Path(raw)
        if path.suffix.casefold() not in TEXT_SUFFIXES and path.name not in TEXT_FILENAMES:
            continue
        full = root / path
        try:
            if full.is_symlink():
                raise ValueError("symlinked text file")
            if full.stat().st_size > MAX_TEXT_SIZE:
                raise ValueError("text file exceeds scan size limit")
            content = full.read_text(encoding="utf-8")
            issues = detect_secret_signatures(content)
        except (OSError, UnicodeError, ValueError):
            issues = ["unreadable or unsupported tracked text file"]
        for issue in issues:
            failures.append((raw, issue))
    return failures


def unsafe_paths(paths):
    """Return unsafe *tracked* paths, preserving order and refusing traversal."""
    bad = []
    for raw in paths:
        path = raw.replace("\\", "/")
        p = PurePosixPath(path)
        lower = path.casefold()
        name = p.name.casefold()
        if not path or p.is_absolute() or ".." in p.parts:
            bad.append(raw)
            continue
        if any(lower.startswith(prefix) for prefix in PROTECTED_DIRECTORIES):
            if name != ".gitkeep":
                bad.append(raw)
            continue
        if (
            p.suffix.casefold() in PROTECTED_SUFFIXES
            or name in PROTECTED_NAMES
            or (name.startswith(".env") and name != ".env.example")
            or any(part.casefold() in {"secrets", "credentials"} for part in p.parts[:-1])
        ):
            bad.append(raw)
    return bad


def tracked_paths():
    result = subprocess.run(
        ["git", "ls-files", "-z", "--cached"], check=True, capture_output=True
    )
    return [b.decode("utf-8", errors="surrogateescape") for b in result.stdout.split(b"\0") if b]


def main():
    try:
        paths = tracked_paths()
        problems = unsafe_paths(paths)
        secrets = [] if problems else scan_tracked_text(paths, Path.cwd())
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Repository safety check failed: {exc}", file=sys.stderr)
        return 2
    if problems:
        print("Unsafe tracked paths (remove from Git index before merging):", file=sys.stderr)
        for path in problems:
            print(f"  {path}", file=sys.stderr)
        return 1
    if secrets:
        print("Potential credentials or unreadable tracked text files:", file=sys.stderr)
        for path, label in secrets:
            print(f"  {path}: {label}", file=sys.stderr)
        return 1
    print("Tracked-file safety check passed (paths and high-confidence secret signatures).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
