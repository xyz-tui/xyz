from __future__ import annotations

from xyz.managers.base import OutdatedPackage, UpgradeResult
from xyz.tui.app import _first_error_line, _format_upgrade_preview, _format_upgrade_summary


def _op(name: str, manager: str) -> OutdatedPackage:
    return OutdatedPackage(name=name, current="1.0", latest="2.0", manager=manager)


def test_preview_lists_versions_and_labels_brew() -> None:
    outdated = {"pip": [_op("rich", "pip")], "brew": [_op("wget", "brew")]}
    text = _format_upgrade_preview(outdated, ["npm"])
    assert "rich  1.0 → 2.0" in text
    assert "brew[/bold] — 1 outdated (based on the last brew update)" in text
    assert "(based on the last brew update)" not in text.split("brew")[0]
    assert "Could not check: npm" in text


def test_first_error_line_prefers_error_over_noise() -> None:
    assert _first_error_line("Collecting x\nERROR: no match\nmore") == "ERROR: no match"
    assert _first_error_line("just noise\nsecond") == "just noise"
    assert _first_error_line("") == "no output"


def test_summary_names_each_failed_package_with_first_error_line() -> None:
    results = [
        UpgradeResult(_op("ok", "pip"), True, ""),
        UpgradeResult(_op("bad", "npm"), False, "npm error EACCES\nmore"),
        UpgradeResult(_op("worse", "brew"), False, "Error: locked\nx"),
    ]
    text = _format_upgrade_summary(results)
    assert "Upgraded 1 of 3" in text
    assert "npm: bad — npm error EACCES" in text
    assert "brew: worse — Error: locked" in text
    assert _format_upgrade_summary(results[:1]) == "Upgraded 1 of 1 packages."
