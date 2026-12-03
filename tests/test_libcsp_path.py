"""Building the lab from a caller's libcsp checkout."""

import json
import subprocess
from pathlib import Path

import pytest
from typer.testing import CliRunner

from csp_lab import docker
from csp_lab.cli import app
from csp_lab.models import LibcspBuild


def _libcsp_tree(root: Path) -> Path:
    (root / "include" / "csp").mkdir(parents=True)
    (root / "include" / "csp" / "csp.h").write_text("/* csp */\n")
    (root / "CMakeLists.txt").write_text("project(CSP VERSION 2.1)\n")
    return root


def test_rejects_a_path_that_is_not_libcsp(tmp_path: Path) -> None:
    with pytest.raises(ValueError, match="not a libcsp source tree"):
        docker.parse_libcsp_path(str(tmp_path))
    result = CliRunner().invoke(app, ["up", "--libcsp-path", str(tmp_path), "--json"])
    assert result.exit_code == 1
    assert "not a libcsp source tree" in json.loads(result.stdout)["error"]


def test_revision_marks_uncommitted_changes(tmp_path: Path) -> None:
    tree = _libcsp_tree(tmp_path / "libcsp")
    assert docker.libcsp_revision(tree) is None
    git = ["git", "-C", str(tree), "-c", "user.name=t", "-c", "user.email=t@example.invalid"]
    subprocess.run([*git, "init", "-q"], check=True)
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "init"], check=True)
    commit = subprocess.run(
        [*git, "rev-parse", "HEAD"], capture_output=True, text=True, check=True
    ).stdout.strip()
    assert docker.libcsp_revision(tree) == commit
    (tree / "include" / "csp" / "csp.h").write_text("/* changed */\n")
    assert docker.libcsp_revision(tree) == commit + "-dirty"


def test_up_builds_from_the_checkout_and_records_it(
    lab_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = _libcsp_tree(tmp_path / "libcsp")
    overlays: list[dict[str, object]] = []

    def start(
        protocol: int, image: str, project: str, build: bool, extra_file: Path | None = None
    ) -> None:
        assert build
        assert extra_file is not None
        overlays.append(json.loads(extra_file.read_text()))

    monkeypatch.setattr(docker, "start_project", start)
    monkeypatch.setattr(docker, "libcsp_revision", lambda path: "a" * 40 + "-dirty")
    monkeypatch.setattr(
        docker,
        "image_libcsp",
        lambda image: LibcspBuild(
            source="local", version="2.2", revision="a" * 40 + "-dirty", labPatch="skipped"
        ),
    )
    monkeypatch.setattr(docker, "compose", lambda *args, **kwargs: "hub\nnode2\nnode3\n")
    monkeypatch.setattr(docker, "ping_with_protocol", lambda target, *a, **k: docker.PingResult(
        target=target, reachable=True, rttMs=1
    ))

    runner = CliRunner()
    result = runner.invoke(app, ["up", "--protocol", "1", "--libcsp-path", str(tree), "--json"])
    assert result.exit_code == 0, result.output
    build = overlays[0]["services"]["hub"]["build"]  # type: ignore[index]
    assert build == {
        "args": {
            "CSP_LAB_LIBCSP": "libcsp-local",
            "CSP_LAB_LIBCSP_SOURCE": "local",
            "CSP_LAB_LIBCSP_PATCH": "AUTO",
            "CSP_LAB_LIBCSP_REV": "a" * 40 + "-dirty",
        },
        "additional_contexts": {"libcsp-local": str(tree.resolve())},
    }
    expected = {
        "source": "local",
        "path": str(tree.resolve()),
        "version": "2.2",
        "revision": "a" * 40 + "-dirty",
        "labPatch": "skipped",
    }
    assert json.loads(result.stdout)["libcsp"] == expected
    status = json.loads(runner.invoke(app, ["status", "--json"]).stdout)
    assert status["state"]["libcsp"] == expected
    doctor = json.loads(runner.invoke(app, ["doctor", "--json"]).stdout)
    assert doctor["libcspVersion"] == "2.2"
    assert doctor["libcsp"] == expected


def test_up_rolls_back_when_image_lacks_local_provenance(
    lab_root: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = _libcsp_tree(tmp_path / "libcsp")
    stopped: list[str] = []
    monkeypatch.setattr(docker, "start_project", lambda *args, **kwargs: None)
    monkeypatch.setattr(docker, "libcsp_revision", lambda path: None)
    monkeypatch.setattr(docker, "image_libcsp", lambda image: None)
    monkeypatch.setattr(docker, "stop_project", lambda *args: stopped.append(args[2]))
    with pytest.raises(RuntimeError, match="does not record the local libcsp"):
        docker.up(2, libcsp_path=tree)
    assert stopped == ["csp-lab"]
    assert docker.get_state() is None


def test_failed_build_reports_the_end_of_its_log() -> None:
    script = (
        "for i in $(seq 4000); do echo line$i; done; "
        "echo compiler-error; echo summary >&2; exit 3"
    )
    with pytest.raises(RuntimeError) as failure:
        docker.run("sh", ["-c", script], output_in_error=True)
    message = str(failure.value)
    assert "compiler-error" in message and "summary" in message
    assert "line1\n" not in message
    assert len(message) < docker.ERROR_DETAIL_LIMIT + 100
