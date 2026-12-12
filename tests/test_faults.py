"""Fault scenarios report every invariant that did not hold, without Docker."""

import threading
from typing import Any

import pytest

from csp_lab import docker, faults
from csp_lab.models import InterfaceStats, LabState, SoakResult, StatsResult

INTERFACE = InterfaceStats(
    name="ZMQHUB",
    tx=0,
    rx=0,
    txError=0,
    rxError=0,
    drop=0,
    autherr=0,
    frame=0,
    txBytes=0,
    rxBytes=0,
)


def stats(target: int, free: int) -> StatsResult:
    return StatsResult(target=target, buffersFree=free, interface=INTERFACE)


class FakeLab:
    def __init__(self) -> None:
        self.started = {"hub": "t0", "node2": "t0", "node3": "t0"}
        self.actions: list[tuple[str, str]] = []
        self.restart_on_kill: str | None = None
        self.recovers = True
        self.soak_lost = 0
        self.soak_time = 5.0
        self.free_after = 10
        self.stats_calls = 0

    def run(self, command: str, args: list[str], **_: Any) -> str:
        if args[:2] == ["container", "ls"]:
            service = args[-1].rsplit("=", 1)[1]
            return f"id-{service}\n"
        if args[:2] == ["container", "inspect"]:
            return self.started[args[-1].removeprefix("id-")] + "\n"
        if args[1] in ("kill", "start"):
            self.actions.append((args[1], args[-1].removeprefix("id-")))
            if args[1] == "kill" and self.restart_on_kill:
                self.started[self.restart_on_kill] = "t1"
            return ""
        raise AssertionError(args)

    def wait_for_nodes(self, targets: tuple[int, ...], *_: Any) -> None:
        if not self.recovers:
            raise RuntimeError("did not answer")

    def soak(self, target: int, count: int, size: int, *_: Any) -> SoakResult:
        threading.Event().wait(self.soak_time)
        return SoakResult(
            target=target,
            count=count,
            size=size,
            sent=count,
            received=count - self.soak_lost,
            mismatched=0,
            lost=self.soak_lost,
            buffersLost=0,
            errors=None,
            healthy=self.soak_lost == 0,
            before=stats(target, 10),
            after=stats(target, 10),
        )

    def stats(self, target: int, *_: Any) -> StatsResult:
        self.stats_calls += 1
        return stats(target, 10 if self.stats_calls <= 2 else self.free_after)


@pytest.fixture
def lab(monkeypatch: pytest.MonkeyPatch) -> FakeLab:
    fake = FakeLab()
    monkeypatch.setattr(docker, "run", fake.run)
    monkeypatch.setattr(docker, "wait_for_nodes", fake.wait_for_nodes)
    monkeypatch.setattr(docker, "soak_with_protocol", fake.soak)
    monkeypatch.setattr(docker, "stats_with_protocol", fake.stats)
    monkeypatch.setattr(faults, "KILL_DELAY_S", 0.05)
    monkeypatch.setattr(
        docker,
        "require_state",
        lambda: LabState(protocol=2, libcspVersion="2.1", image="image", project="project"),
    )
    return fake


def failed(result: Any) -> list[str]:
    return [item.name for item in result.invariants if not item.held]


def test_node_kill_holds_and_restarts_the_victim(lab: FakeLab) -> None:
    lab.soak_time = 0.2
    result = faults.run_scenario("node-kill")
    assert result.held and result.nodes == [3, 2] and failed(result) == []
    assert lab.actions == [("kill", "node3"), ("start", "node3")]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"soak_time": 0.0}, ["killed-during-soak"]),
        ({"soak_lost": 3}, ["other-node-healthy"]),
        ({"recovers": False}, ["victim-recovers"]),
        ({"restart_on_kill": "node2"}, ["others-not-restarted"]),
    ],
)
def test_node_kill_reports_what_broke(
    lab: FakeLab, change: dict[str, Any], expected: list[str]
) -> None:
    lab.soak_time = 0.2
    for key, value in change.items():
        setattr(lab, key, value)
    result = faults.run_scenario("node-kill", 3)
    assert not result.held and failed(result) == expected


def test_hub_restart_holds(lab: FakeLab) -> None:
    result = faults.run_scenario("hub-restart")
    assert result.held and failed(result) == []
    assert lab.actions == [("kill", "hub"), ("start", "hub")]


@pytest.mark.parametrize(
    ("change", "expected"),
    [
        ({"recovers": False}, ["nodes-recover", "buffers-restored"]),
        ({"restart_on_kill": "node3"}, ["others-not-restarted"]),
        ({"free_after": 9}, ["buffers-restored"]),
    ],
)
def test_hub_restart_reports_what_broke(
    lab: FakeLab, change: dict[str, Any], expected: list[str]
) -> None:
    for key, value in change.items():
        setattr(lab, key, value)
    result = faults.run_scenario("hub-restart")
    assert not result.held and failed(result) == expected


@pytest.mark.parametrize(
    ("scenario", "node", "message"),
    [
        ("flood", None, "Scenario must be one of"),
        ("node-kill", 4, "demo node 2 or 3"),
        ("hub-restart", 2, "takes no node"),
    ],
)
def test_invalid_requests_touch_nothing(
    lab: FakeLab, scenario: str, node: int | None, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        faults.run_scenario(scenario, node)
    assert lab.actions == []
