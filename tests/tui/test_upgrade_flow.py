from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

from xyz.managers.base import OutdatedPackage, UpgradeResult
from xyz.tui.app import (
    ConfirmUpgradeAllModal,
    UpgradeProgressModal,
    UpgradeSummaryModal,
    XYZApp,
)

_OP = OutdatedPackage(name="rich", current="1.0", latest="2.0", manager="pip")


def _fake_registry(
    gate: asyncio.Event | None = None, scan_gate: asyncio.Event | None = None
) -> MagicMock:
    async def scan_outdated() -> tuple[dict[str, list[OutdatedPackage]], list[str]]:
        if scan_gate is not None:
            await scan_gate.wait()
        return {"pip": [_OP]}, []

    async def upgrade_all(outdated: object, on_progress: object = None) -> list[UpgradeResult]:
        if gate is not None:
            await gate.wait()
        return [UpgradeResult(_OP, True, "")]

    reg = MagicMock()
    reg.scan_all = AsyncMock(return_value=[])
    reg.scan_outdated = AsyncMock(side_effect=scan_outdated)
    reg.upgrade_all = AsyncMock(side_effect=upgrade_all)
    return reg


async def _wait_for(app: XYZApp, pilot: object, screen_type: type) -> None:
    for _ in range(100):
        if isinstance(app.screen, screen_type):
            return
        await pilot.pause(0.02)  # type: ignore[attr-defined]
    raise AssertionError(f"{screen_type.__name__} never appeared")


def _messages(app: XYZApp) -> str:
    return " | ".join(n.message for n in app._notifications)


async def test_shift_u_cancel_changes_nothing() -> None:
    reg = _fake_registry()
    with patch("xyz.tui.app.ManagerRegistry", return_value=reg):
        app = XYZApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")  # leave the search box so "U" is a binding, not text
            await pilot.press("U")
            await _wait_for(app, pilot, ConfirmUpgradeAllModal)
            await pilot.click("#btn-cancel")
            await pilot.pause()

            reg.upgrade_all.assert_not_called()
            assert reg.scan_all.await_count == 1  # startup scan only, no refresh
            assert not isinstance(app.screen, ConfirmUpgradeAllModal)
            assert app._upgrading is False


async def test_shift_u_while_a_run_is_in_progress_is_rejected() -> None:
    scan_gate = asyncio.Event()
    reg = _fake_registry(scan_gate=scan_gate)
    with patch("xyz.tui.app.ManagerRegistry", return_value=reg):
        app = XYZApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.press("U")
            await pilot.pause()
            await pilot.press("U")
            await pilot.pause()
            assert "An upgrade is already running." in _messages(app)
            assert reg.scan_outdated.await_count == 1  # second press started nothing

            scan_gate.set()
            await _wait_for(app, pilot, ConfirmUpgradeAllModal)
            await pilot.click("#btn-cancel")


async def test_quit_is_blocked_while_packages_are_upgrading() -> None:
    gate = asyncio.Event()
    reg = _fake_registry(gate)
    with patch("xyz.tui.app.ManagerRegistry", return_value=reg):
        app = XYZApp()
        async with app.run_test() as pilot:
            await pilot.pause()
            await pilot.press("escape")
            await pilot.press("U")
            await _wait_for(app, pilot, ConfirmUpgradeAllModal)
            await pilot.click("#btn-confirm")
            await _wait_for(app, pilot, UpgradeProgressModal)

            await pilot.press("ctrl+q")  # the modal swallows the key
            await pilot.pause()
            assert app.is_running and reg.upgrade_all.await_count == 1

            await app.action_quit()  # and the action itself refuses
            await pilot.pause()
            assert app.is_running
            assert "Wait for it to finish before quitting" in _messages(app)

            gate.set()
            await _wait_for(app, pilot, UpgradeSummaryModal)
            await pilot.click("#btn-ok")
            await pilot.pause()
            assert app._upgrading is False and app._upgrade_running is False
