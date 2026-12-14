"""Fail CI when tracked repository paths contain market data or secret artifacts.

This is a narrow tracked-path safeguard, not a replacement for secret scanning
or a review of Git history. Ignore rules alone cannot protect against git add -f.
"""
from pathlib import PurePosixPath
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
        problems = unsafe_paths(tracked_paths())
    except (OSError, subprocess.CalledProcessError) as exc:
        print(f"Repository safety check failed: {exc}", file=sys.stderr)
        return 2
    if problems:
        print("Unsafe tracked paths (remove from Git index before merging):", file=sys.stderr)
        for path in problems:
            print(f"  {path}", file=sys.stderr)
        return 1
    print("Tracked-file safety check passed.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
