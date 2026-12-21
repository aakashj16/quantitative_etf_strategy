"""Self-contained local link validation; no web or licensed market data."""
import importlib.util
from pathlib import Path
import subprocess
import sys

import pytest


SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_documentation.py"
SPEC = importlib.util.spec_from_file_location("check_documentation", SCRIPT)
checks = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(checks)


def test_relative_and_external_urls(tmp_path):
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "overview.md").write_text(
        "[Guide](../README.md) [Anchor](#local) "
        "[Public](https://github.com/example/repo) [Mail](mailto:security@example.test)",
        encoding="utf-8",
    )
    (tmp_path / "README.md").write_text("# Project", encoding="utf-8")
    assert checks.broken_links(tmp_path / "docs" / "overview.md", tmp_path) == []


@pytest.mark.parametrize("target", ["missing.md", "../missing.md", "../../escape.md"])
def test_missing_or_escaping_local_link_is_rejected(tmp_path, target):
    (tmp_path / "docs").mkdir()
    page = tmp_path / "docs" / "page.md"
    page.write_text(f"[Missing]({target})", encoding="utf-8")
    assert checks.broken_links(page, tmp_path) == [("docs/page.md", target)]


def test_real_repository_markdown_links():
    root = SCRIPT.parent.parent
    paths = checks.tracked_markdown(root)
    assert paths
    assert [problem for path in paths for problem in checks.broken_links(path, root)] == []


def test_cli_success_in_checked_out_repository():
    result = subprocess.run(
        [sys.executable, str(SCRIPT)], cwd=SCRIPT.parent.parent,
        capture_output=True, text=True, check=False, timeout=30,
    )
    assert result.returncode == 0, result.stderr
    assert "Documentation links passed" in result.stdout
