"""Fail-closed audit of locally built source and wheel release artifacts.

Checks source-module parity and a narrow package-content allowlist. It is not
a license review, comprehensive secrets audit or software-supply-chain proof.
"""
import argparse
import hashlib
import io
from pathlib import Path, PurePosixPath
import re
import stat
import sys
import tarfile
import tomllib
import zipfile

MAX_MEMBER_BYTES = 3 * 1024 * 1024
MAX_ARCHIVE_BYTES = 24 * 1024 * 1024
ROOT_FILES = {
    "README.md", "LICENSE", "CHANGELOG.md", "CONTRIBUTING.md",
    "SECURITY.md", "pyproject.toml", "MANIFEST.in", "PKG-INFO",
}
SOURCE_PREFIXES = {
    "src/quantitative_etf/": ".py",
    "tests/": ".py",
    "scripts/": (".py", ".md"),
    "docs/": ".md",
    "configs/": ".yaml",
    "constraints/": ".txt",
}
DIST_INFO_FILES = {"METADATA", "WHEEL", "RECORD", "top_level.txt", "entry_points.txt"}
EGG_INFO_FILES = {"PKG-INFO", "SOURCES.txt", "dependency_links.txt",
                  "requires.txt", "top_level.txt", "entry_points.txt"}
TEXT_ENDINGS = {".py", ".md", ".txt", ".yaml", ".toml", ".in", ".cfg"}
SIGNATURES = {
    "AWS access key": re.compile(r"(?<![A-Za-z0-9])(?:AKIA|ASIA)[A-Z0-9]{16}(?![A-Za-z0-9])"),
    "GitHub token": re.compile(
        r"(?<![A-Za-z0-9_])(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})(?![A-Za-z0-9_])"
    ),
    "private key": re.compile(r"-----BEGIN (?:(?:RSA|EC|OPENSSH) )?PRIVATE KEY-----"),
}


def _safe_path(name):
    if not name or "\\" in name or name.startswith("/") or ":" in name:
        raise ValueError("Unsafe archive path")
    parts = name.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError("Unsafe archive path")
    return PurePosixPath(name)


def _suspicious_content(name, payload):
    if payload.startswith(b"\x00") or len(payload) > MAX_MEMBER_BYTES:
        raise ValueError(f"Unsafe or oversized release file: {name}")
    if Path(name).suffix not in TEXT_ENDINGS and Path(name).name not in ROOT_FILES:
        return
    try:
        text = payload.decode("utf-8")
    except UnicodeError as exc:
        raise ValueError(f"Non-UTF8 text in release: {name}") from exc
    for label, pattern in SIGNATURES.items():
        if pattern.search(text):
            raise ValueError(f"Potential {label} in release: {name}")


def _read_wheel(path):
    members = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = _safe_path(info.filename).as_posix()
            mode = info.external_attr >> 16
            if stat.S_IFMT(mode) == stat.S_IFLNK:
                raise ValueError(f"Symlink not allowed in wheel: {name}")
            if name in members:
                raise ValueError(f"Duplicate wheel member: {name}")
            if info.file_size > MAX_MEMBER_BYTES:
                raise ValueError(f"Oversized wheel member: {name}")
            members[name] = z.read(info)
    return members


def _read_sdist(path, expected_root):
    members = {}
    with tarfile.open(path, "r:gz") as tar:
        for member in tar.getmembers():
            if member.isdir():
                # setuptools sdists include directory members ending with '/'.
                # Validate their paths without extraction or writing files.
                _safe_path(member.name.rstrip("/"))
                continue
            name = _safe_path(member.name).as_posix()
            if not member.isfile() or member.issym() or member.islnk():
                raise ValueError(f"Non-file archive member: {name}")
            if not name.startswith(expected_root + "/"):
                raise ValueError(f"Unexpected sdist root: {name}")
            relative = name[len(expected_root) + 1:]
            _safe_path(relative)
            if relative in members:
                raise ValueError(f"Duplicate sdist member: {relative}")
            if member.size > MAX_MEMBER_BYTES:
                raise ValueError(f"Oversized sdist member: {relative}")
            extracted = tar.extractfile(member)
            if extracted is None:
                raise ValueError(f"Unreadable sdist member: {relative}")
            members[relative] = extracted.read()
    return members


