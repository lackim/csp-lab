"""Running demo nodes on libcsp 1.x beside libcsp 2.x on one CSP v1 network."""

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from csp_lab import docker
from csp_lab.cli import app

runner = CliRunner()


@pytest.fixture
def started(lab_root: Path, monkeypatch: pytest.MonkeyPatch):
    """Fake Compose; record the overlay each start receives."""
    overlays: list[object] = []

    def start(
        protocol: int, image: str, project: str, build: bool, extra_file: Path | None = None
    ) -> None:
        overlays.append(None if extra_file is None else json.loads(extra_file.read_text()))

    monkeypatch.setattr(docker, "start_project", start)
    monkeypatch.setattr(docker, "compose", lambda *args, **kwargs: "hub\nnode2\nnode3\n")
    monkeypatch.setattr(
        docker,
        "ping_with_protocol",
        lambda target, *a, **k: docker.PingResult(target=target, reachable=True, rttMs=1),
    )
    return overlays


def invoke(*args: str) -> tuple[int, dict[str, object]]:
    result = runner.invoke(app, [*args, "--json"])
    return result.exit_code, json.loads(result.stdout)


def test_legacy_node_replaces_the_node_program(started):
    code, data = invoke("up", "--protocol", "1", "--legacy-node", "3")
    assert code == 0, data
    assert data == {"started": True, "protocol": 1, "libcspVersion": "2.1", "legacyNodes": [3]}
    assert started == [
        {
            "services": {
                "node3": {
                    "entrypoint": ["/usr/local/bin/csp-lab-legacy"],
                    "command": ["server", "3", "hub"],
                }
            }
        }
    ]
    assert invoke("topology")[1]["legacyNodes"] == [3]
    assert invoke("doctor")[1]["legacyNodes"] == [3]
    assert invoke("status")[1]["state"]["legacyNodes"] == [3]


def test_both_demo_nodes_can_be_legacy(started):
    code, data = invoke("up", "--protocol", "1", "--legacy-node", "3", "--legacy-node", "2")
    assert code == 0, data
    assert data["legacyNodes"] == [2, 3]
    assert sorted(started[0]["services"]) == ["node2", "node3"]  # type: ignore[index]


def test_plain_lab_output_is_unchanged(started):
    code, data = invoke("up", "--protocol", "1")
    assert code == 0
    assert data == {"started": True, "protocol": 1, "libcspVersion": "2.1"}
    assert started == [None]
    assert "legacyNodes" not in invoke("topology")[1]
    assert "legacyNodes" not in invoke("doctor")[1]


@pytest.mark.parametrize(
    "args,message",
    [
        (["--protocol", "2", "--legacy-node", "3"], "CSP v1 only"),
        (["--protocol", "1", "--legacy-node", "4"], "2 or 3"),
        (["--protocol", "1", "--legacy-node", "5"], "2 or 3"),
        (["--protocol", "1", "--legacy-node", "3", "--legacy-node", "3"], "appear once"),
    ],
)
def test_invalid_legacy_nodes_never_start_a_lab(started, args, message):
    code, data = invoke("up", *args)
    assert code == 1
    assert message in str(data["error"])
    assert started == []


def test_legacy_nodes_combine_with_a_local_libcsp(tmp_path: Path):
    overlay = tmp_path / "overlay.json"
    docker.write_libcsp_overlay(overlay, tmp_path, "b" * 40, (3,))
    services = json.loads(overlay.read_text())["services"]
    assert sorted(services) == ["hub", "node3"]
    assert services["hub"]["build"]["args"]["CSP_LAB_LIBCSP_REV"] == "b" * 40
