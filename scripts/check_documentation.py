"""Validate local Markdown links in tracked project documentation.

Network URLs are intentionally not fetched. Only relative links to files or
directories are checked, avoiding exposure of private inputs and CI network use.
"""
import argparse
from pathlib import Path
import re
import subprocess
import sys
from urllib.parse import unquote, urlsplit

LINK = re.compile(r"(?<!!)\[[^\]\n]+\]\(([^\)\n]+)\)")


def tracked_markdown(root):
    result = subprocess.run(
        ["git", "-C", str(root), "ls-files", "-z", "--", "*.md"],
        check=True, capture_output=True,
    )
    return [root / raw.decode("utf-8", "surrogateescape")
            for raw in result.stdout.split(b"\0") if raw]


def broken_links(path, root):
    """Return missing or escaping relative paths without issuing requests."""
    errors = []
    contents = path.read_text(encoding="utf-8")
    for match in LINK.finditer(contents):
        raw = match.group(1).strip()
        # Markdown allows optional angle brackets around a link destination.
        target = raw[1:-1] if raw.startswith("<") and raw.endswith(">") else raw
        url = urlsplit(target)
        if url.scheme or url.netloc or target.startswith("#"):
            continue
        relative = unquote(url.path)
        if not relative:
            continue
        source = (path.parent / relative).resolve()
        if not source.is_relative_to(root.resolve()) or not source.exists():
            errors.append((path.relative_to(root).as_posix(), target))
    return errors


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", default=".")
    a = parser.parse_args(argv)
    root = Path(a.root).resolve()
    try:
        paths = tracked_markdown(root)
        if not paths:
            raise ValueError("No tracked Markdown files found")
        problems = [item for path in paths for item in broken_links(path, root)]
    except (OSError, UnicodeError, ValueError, subprocess.CalledProcessError) as exc:
        print(f"Documentation check failed: {exc}", file=sys.stderr)
        return 2
    if problems:
        for file, target in problems:
            print(f"Broken local link: {file} -> {target}", file=sys.stderr)
        return 1
    print(f"Documentation links passed ({len(paths)} tracked Markdown files).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
