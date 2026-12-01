from __future__ import annotations

import os
import sys

from xyz.managers._subprocess import run_command

_PRINT_VAR = "import os; print(os.environ.get('XYZ_TEST_VAR', 'unset'))"


async def test_env_is_merged_over_os_environ() -> None:
    code = "import os; print(os.environ['XYZ_TEST_VAR'], 'PATH' in os.environ)"
    out, _, rc = await run_command(
        [sys.executable, "-c", code],
        env={"XYZ_TEST_VAR": "hello"},
    )
    assert rc == 0
    assert out.split() == ["hello", "True"]


async def test_env_none_inherits_parent_environment(monkeypatch) -> None:
    monkeypatch.setenv("XYZ_TEST_VAR", "from-parent")
    out, _, _ = await run_command([sys.executable, "-c", _PRINT_VAR])
    assert out.strip() == "from-parent"


async def test_env_does_not_leak_into_parent() -> None:
    await run_command([sys.executable, "-c", "pass"], env={"XYZ_TEST_VAR": "x"})
    assert "XYZ_TEST_VAR" not in os.environ
