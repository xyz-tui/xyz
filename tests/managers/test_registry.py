from __future__ import annotations

import asyncio
from unittest.mock import AsyncMock, MagicMock


from xyz.managers.base import BaseManager, Package
from xyz.managers.registry import ManagerRegistry


def _mock_manager(packages: list[Package] | Exception) -> BaseManager:
    m = MagicMock(spec=BaseManager)
    if isinstance(packages, Exception):
        m.list = AsyncMock(side_effect=packages)
    else:
        m.list = AsyncMock(return_value=packages)
    m.check_orphans = AsyncMock(return_value=[])
    return m


_PKG_A = Package(name="requests", version="2.31.0", manager="pip")
_PKG_B = Package(name="typescript", version="5.4.5", manager="npm")


async def test_registry_gathers_all_managers() -> None:
    registry = ManagerRegistry(managers=[
        _mock_manager([_PKG_A]),
        _mock_manager([_PKG_B]),
    ])
    packages = await registry.scan_all()
    assert len(packages) == 2
    assert _PKG_A in packages
    assert _PKG_B in packages


async def test_registry_swallows_failed_manager() -> None:
    registry = ManagerRegistry(managers=[
        _mock_manager(RuntimeError("pip not found")),
        _mock_manager([_PKG_B]),
    ])
    packages = await registry.scan_all()
    assert packages == [_PKG_B]


async def test_registry_swallows_timeout() -> None:
    async def slow_list() -> list[Package]:
        await asyncio.sleep(100)
        return []

    slow = MagicMock(spec=BaseManager)
    slow.list = slow_list

    registry = ManagerRegistry(managers=[slow], timeout=0.01)
    packages = await registry.scan_all()
    assert packages == []


async def test_registry_empty_managers() -> None:
    registry = ManagerRegistry(managers=[])
    packages = await registry.scan_all()
    assert packages == []


async def test_registry_combines_packages_from_multiple_managers() -> None:
    pkg_c = Package(name="pip", version="23.0.1", manager="pip")
    registry = ManagerRegistry(managers=[
        _mock_manager([_PKG_A, pkg_c]),
        _mock_manager([_PKG_B]),
    ])
    packages = await registry.scan_all()
    assert len(packages) == 3


async def test_registry_one_manager_fails_others_succeed() -> None:
    registry = ManagerRegistry(managers=[
        _mock_manager(TimeoutError()),
        _mock_manager([_PKG_A]),
        _mock_manager(OSError("command not found")),
        _mock_manager([_PKG_B]),
    ])
    packages = await registry.scan_all()
    assert sorted(p.name for p in packages) == ["requests", "typescript"]


async def test_registry_marks_orphan_packages_from_manager_signal() -> None:
    pip_pkg = Package(name="urllib3", version="2.2.1", manager="pip")
    npm_pkg = Package(name="eslint", version="8.57.0", manager="npm")

    pip_manager = _mock_manager([pip_pkg])
    pip_manager.name = "pip"
    pip_manager.check_orphans = AsyncMock(
        return_value=[Package(name="urllib3", version="2.2.1", manager="pip", is_orphan=True)]
    )

    npm_manager = _mock_manager([npm_pkg])
    npm_manager.name = "npm"
    npm_manager.check_orphans = AsyncMock(return_value=[])

    registry = ManagerRegistry(managers=[pip_manager, npm_manager])
    packages = await registry.scan_all()
    by_key = {(p.manager, p.name): p for p in packages}

    assert by_key[("pip", "urllib3")].is_orphan is True
    assert by_key[("npm", "eslint")].is_orphan is False


async def test_registry_keeps_list_when_orphan_check_times_out() -> None:
    pkg = Package(name="colima", version="0.7.4", manager="brew")

    async def fast_list() -> list[Package]:
        return [pkg]

    async def slow_orphans() -> list[Package]:
        await asyncio.sleep(100)
        return []

    manager = MagicMock(spec=BaseManager)
    manager.name = "brew"
    manager.list = fast_list
    manager.check_orphans = slow_orphans

    registry = ManagerRegistry(managers=[manager], timeout=0.01)
    packages = await registry.scan_all()

    assert packages == [pkg]


# -- outdated scan / upgrade_all --

from xyz.managers.base import OutdatedPackage  # noqa: E402


