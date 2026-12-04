"""send, stats, and soak: argument limits, probe commands, and strict results."""

import json
from pathlib import Path

import pytest
from test_lab import put_state
from typer.testing import CliRunner

from csp_lab import docker
from csp_lab.cli import app

runner = CliRunner()


def stats(target: int = 2, buffers: int = 15, **interface: int) -> dict[str, object]:
    counters = {
        "tx": 10,
        "rx": 10,
        "txError": 0,
        "rxError": 0,
        "drop": 0,
        "autherr": 0,
        "frame": 0,
        "txBytes": 400,
        "rxBytes": 400,
        **interface,
    }
    return {"target": target, "buffersFree": buffers, "interface": {"name": "ZMQHUB", **counters}}


def soak_line(**change: object) -> str:
    result: dict[str, object] = {
        "status": "ok",
        "count": 100,
        "size": 64,
        "sent": 100,
        "received": 100,
        "mismatched": 0,
        "lost": 0,
        "before": stats(),
        "after": stats(tx=111, rx=111),
        **change,
    }
    return "libcsp log line\n" + json.dumps(result) + "\n"


@pytest.fixture
def probe(lab_root: Path, monkeypatch: pytest.MonkeyPatch):
    """Record probe commands and answer with the next queued output."""
    put_state(lab_root, image="csp-lab:test")
    calls: list[tuple[list[str], dict[str, object]]] = []
    outputs: list[str] = []

    def execute(owner, command, image, **kwargs):
        calls.append((command, kwargs))
        return outputs.pop(0)

    monkeypatch.setattr(docker.ProbeOwner, "execute", execute)
    return calls, outputs


def invoke(*args: str):
    result = runner.invoke(app, [*args, "--json"])
    return result.exit_code, json.loads(result.stdout)


def test_stats_reads_one_node(probe):
    calls, outputs = probe
    outputs.append(json.dumps({"status": "ok", "stats": stats(3)}))
    assert invoke("stats", "3") == (0, stats(3))
    assert calls == [(["stats", "2", "4", "3"], {})]


@pytest.mark.parametrize("address", ["4", "16383", "0", "x"])
def test_node_commands_reject_the_probe_and_broadcast(probe, address):
    calls, _ = probe
    for command in (["stats", address], ["soak", address], ["send", address]):
        code, data = invoke(*command)
        assert code == 1 and "error" in data
    assert calls == []


def test_stats_timeout_and_bad_result_are_errors(probe):
    _, outputs = probe
    outputs.append('{"status":"timeout"}')
    assert invoke("stats", "2") == (
        1,
        {"error": "Node 2 did not answer the statistics services."},
    )
    bad = stats()
    bad["buffersFree"] = "15"
    outputs.append(json.dumps({"status": "ok", "stats": bad}))
    assert invoke("stats", "2") == (1, {"error": "Probe returned an invalid result."})
    outputs.append(json.dumps({"status": "ok", "stats": stats(3)}))
    assert invoke("stats", "2") == (1, {"error": "Probe returned an invalid result."})


def test_healthy_soak(probe):
    calls, outputs = probe
    outputs.append(soak_line())
    code, data = invoke("soak", "2", "--count", "100", "--size", "64")
    assert code == 0
    assert data["healthy"] is True
    assert data["buffersLost"] == 0
    assert data["errors"] == {"txError": 0, "rxError": 0, "drop": 0, "frame": 0}
    assert (data["sent"], data["received"], data["lost"]) == (100, 100, 0)
    assert calls == [(["soak", "2", "4", "2", "100", "64"], {"timeout": 120})]


@pytest.mark.parametrize(
    "change,field,value",
    [
        ({"after": stats(buffers=14)}, "buffersLost", 1),
        ({"after": stats(drop=2)}, "errors", {"txError": 0, "rxError": 0, "drop": 2, "frame": 0}),
        ({"received": 99, "lost": 1}, "lost", 1),
        ({"mismatched": 3}, "mismatched", 3),
        ({"sent": 40, "received": 40}, "received", 40),
        ({"after": None}, "buffersLost", None),
    ],
)
def test_unhealthy_soak_sets_exit_code(probe, change, field, value):
    _, outputs = probe
    outputs.append(soak_line(**change))
    code, data = invoke("soak", "2", "--count", "100", "--size", "64")
    assert code == 1
    assert data["healthy"] is False
    assert data[field] == value


@pytest.mark.parametrize(
    "args", [["--count", "0"], ["--count", "10001"], ["--size", "3"], ["--size", "257"]]
)
def test_soak_limits_never_start_a_probe(probe, args):
    calls, _ = probe
    code, data = invoke("soak", "2", *args)
    assert code == 1 and "error" in data
    assert calls == []


def test_soak_rejects_a_result_for_other_arguments(probe):
    _, outputs = probe
    outputs.append(soak_line(count=99))
    assert invoke("soak", "2", "--count", "100", "--size", "64") == (
        1,
        {"error": "Probe returned an invalid result."},
    )


def test_send_echo_and_timeout(probe):
    calls, outputs = probe
    outputs.append(json.dumps({"status": "ok", "reply": "cafe"}))
    assert invoke("send", "2", "--payload", "CAFE") == (
        0,
        {"target": 2, "port": 10, "replied": True, "reply": "cafe"},
    )
    assert calls[0] == (
        ["request", "2", "4", "2", "10", "1500"],
        {"timeout": 31.5, "input_text": "cafe\n"},
    )
    outputs.append('{"status":"timeout"}')
    assert invoke("send", "3", "--port", "20", "--timeout-ms", "100") == (
        1,
        {"target": 3, "port": 20, "replied": False, "reply": None},
    )


@pytest.mark.parametrize(
    "args",
    [
        ["--payload", "abc"],
        ["--payload", "zz"],
        ["--payload", "00" * 257],
        ["--port", "9"],
        ["--port", "64"],
        ["--timeout-ms", "99"],
    ],
)
def test_send_limits_never_start_a_probe(probe, args):
    calls, _ = probe
    code, data = invoke("send", "2", *args)
    assert code == 1 and "error" in data
    assert calls == []