def _allowed_sdist(name, package):
    # setuptools generates setup.cfg inside sdists even without a tracked file.
    if name == "setup.cfg":
        return True
    if name in ROOT_FILES:
        return True
    if name.startswith(f"src/{package}.egg-info/"):
        return name.rsplit("/", 1)[-1] in EGG_INFO_FILES
    for prefix, suffix in SOURCE_PREFIXES.items():
        if name.startswith(prefix) and name.endswith(suffix):
            return True
    return False


def _allowed_wheel(name, package, version):
    if name.startswith("quantitative_etf/"):
        return name.endswith(".py")
    prefix = f"{package}-{version}.dist-info/"
    if not name.startswith(prefix):
        return False
    tail = name[len(prefix):]
    return tail in DIST_INFO_FILES or tail == "licenses/LICENSE" or tail == "LICENSE"


def audit_artifacts(wheel, sdist, root):
    root = Path(root).resolve()
    project = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))["project"]
    package = project["name"].replace("-", "_")
    version = project["version"]
    expected_sdist_root = f"{package}-{version}"
    wheels = _read_wheel(wheel)
    sdists = _read_sdist(sdist, expected_sdist_root)
    if not wheels or not sdists:
        raise ValueError("Empty release archive")
    if sum(map(len, wheels.values())) > MAX_ARCHIVE_BYTES or sum(map(len, sdists.values())) > MAX_ARCHIVE_BYTES:
        raise ValueError("Release archive content exceeds size limit")
    for name, content in sdists.items():
        if not _allowed_sdist(name, package):
            raise ValueError(f"Disallowed source archive member: {name}")
        _suspicious_content(name, content)
    for name, content in wheels.items():
        if not _allowed_wheel(name, package, version):
            raise ValueError(f"Disallowed wheel member: {name}")
        _suspicious_content(name, content)

    # Source and wheel must carry exactly the version-controlled Python package.
    python_source = {
        "quantitative_etf/" + p.relative_to(root / "src" / "quantitative_etf").as_posix(): p.read_bytes()
        for p in (root / "src" / "quantitative_etf").rglob("*.py")
    }
    if not python_source:
        raise ValueError("No Python package sources found")
    wheel_package = {name: data for name, data in wheels.items()
                     if name.startswith("quantitative_etf/")}
    sdist_package = {name[len("src/") :]: data for name, data in sdists.items()
                     if name.startswith("src/quantitative_etf/")}
    if wheel_package != python_source or sdist_package != python_source:
        raise ValueError("Built package source differs from checked-out Python modules")

    # The source archive ships the documentation and policy files checked into
    # Git. A wheel only ships importable code and package metadata.
    required = set(ROOT_FILES)
    required.update(
        path.relative_to(root).as_posix()
        for path in (root / "docs").glob("*.md")
    )
    if not required.issubset(sdists):
        raise ValueError("Source archive omitted required public documentation")
    pkg_info = sdists.get("PKG-INFO", b"")
    if f"Version: {version}\n".encode() not in pkg_info:
        raise ValueError("Source metadata missing expected version")
    metadata_name = f"{package}-{version}.dist-info/METADATA"
    metadata = wheels.get(metadata_name)
    if metadata is None or f"Version: {version}\n".encode() not in metadata:
        raise ValueError("Wheel version metadata is missing or inconsistent")
    if b"exploratory" not in metadata.lower():
        raise ValueError("Wheel metadata omits the research-only disclosure")
    for suffix in ("WHEEL", "RECORD"):
        if f"{package}-{version}.dist-info/{suffix}" not in wheels:
            raise ValueError(f"Wheel missing {suffix}")
    return {
        "version": version, "sdist_files": len(sdists),
        "wheel_files": len(wheels), "package_modules": len(python_source),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wheel", required=True)
    parser.add_argument("--sdist", required=True)
    parser.add_argument("--root", default=".")
    a = parser.parse_args(argv)
    try:
        result = audit_artifacts(a.wheel, a.sdist, a.root)
    except (OSError, ValueError, KeyError, tarfile.TarError, zipfile.BadZipFile) as exc:
        print(f"RELEASE AUDIT FAILED: {exc}", file=sys.stderr)
        return 1
    print("RELEASE AUDIT PASSED (source distribution and wheel)")
    print("Version:", result["version"])
    print("Source archive files:", result["sdist_files"])
    print("Wheel files:", result["wheel_files"])
    print("Identical Python modules:", result["package_modules"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
