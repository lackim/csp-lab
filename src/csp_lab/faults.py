"""Fault scenarios: break part of a running lab and check what must still hold."""

import threading
import time
from collections.abc import Callable

from csp_lab import docker
from csp_lab.models import FaultResult, Invariant, Protocol, SoakResult, StatsResult

SCENARIOS = ("node-kill", "hub-restart")
DEMO_NODES = (2, 3)
RECOVERY_S = 30
# Long enough that the soak is still running when the node is killed.
# At about 1.5 ms per echo on a CI runner, 10000 packets take over 10 s.
KILL_SOAK_COUNT = 10000
KILL_DELAY_S = 1.5


def _container(project: str, service: str) -> str:
    ids = docker.run(
        "docker",
        [
            "container",
            "ls",
            "--all",
            "--quiet",
            "--no-trunc",
            "--filter",
            f"label=com.docker.compose.project={project}",
            "--filter",
            f"label=com.docker.compose.service={service}",
        ],
        timeout=10,
    ).split()
    if len(ids) != 1:
        raise RuntimeError(f"Expected one {service} container in {project}.")
    return ids[0]


def _started_at(container: str) -> str:
    return docker.run(
        "docker",
        ["container", "inspect", "--format", "{{.State.StartedAt}}", container],
        timeout=10,
    ).strip()


def _signal(container: str, action: str) -> None:
    docker.run("docker", ["container", action, container], timeout=30)


def _recover(
    targets: tuple[int, ...], protocol: Protocol, image: str, owner: docker.ProbeOwner
) -> int | None:
    """Milliseconds until every target answers a ping, or None after RECOVERY_S."""
    start = time.monotonic()
    try:
        docker.wait_for_nodes(targets, protocol, image, owner.project, owner)
    except RuntimeError:
        return None
    elapsed = time.monotonic() - start
    return round(elapsed * 1000) if elapsed <= RECOVERY_S else None


def _recovered(name: str, targets: tuple[int, ...], ms: int | None) -> Invariant:
    nodes = ("nodes " if len(targets) > 1 else "node ") + ", ".join(map(str, targets))
    return Invariant(
        name=name,
        held=ms is not None,
        detail=f"{nodes} answered ping after {ms} ms"
        if ms is not None
        else f"{nodes} did not answer ping within {RECOVERY_S} s",
    )


def _not_restarted(services: dict[str, str], before: dict[str, str]) -> Invariant:
    restarted = [service for service, started in services.items() if started != before[service]]
    return Invariant(
        name="others-not-restarted",
        held=not restarted,
        detail=f"restarted: {', '.join(restarted)}" if restarted else "start times unchanged",
    )


def _result(scenario: str, invariants: list[Invariant], **extra: object) -> FaultResult:
    return FaultResult.model_validate(
        {
            "scenario": scenario,
            "held": all(item.held for item in invariants),
            "invariants": invariants,
            **extra,
        }
    )


def node_kill(
    victim: int, protocol: Protocol, image: str, project: str, owner: docker.ProbeOwner
) -> FaultResult:
    """Kill one demo node during a soak of the other, then start it again."""
    if victim not in DEMO_NODES:
        raise ValueError("node-kill takes demo node 2 or 3.")
    target = DEMO_NODES[DEMO_NODES.index(victim) - 1]
    victim_id = _container(project, f"node{victim}")
    others = {service: _container(project, service) for service in ("hub", f"node{target}")}
    started = {service: _started_at(container) for service, container in others.items()}

    soak: list[SoakResult] = []
    failure: list[BaseException] = []

    def run_soak() -> None:
        try:
            soak.append(
                docker.soak_with_protocol(target, KILL_SOAK_COUNT, 64, protocol, image, owner)
            )
        except BaseException as exc:
            failure.append(exc)

    thread = threading.Thread(target=run_soak, daemon=True)
    thread.start()
    thread.join(KILL_DELAY_S)
    during = thread.is_alive()
    _signal(victim_id, "kill")
    thread.join(150)
    _signal(victim_id, "start")
    if thread.is_alive():
        raise RuntimeError(f"The soak of node {target} did not finish.")
    if failure:
        raise RuntimeError(f"The soak of node {target} failed: {failure[0]}") from failure[0]
    result = soak[0]
    recovery = _recover((victim,), protocol, image, owner)
    now = {service: _started_at(container) for service, container in others.items()}
    invariants = [
        Invariant(
            name="killed-during-soak",
            held=during,
            detail="the soak was running when the node was killed"
            if during
            else "the soak finished before the kill; the scenario did not test traffic",
        ),
        Invariant(
            name="other-node-healthy",
            held=result.healthy,
            detail=(
                f"node {target}: {result.received}/{result.count} echoed, lost {result.lost}, "
                f"mismatched {result.mismatched}, buffers lost {result.buffers_lost}"
            ),
        ),
        _recovered("victim-recovers", (victim,), recovery),
        _not_restarted(now, started),
    ]
    return _result("node-kill", invariants, nodes=[victim, target], recoveryMs=recovery)


def hub_restart(
    protocol: Protocol, image: str, project: str, owner: docker.ProbeOwner
) -> FaultResult:
    """Kill the ZMQ hub and start it again; nodes must reconnect on their own."""
    hub = _container(project, "hub")
    nodes = {f"node{node}": _container(project, f"node{node}") for node in DEMO_NODES}
    started = {service: _started_at(container) for service, container in nodes.items()}
    before = {node: docker.stats_with_protocol(node, protocol, image, owner) for node in DEMO_NODES}
    _signal(hub, "kill")
    _signal(hub, "start")
    recovery = _recover(DEMO_NODES, protocol, image, owner)
    after: dict[int, StatsResult] = {}
    if recovery is not None:
        after = {
            node: docker.stats_with_protocol(node, protocol, image, owner) for node in DEMO_NODES
        }
    lost = {
        node: before[node].buffers_free - after[node].buffers_free
        for node in DEMO_NODES
        if node in after
    }
    now = {service: _started_at(container) for service, container in nodes.items()}
    invariants = [
        _recovered("nodes-recover", DEMO_NODES, recovery),
        _not_restarted(now, started),
        Invariant(
            name="buffers-restored",
            held=bool(lost) and all(value <= 0 for value in lost.values()),
            detail=", ".join(f"node {node}: buffers lost {value}" for node, value in lost.items())
            or "not measured: nodes did not recover",
        ),
    ]
    return _result("hub-restart", invariants, nodes=list(DEMO_NODES), recoveryMs=recovery)


def run_scenario(scenario: str, node: int | None = None) -> FaultResult:
    state = docker.require_state()
    project = docker.state_project(state)
    image = docker.state_image(state)
    owner = docker.ProbeOwner(project)
    scenarios: dict[str, Callable[[], FaultResult]] = {
        "node-kill": lambda: node_kill(
            3 if node is None else node, state.protocol, image, project, owner
        ),
        "hub-restart": lambda: hub_restart(state.protocol, image, project, owner),
    }
    if scenario not in scenarios:
        raise ValueError(f"Scenario must be one of: {', '.join(SCENARIOS)}.")
    if scenario == "hub-restart" and node is not None:
        raise ValueError("hub-restart takes no node.")
    return scenarios[scenario]()
