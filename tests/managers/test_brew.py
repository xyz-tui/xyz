from __future__ import annotations

import pytest

from xyz.managers.base import Package
from xyz.managers.brew import BrewManager


@pytest.fixture
def manager():
    return BrewManager()


async def test_check_orphans_from_leaves_and_versions(manager, fake_subprocess) -> None:
    info_json = """{
      \"formulae\": [
        {\"name\": \"colima\", \"installed\": [{\"installed_as_dependency\": false, \"installed_on_request\": true}]},
        {\"name\": \"readline\", \"installed\": [{\"installed_as_dependency\": true, \"installed_on_request\": false}]}
      ]
    }"""
    with fake_subprocess("xyz.managers.brew") as mocked:
        mocked.side_effect = [
            ("colima\nreadline\n", "", 0),
            ("colima 0.7.4\nreadline 8.2.10\n", "", 0),
            (info_json, "", 0),
        ]
        result = await manager.check_orphans()

    assert result == [
        Package(name="readline", version="8.2.10", manager="brew", is_orphan=True),
    ]


async def test_outdated_skips_pinned_and_disables_auto_update(fake_subprocess) -> None:
    import json

    from xyz.managers.brew import BrewManager

    payload = json.dumps({
        "formulae": [
            {"name": "wget", "installed_versions": ["1.21", "1.22"], "current_version": "1.24",
             "pinned": False},
            {"name": "node", "installed_versions": ["20.0"], "current_version": "22.0",
             "pinned": True},
        ],
        "casks": [{"name": "firefox", "installed_versions": ["1"], "current_version": "2"}],
    })
    with fake_subprocess("xyz.managers.brew", stdout=payload) as run:
        result = await BrewManager().outdated()

    assert [(p.name, p.current, p.latest) for p in result] == [("wget", "1.22", "1.24")]
    assert run.call_args.kwargs["env"] == {"HOMEBREW_NO_AUTO_UPDATE": "1"}


async def test_upgrade_does_not_disable_auto_update(fake_subprocess) -> None:
    from xyz.managers.brew import BrewManager

    with fake_subprocess("xyz.managers.brew") as run:
        await BrewManager().update("wget")

    assert "env" not in run.call_args.kwargs
