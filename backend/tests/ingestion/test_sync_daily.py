import httpx
from typer.testing import CliRunner

from src.cli import DAILY_SYNC_STEPS, app, resolve_daily_steps, run_daily_sync


def test_resolve_daily_steps_filtering() -> None:
    assert tuple(resolve_daily_steps()) == DAILY_SYNC_STEPS
    assert resolve_daily_steps(only=["cninfo", "aidd-papers"]) == [
        "cninfo",
        "aidd-papers",
    ]
    filtered = resolve_daily_steps(skip=["clinical-trials", "extract-drugs", "opentargets"])
    assert "clinical-trials" not in filtered
    assert "extract-drugs" not in filtered
    assert "opentargets" not in filtered
    assert filtered[0] == "openfda"


async def test_run_daily_sync_fault_isolation_and_all_fail_exit_code() -> None:
    called: list[str] = []

    async def _ok_runner(_client: httpx.AsyncClient) -> tuple[str, str]:
        called.append("ok")
        return "OK", "fetched=3"

    async def _boom_runner(_client: httpx.AsyncClient) -> tuple[str, str]:
        called.append("boom")
        raise RuntimeError("upstream 503")

    async def _after_runner(_client: httpx.AsyncClient) -> tuple[str, str]:
        called.append("after")
        return "PARTIAL", "companies=2"

    async with httpx.AsyncClient() as client:
        code, results = await run_daily_sync(
            only=["openfda", "hkexnews", "cninfo"],
            step_runners={
                "openfda": _ok_runner,
                "hkexnews": _boom_runner,
                "cninfo": _after_runner,
            },
            client=client,
            dispose_engine=False,
        )
        assert code == 0
        assert called == ["ok", "boom", "after"]
        assert [(r.name, r.status) for r in results] == [
            ("openfda", "OK"),
            ("hkexnews", "FAILED"),
            ("cninfo", "PARTIAL"),
        ]
        assert "RuntimeError: upstream 503" in results[1].detail

        fail_code, fail_results = await run_daily_sync(
            only=["hkexnews", "cninfo"],
            step_runners={
                "hkexnews": _boom_runner,
                "cninfo": _boom_runner,
            },
            client=client,
            dispose_engine=False,
        )
        assert fail_code == 1
        assert all(r.status == "FAILED" for r in fail_results)


def test_sync_daily_list_steps_cli() -> None:
    runner = CliRunner()
    res = runner.invoke(app, ["sync", "daily", "--list-steps"])
    assert res.exit_code == 0
    for step in DAILY_SYNC_STEPS:
        assert step in res.stdout