def _op(name: str, manager: str) -> OutdatedPackage:
    return OutdatedPackage(name=name, current="1", latest="2", manager=manager)


def _named(name: str, update: AsyncMock | None = None) -> MagicMock:
    m = MagicMock(spec=BaseManager)
    m.name = name
    m.update = update or AsyncMock(return_value=(True, "ok"))
    return m


async def test_scan_outdated_reports_failed_manager_and_keeps_others() -> None:
    good, bad = _named("npm"), _named("pip")
    good.outdated = AsyncMock(return_value=[_op("ts", "npm")])
    bad.outdated = AsyncMock(side_effect=RuntimeError("no network"))
    found, failed = await ManagerRegistry(managers=[bad, good]).scan_outdated()
    assert found == {"npm": [_op("ts", "npm")]}
    assert failed == ["pip"]


async def test_upgrade_all_runs_managers_concurrently_but_serial_within_one() -> None:
    log: list[str] = []
    active = {"pip": 0, "npm": 0}
    peak = {"pip": 0, "npm": 0}
    both_started = asyncio.Event()

    def make(name: str) -> MagicMock:
        async def update(pkg: str, dry_run: bool = False) -> tuple[bool, str]:
            active[name] += 1
            peak[name] = max(peak[name], active[name])
            log.append(f"start {name}")
            if {"start pip", "start npm"} <= set(log):
                both_started.set()
            await asyncio.wait_for(both_started.wait(), timeout=1)  # needs the other manager
            await asyncio.sleep(0)
            active[name] -= 1
            return True, ""

        return _named(name, AsyncMock(side_effect=update))

    registry = ManagerRegistry(managers=[make("pip"), make("npm")])
    results = await registry.upgrade_all({
        "pip": [_op("a", "pip"), _op("b", "pip")],
        "npm": [_op("c", "npm"), _op("d", "npm")],
    })
    assert len(results) == 4 and all(r.ok for r in results)
    assert peak == {"pip": 1, "npm": 1}  # serial inside a manager
    assert log[:2] in (["start pip", "start npm"], ["start npm", "start pip"])  # concurrent


async def test_upgrade_all_partial_failures_do_not_stop_the_run() -> None:
    calls: list[str] = []

    async def update(name: str, dry_run: bool = False) -> tuple[bool, str]:
        calls.append(name)
        if name == "bad":
            return False, "ERROR: nope\nmore"
        if name == "boom":
            raise RuntimeError("kaboom")
        return True, "done"

    seen: list[str] = []
    registry = ManagerRegistry(managers=[_named("npm", AsyncMock(side_effect=update))])
    results = await registry.upgrade_all(
        {"npm": [_op("bad", "npm"), _op("boom", "npm"), _op("good", "npm")]},
        on_progress=lambda r: seen.append(r.pkg.name),
    )
    assert calls == ["bad", "boom", "good"]
    assert [(r.pkg.name, r.ok) for r in results] == [
        ("bad", False), ("boom", False), ("good", True)
    ]
    assert results[1].output == "kaboom"
    assert seen == ["bad", "boom", "good"]


async def test_upgrade_all_upgrades_pip_itself_last() -> None:
    order: list[str] = []

    async def update(name: str, dry_run: bool = False) -> tuple[bool, str]:
        order.append(name)
        return True, ""

    registry = ManagerRegistry(managers=[_named("pip", AsyncMock(side_effect=update))])
    pkgs = [_op("pip", "pip"), _op("requests", "pip"), _op("rich", "pip")]
    await registry.upgrade_all({"pip": pkgs})
    assert order == ["requests", "rich", "pip"]


async def test_upgrade_all_has_no_scan_timeout() -> None:
    async def slow(name: str, dry_run: bool = False) -> tuple[bool, str]:
        await asyncio.sleep(0.05)
        return True, ""

    registry = ManagerRegistry(managers=[_named("npm", AsyncMock(side_effect=slow))], timeout=0.001)
    results = await registry.upgrade_all({"npm": [_op("a", "npm")]})
    assert results[0].ok


async def test_upgrade_all_unknown_manager_is_a_failed_result() -> None:
    results = await ManagerRegistry(managers=[]).upgrade_all({"pip": [_op("a", "pip")]})
    assert not results[0].ok and "not found" in results[0].output
