"""Synthetic packaging audit tests; create no market data and publish nothing."""
import importlib.util
import io
from pathlib import Path
import tarfile
import zipfile

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "audit_distribution.py"
SPEC = importlib.util.spec_from_file_location("audit_distribution", SCRIPT)
audit = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(audit)


def make_archives(tmp_path, *, wheel_omit=None, sdist_extra=None):
    root = tmp_path / "project"
    src = root / "src" / "quantitative_etf"
    src.mkdir(parents=True)
    (root / "docs").mkdir()
    files = {
        "README.md": "# Safe exploratory software",
        "LICENSE": "MIT license",
        "CHANGELOG.md": "History",
        "CONTRIBUTING.md": "Contributors",
        "SECURITY.md": "Security",
        "MANIFEST.in": "include README.md",
        "PKG-INFO": "Metadata-Version: 2.4\nVersion: 0.2.0\n",
        "pyproject.toml": '[project]\nname = "quantitative-etf-strategy"\nversion = "0.2.0"\n',
        "docs/architecture.md": "Architecture",
        "src/quantitative_etf/__init__.py": "",
        "src/quantitative_etf/core.py": "def foo():\n    return 1\n",
    }
    for name, content in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    wheel = tmp_path / "test.whl"
    sdist = tmp_path / "test.tar.gz"
    prefix = "quantitative_etf_strategy-0.2.0/"
    with tarfile.open(sdist, "w:gz") as tar:
        for name, content in {**files, **(sdist_extra or {})}.items():
            payload = content.encode()
            member = tarfile.TarInfo(prefix + name)
            member.size = len(payload)
            tar.addfile(member, io.BytesIO(payload))
    wheel_files = {
        "quantitative_etf/__init__.py": "",
        "quantitative_etf/core.py": files["src/quantitative_etf/core.py"],
        "quantitative_etf_strategy-0.2.0.dist-info/METADATA":
            "Metadata-Version: 2.4\nName: quantitative-etf-strategy\nVersion: 0.2.0\nDescription: Exploratory research\n",
        "quantitative_etf_strategy-0.2.0.dist-info/WHEEL": "Wheel-Version: 1.0\n",
        "quantitative_etf_strategy-0.2.0.dist-info/RECORD": "",
    }
    if wheel_omit:
        wheel_files.pop(wheel_omit)
    with zipfile.ZipFile(wheel, "w") as z:
        for name, content in wheel_files.items():
            z.writestr(name, content)
    return root, wheel, sdist


def test_safe_archives_pass_and_match_source(tmp_path):
    root, wheel, sdist = make_archives(tmp_path)
    result = audit.audit_artifacts(wheel, sdist, root)
    assert result["package_modules"] == 2
    assert result["version"] == "0.2.0"


@pytest.mark.parametrize("name", [
    "data/raw/vendor.csv", "outputs/results.csv", "secrets/token.txt",
    "notebooks/with_data.ipynb",
])
def test_unexpected_sdist_files_fail_closed(tmp_path, name):
    root, wheel, sdist = make_archives(tmp_path, sdist_extra={name: "unlicensed"})
    with pytest.raises(ValueError, match="Disallowed source"):
        audit.audit_artifacts(wheel, sdist, root)


def test_missing_wheel_source_module_fails(tmp_path):
    root, wheel, sdist = make_archives(tmp_path, wheel_omit="quantitative_etf/core.py")
    with pytest.raises(ValueError, match="source differs"):
        audit.audit_artifacts(wheel, sdist, root)


def test_traversal_archive_member_is_rejected(tmp_path):
    root, wheel, sdist = make_archives(
        tmp_path, sdist_extra={"../../credentials.txt": "bad"}
    )
    with pytest.raises(ValueError, match="Unsafe archive path"):
        audit.audit_artifacts(wheel, sdist, root)


def test_release_audit_cannot_misrepresent_version(tmp_path):
    root, wheel, sdist = make_archives(tmp_path)
    with zipfile.ZipFile(wheel, "a") as z:
        z.writestr("quantitative_etf_strategy-0.3.0.dist-info/METADATA",
                   "Version: 0.3.0\n")
    with pytest.raises(ValueError, match="Disallowed wheel"):
        audit.audit_artifacts(wheel, sdist, root)


def test_normal_sdist_directories_are_accepted(tmp_path):
    root, wheel, sdist = make_archives(tmp_path)
    with tarfile.open(sdist, "r:gz") as original:
        source_members = [(member, original.extractfile(member).read())
                          for member in original if member.isfile()]
    rebuilt = tmp_path / "with_directory.tar.gz"
    with tarfile.open(rebuilt, "w:gz") as archive:
        for directory in ("quantitative_etf_strategy-0.2.0/",
                          "quantitative_etf_strategy-0.2.0/docs/"):
            member = tarfile.TarInfo(directory)
            member.type = tarfile.DIRTYPE
            archive.addfile(member)
        for member, content in source_members:
            archive.addfile(member, io.BytesIO(content))
    assert audit.audit_artifacts(wheel, rebuilt, root)["package_modules"] == 2


def test_generated_setuptools_setup_cfg_is_allowed(tmp_path):
    root, wheel, sdist = make_archives(
        tmp_path, sdist_extra={"setup.cfg": "[egg_info]\ntag_build =\n"}
    )
    assert audit.audit_artifacts(wheel, sdist, root)["version"] == "0.2.0"
