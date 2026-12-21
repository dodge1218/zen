from __future__ import annotations

from contextlib import contextmanager, redirect_stdout
import io
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest

if sys.platform != "linux":
    raise unittest.SkipTest("legacy Linux integration")
from pathlib import Path

from zen.actions import execute_action
from zen.audit import recommendations, summarize_processes
from zen.audit import CleanAudit
from zen.cli import (
    build_report,
    cmd_events,
    cmd_explain,
    cmd_history,
    cmd_report,
    cmd_swap_refresh,
    explain_action,
    plan_swap_refresh,
    reap_expired_leases,
)
from zen.docker import EXPIRES_LABEL, MANAGED_LABEL, build_docker_run_command, docker_container_expired
from zen.events import (
    event_path,
    history_path,
    log_event,
    log_history,
    read_events,
    read_history,
)
from zen.history import build_pressure_snapshot, history_delta
from zen.leases import create_lease, lease_path, load_leases
from zen.models import Action, DockerContainer, MemoryInfo, ProcessInfo
from zen.policy import plan_actions
from zen.runner import (
    build_run_spec,
    cgroup_properties_for_budget,
    normalize_memory_max,
    popen_run_spec,
    prepare_cgroup,
    systemd_properties_for_budget,
)
from zen.config import Policy
from zen.util import process_identity


class SafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.old_state = os.environ.get("ZEN_STATE_DIR")
        os.environ["ZEN_STATE_DIR"] = self.tmp.name

    def tearDown(self) -> None:
        if self.old_state is None:
            os.environ.pop("ZEN_STATE_DIR", None)
        else:
            os.environ["ZEN_STATE_DIR"] = self.old_state
        self.tmp.cleanup()

    def test_non_owned_kill_action_is_blocked(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, proc)

        action = Action(kind="kill-tree", target=f"pid:{proc.pid}", reason="test", pids=[proc.pid])
        result = execute_action(action)

        self.assertIn("blocked non-owned process kill", result)
        self.assertIsNone(proc.poll())

    def test_adopted_lease_without_allow_kill_is_review_only(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, proc)
        create_lease(
            "adopted-test",
            ["sleep", "30"],
            proc.pid,
            os.getpgid(proc.pid),
            ttl_seconds=0,
            cleanup=None,
            allow_kill=False,
        )
        processes = {
            proc.pid: _process_info(proc, "sleep 30")
        }

        actions = plan_actions(processes, [], Policy())

        self.assertEqual(actions[0].kind, "review")
        self.assertEqual(actions[0].risk, "blocked")
        self.assertIn("review only", execute_action(actions[0]))
        self.assertIsNone(proc.poll())

    def test_owned_expired_lease_can_be_stopped(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, proc)
        create_lease(
            "owned-test",
            ["sleep", "30"],
            proc.pid,
            os.getpgid(proc.pid),
            ttl_seconds=0,
            cleanup=None,
            allow_kill=True,
        )
        processes = {
            proc.pid: _process_info(proc, "sleep 30")
        }

        actions = plan_actions(processes, [], Policy())
        self.assertEqual(actions[0].kind, "kill-tree")
        self.assertTrue(actions[0].meta["owned_by_zen"])

        result = execute_action(actions[0])
        self.assertIn("stopped", result)
        _wait_exited(proc)

    def test_reaper_stops_only_expired_owned_leases(self) -> None:
        owned = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        observe_only = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, owned)
        self.addCleanup(_terminate, observe_only)
        create_lease(
            "owned-test",
            ["sleep", "30"],
            owned.pid,
            os.getpgid(owned.pid),
            ttl_seconds=0,
            cleanup=None,
            allow_kill=True,
        )
        create_lease(
            "observe-test",
            ["sleep", "30"],
            observe_only.pid,
            os.getpgid(observe_only.pid),
            ttl_seconds=0,
            cleanup=None,
            allow_kill=False,
        )

        results = reap_expired_leases(Policy())

        self.assertTrue(any("stopped lease:" in result for result in results))
        self.assertTrue(any("review only: lease:" in result for result in results))
        _wait_exited(owned)
        self.assertIsNone(observe_only.poll())

    def test_owned_kill_with_forged_identity_is_blocked(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, proc)

        identity = process_identity(proc.pid)
        identity["start_time_ticks"] = -1
        action = Action(
            kind="kill-tree",
            target=f"pid:{proc.pid}",
            reason="test",
            pids=[proc.pid],
            meta={"owned_by_zen": True, "pgid": os.getpgid(proc.pid), "identity": identity},
        )

        result = execute_action(action)

        self.assertIn("blocked stale process identity", result)
        self.assertIsNone(proc.poll())

    def test_expired_lease_with_stale_identity_is_review_only(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, proc)
        lease = create_lease(
            "owned-test",
            ["sleep", "30"],
            proc.pid,
            os.getpgid(proc.pid),
            ttl_seconds=0,
            cleanup=None,
            allow_kill=True,
        )
        lease.identity["start_time_ticks"] = -1
        from zen.leases import save_leases

        save_leases([lease])

        actions = plan_actions({proc.pid: _process_info(proc, "sleep 30")}, [], Policy())

        self.assertEqual(actions[0].kind, "review")
        self.assertEqual(actions[0].risk, "blocked")
        self.assertIn("stale or unverifiable", actions[0].reason)

    def test_lease_budget_metadata_is_persisted(self) -> None:
        proc = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(30)"], start_new_session=True)
        self.addCleanup(_terminate, proc)

        create_lease(
            "budget-test",
            ["sleep", "30"],
            proc.pid,
            os.getpgid(proc.pid),
            ttl_seconds=60,
            cleanup=None,
            allow_kill=True,
            budget={"mem": "2g", "cpu": 1.5, "pids": 12},
        )

        lease = load_leases()[0]

        self.assertEqual(lease.budget["mem"], "2g")
        self.assertEqual(lease.budget["cpu"], 1.5)
        self.assertEqual(lease.budget["pids"], 12)

    def test_lease_creation_writes_event(self) -> None:
        create_lease(
            "event-test",
            ["sleep", "30"],
            os.getpid(),
            os.getpgid(os.getpid()),
            ttl_seconds=60,
            cleanup=None,
            allow_kill=False,
        )

        events = read_events()

        self.assertEqual(events[-1]["kind"], "lease_created")
        self.assertEqual(events[-1]["klass"], "event-test")

    def test_events_reader_skips_bad_lines_and_limits(self) -> None:
        path = event_path()
        path.write_text('{"kind":"first","ts":1}\nnot-json\n{"kind":"second","ts":2}\n')

        events = read_events(limit=2)

        self.assertEqual([event["kind"] for event in events], ["second"])
        self.assertEqual(read_events(limit=0), [])

    def test_event_log_rotates_before_append(self) -> None:
        path = event_path()
        path.write_text('{"kind":"old","ts":1}\n' * 10)

        log_event("new", max_bytes=10, keep=2)

        self.assertEqual(read_events()[-1]["kind"], "new")
        self.assertTrue(path.with_name("events.jsonl.1").exists())
        self.assertIn('"kind":"old"', path.with_name("events.jsonl.1").read_text())

    def test_event_log_rotation_respects_keep_count(self) -> None:
        path = event_path()
        path.write_text("a" * 20)
        log_event("first", max_bytes=10, keep=2)
        path.write_text("b" * 20)
        log_event("second", max_bytes=10, keep=2)
        path.write_text("c" * 20)
        log_event("third", max_bytes=10, keep=2)

        self.assertTrue(path.with_name("events.jsonl.1").exists())
        self.assertTrue(path.with_name("events.jsonl.2").exists())
        self.assertFalse(path.with_name("events.jsonl.3").exists())

    def test_cmd_events_json_output(self) -> None:
        log_event("unit_test", value=1)

        with _capture_stdout() as captured:
            result = cmd_events(limit=10, json_output=True)

        self.assertEqual(result, 0)
        self.assertIn('"kind": "unit_test"', captured.getvalue())

    def test_history_log_reads_and_rotates(self) -> None:
        path = history_path()
        path.write_text('{"kind":"old","ts":1}\n' * 10)

        log_history({"kind": "new", "ts": 2}, max_bytes=10, keep=2)

        self.assertEqual(read_history()[-1]["kind"], "new")
        self.assertTrue(path.with_name("history.jsonl.1").exists())

    def test_pressure_snapshot_and_delta_shape(self) -> None:
        memory = MemoryInfo(
            mem_total_kb=10_000,
            mem_available_kb=4_000,
            swap_total_kb=3_000,
            swap_free_kb=2_000,
        )
        buckets = summarize_processes(
            [
                ProcessInfo(
                    pid=1,
                    ppid=0,
                    pgid=1,
                    sid=1,
                    name="python",
                    state="S",
                    rss_kb=100,
                    swap_kb=50,
                    cpu_pct=2.5,
                    cmdline="python worker.py",
                    tags={"agent"},
                )
            ]
        )

        first = build_pressure_snapshot("green", memory, (1, 2, 3), buckets, [])
        second = build_pressure_snapshot("yellow", memory, (1, 2, 3), buckets, [])
        second["memory"]["swap_used_kb"] += 100
        second["ts"] = first["ts"] + 5

        delta = history_delta(first, second)

        self.assertEqual(first["schema_version"], 1)
        self.assertEqual(first["workloads"][0]["name"], "agents")
        self.assertEqual(delta["seconds"], 5)
        self.assertEqual(delta["swap_used_kb"], 100)

    def test_cmd_history_record_json_output(self) -> None:
        with _capture_stdout() as captured:
            result = cmd_history(Policy(), record=True, limit=1, json_output=True)

        self.assertEqual(result, 0)
        self.assertIn('"snapshots"', captured.getvalue())
        self.assertEqual(len(read_history()), 1)

    def test_report_is_redacted_by_default(self) -> None:
        create_lease(
            "report-test",
            ["secret-command"],
            os.getpid(),
            os.getpgid(os.getpid()),
            ttl_seconds=60,
            cleanup=None,
            cwd="/secret/cwd",
            allow_kill=False,
        )
        log_event("report_event", secret="value")

        report = build_report(Policy(), history_limit=0, event_limit=1, redact=True)

        self.assertEqual(report["schema_version"], 1)
        self.assertEqual(report["host"]["hostname"], "<redacted>")
        self.assertEqual(report["leases"][0]["command"], "<redacted>")
        self.assertIsNone(report["leases"][0]["cwd"])
        self.assertIn("audit", report)
        self.assertEqual(report["events"][-1]["kind"], "report_event")

    def test_cmd_report_json_output(self) -> None:
        with _capture_stdout() as captured:
            result = cmd_report(Policy(), history_limit=0, event_limit=0, verbose=False)

        self.assertEqual(result, 0)
        self.assertIn('"zen_version"', captured.getvalue())

    def test_concurrent_lease_creates_do_not_clobber_state(self) -> None:
        def create(index: int) -> None:
            create_lease(
                f"concurrent-{index}",
                ["sleep", "30"],
                os.getpid(),
                os.getpgid(os.getpid()),
                ttl_seconds=60,
                cleanup=None,
                allow_kill=False,
            )

        threads = [threading.Thread(target=create, args=(index,)) for index in range(12)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        self.assertEqual(len(load_leases()), 12)

    def test_corrupt_lease_file_is_quarantined(self) -> None:
        path = lease_path()
        path.write_text("{not valid json")

        leases = load_leases()

        self.assertEqual(leases, [])
        self.assertFalse(path.exists())
        corrupt_files = list(Path(self.tmp.name).glob("leases.json.corrupt-*"))
        self.assertEqual(len(corrupt_files), 1)
        self.assertEqual(corrupt_files[0].read_text(), "{not valid json")
        self.assertEqual(read_events()[-1]["kind"], "lease_store_corrupt")

    def test_create_lease_after_corruption_preserves_new_state(self) -> None:
        path = lease_path()
        path.write_text("{not valid json")

        create_lease(
            "after-corrupt",
            ["sleep", "30"],
            os.getpid(),
            os.getpgid(os.getpid()),
            ttl_seconds=60,
            cleanup=None,
            allow_kill=False,
        )

        self.assertEqual(len(load_leases()), 1)
        self.assertEqual(len(list(Path(self.tmp.name).glob("leases.json.corrupt-*"))), 1)

    def test_budget_properties_are_normalized_for_systemd(self) -> None:
        props = systemd_properties_for_budget({"mem": "1.5g", "cpu": 1.25, "pids": 12})

        self.assertEqual(props["MemoryMax"], str(int(1.5 * 1024**3)))
        self.assertEqual(props["CPUQuota"], "125%")
        self.assertEqual(props["TasksMax"], "12")

    def test_budget_properties_are_normalized_for_cgroup_v2(self) -> None:
        props = cgroup_properties_for_budget({"mem": "1.5g", "cpu": 1.25, "pids": 12})

        self.assertEqual(props["memory.max"], str(int(1.5 * 1024**3)))
        self.assertEqual(props["cpu.max"], "125000 100000")
        self.assertEqual(props["pids.max"], "12")

    def test_invalid_budget_values_are_rejected(self) -> None:
        with self.assertRaises(ValueError):
            normalize_memory_max("0g")
        with self.assertRaises(ValueError):
            systemd_properties_for_budget({"cpu": 0})
        with self.assertRaises(ValueError):
            systemd_properties_for_budget({"pids": -1})

    def test_budgeted_run_falls_back_when_systemd_disabled(self) -> None:
        old_value = os.environ.get("ZEN_DISABLE_SYSTEMD")
        old_cgroup = os.environ.get("ZEN_DISABLE_CGROUP")
        os.environ["ZEN_DISABLE_SYSTEMD"] = "1"
        os.environ["ZEN_DISABLE_CGROUP"] = "1"
        try:
            spec = build_run_spec(["echo", "ok"], {"mem": "64m"})
        finally:
            if old_value is None:
                os.environ.pop("ZEN_DISABLE_SYSTEMD", None)
            else:
                os.environ["ZEN_DISABLE_SYSTEMD"] = old_value
            if old_cgroup is None:
                os.environ.pop("ZEN_DISABLE_CGROUP", None)
            else:
                os.environ["ZEN_DISABLE_CGROUP"] = old_cgroup

        self.assertEqual(spec.command, ["echo", "ok"])
        self.assertEqual(spec.runtime["backend"], "subprocess")
        self.assertFalse(spec.runtime["budgets_enforced"])

    def test_budgeted_run_uses_cgroup_when_systemd_disabled(self) -> None:
        root = Path(self.tmp.name) / "cgroup"
        root.mkdir()
        (root / "cgroup.controllers").write_text("memory cpu pids\n")
        old_systemd = os.environ.get("ZEN_DISABLE_SYSTEMD")
        old_root = os.environ.get("ZEN_CGROUP_ROOT")
        os.environ["ZEN_DISABLE_SYSTEMD"] = "1"
        os.environ["ZEN_CGROUP_ROOT"] = str(root)
        try:
            spec = build_run_spec([sys.executable, "-c", "pass"], {"mem": "64m", "cpu": 0.5, "pids": 4})
            proc = popen_run_spec(spec)
            self.assertEqual(proc.wait(timeout=5), 0)
        finally:
            if old_systemd is None:
                os.environ.pop("ZEN_DISABLE_SYSTEMD", None)
            else:
                os.environ["ZEN_DISABLE_SYSTEMD"] = old_systemd
            if old_root is None:
                os.environ.pop("ZEN_CGROUP_ROOT", None)
            else:
                os.environ["ZEN_CGROUP_ROOT"] = old_root

        self.assertEqual(spec.runtime["backend"], "cgroup-v2")
        self.assertTrue(spec.runtime["limits_requested"])
        self.assertFalse(spec.runtime["budgets_enforced"])
        cgroup_path = Path(str(spec.runtime["cgroup_path"]))
        self.assertEqual((cgroup_path / "memory.max").read_text().strip(), str(64 * 1024**2))
        self.assertEqual((cgroup_path / "cpu.max").read_text().strip(), "50000 100000")
        self.assertEqual((cgroup_path / "pids.max").read_text().strip(), "4")
        self.assertIn(str(proc.pid), (cgroup_path / "cgroup.procs").read_text())

    def test_prepare_cgroup_reports_unavailable_controller_root(self) -> None:
        path, reason = prepare_cgroup({"memory.max": "1"}, root=Path(self.tmp.name) / "missing")

        self.assertIsNone(path)
        self.assertIn("controllers unavailable", reason)

    def test_budgeted_run_uses_systemd_when_available(self) -> None:
        spec = build_run_spec(["echo", "ok"], {"mem": "64m", "cpu": 0.5, "pids": 4}, cwd="/tmp")

        if spec.runtime["backend"] == "subprocess":
            self.assertFalse(spec.runtime["budgets_enforced"])
            return
        self.assertEqual(spec.command[0], "systemd-run")
        self.assertIn("--scope", spec.command)
        self.assertIn("--working-directory", spec.command)
        self.assertTrue(spec.runtime["limits_requested"])
        self.assertFalse(spec.runtime["budgets_enforced"])
        self.assertEqual(spec.runtime["properties"]["MemoryMax"], str(64 * 1024**2))

    def test_docker_stop_blocked_without_allow_docker(self) -> None:
        action = Action(
            kind="docker-stop",
            target="fake-container",
            reason="test",
            command=["sh", "-c", f"touch {Path(self.tmp.name) / 'docker-ran'}"],
            meta={"owned_by_zen": True},
        )

        result = execute_action(action, allow_docker=False)

        self.assertIn("blocked docker stop", result)
        self.assertFalse((Path(self.tmp.name) / "docker-ran").exists())

    def test_non_owned_docker_stop_blocked_even_with_allow_docker(self) -> None:
        action = Action(
            kind="docker-stop",
            target="fake-container",
            reason="test",
            command=["sh", "-c", f"touch {Path(self.tmp.name) / 'docker-ran'}"],
        )

        result = execute_action(action, allow_docker=True)

        self.assertIn("blocked non-owned docker stop", result)
        self.assertFalse((Path(self.tmp.name) / "docker-ran").exists())

    def test_expired_zen_owned_container_can_plan_docker_stop(self) -> None:
        container = DockerContainer(
            container_id="abc123",
            name="zen-owned",
            image="busybox:latest",
            status="Up",
            labels={MANAGED_LABEL: "true", EXPIRES_LABEL: "1"},
        )

        actions = plan_actions({}, [container], Policy())

        self.assertEqual(actions[0].kind, "review")
        container.container_id = "a"*64
        _, container.labels = build_docker_run_command("busybox", [], ttl_seconds=10, now=100)
        actions = plan_actions({}, [container], Policy())
        self.assertEqual(actions[0].kind, "docker-stop")
        self.assertTrue(actions[0].meta["owned_by_zen"])
        self.assertEqual(actions[0].command, ["docker", "stop", "a"*64])

    def test_unexpired_zen_owned_container_is_not_stopped(self) -> None:
        container = DockerContainer(
            container_id="abc123",
            name="zen-owned",
            image="busybox:latest",
            status="Up",
            labels={MANAGED_LABEL: "true", EXPIRES_LABEL: str(time.time() + 3600)},
        )

        actions = plan_actions({}, [container], Policy())

        self.assertEqual(actions, [])

    def test_zen_owned_container_without_expiry_is_review_only(self) -> None:
        container = DockerContainer(
            container_id="abc123",
            name="zen-owned",
            image="busybox:latest",
            status="Up",
            labels={MANAGED_LABEL: "true"},
        )

        actions = plan_actions({}, [container], Policy())

        self.assertEqual(actions[0].kind, "review")
        self.assertEqual(actions[0].risk, "blocked")

    def test_disposable_container_heuristic_is_review_only(self) -> None:
        container = DockerContainer(
            container_id="abc123",
            name="not-owned",
            image="kindest/node:v1.35.0",
            status="Up",
        )

        actions = plan_actions({}, [container], Policy(), tier="aggressive")

        self.assertEqual(actions[0].kind, "review")
        self.assertEqual(actions[0].risk, "review")

    def test_docker_run_command_adds_zen_ttl_labels(self) -> None:
        command, labels = build_docker_run_command(
            "busybox:latest",
            ["sleep", "30"],
            ttl_seconds=60,
            name="zen-test",
            mem="128m",
            cpu=0.5,
            pids=32,
            now=100,
        )

        self.assertEqual(command[:5], ["docker", "run", "-d", "--name", "zen-test"])
        self.assertIn("--memory", command)
        self.assertIn("128m", command)
        self.assertIn("--cpus", command)
        self.assertIn("0.5", command)
        self.assertIn("--pids-limit", command)
        self.assertIn("32", command)
        self.assertIn("--label", command)
        self.assertEqual(labels[MANAGED_LABEL], "true")
        self.assertEqual(labels[EXPIRES_LABEL], "160")
        self.assertFalse(docker_container_expired(labels, now=159))
        self.assertTrue(docker_container_expired(labels, now=160))

    def test_docker_run_rejects_invalid_resource_limits(self) -> None:
        with self.assertRaises(ValueError):
            build_docker_run_command("busybox:latest", [], ttl_seconds=60, mem="0g")
        with self.assertRaises(ValueError):
            build_docker_run_command("busybox:latest", [], ttl_seconds=60, cpu=0)
        with self.assertRaises(ValueError):
            build_docker_run_command("busybox:latest", [], ttl_seconds=60, pids=-1)

    def test_ephemeral_heuristic_is_review_only(self) -> None:
        proc = ProcessInfo(
            pid=123,
            ppid=1,
            pgid=123,
            sid=123,
            name="node",
            state="S",
            rss_kb=0,
            swap_kb=0,
            cpu_pct=1,
            cmdline="pnpm -r build",
            tags={"ephemeral"},
        )

        actions = plan_actions({123: proc}, [], Policy())

        self.assertEqual(actions[0].kind, "review")
        self.assertEqual(actions[0].risk, "review")

    def test_process_summary_groups_agents_and_browsers(self) -> None:
        processes = [
            ProcessInfo(
                pid=1,
                ppid=0,
                pgid=1,
                sid=1,
                name="codex",
                state="S",
                rss_kb=1000,
                swap_kb=10,
                cpu_pct=4,
                cmdline="codex --yolo",
                tags={"agent"},
            ),
            ProcessInfo(
                pid=2,
                ppid=0,
                pgid=2,
                sid=2,
                name="brave",
                state="S",
                rss_kb=2000,
                swap_kb=20,
                cpu_pct=3,
                cmdline="brave",
                tags={"protect"},
            ),
        ]

        by_name = {bucket.name: bucket for bucket in summarize_processes(processes)}

        self.assertEqual(by_name["agents"].count, 1)
        self.assertEqual(by_name["browsers"].count, 1)
        self.assertEqual(by_name["agents"].cpu_pct, 4)

    def test_process_summary_groups_build_and_kernel(self) -> None:
        processes = [
            ProcessInfo(
                pid=1,
                ppid=0,
                pgid=1,
                sid=1,
                name="tectonic",
                state="S",
                rss_kb=1000,
                swap_kb=0,
                cpu_pct=5,
                cmdline="tectonic -X compile paper.tex",
            ),
            ProcessInfo(
                pid=2,
                ppid=0,
                pgid=2,
                sid=2,
                name="kswapd0",
                state="S",
                rss_kb=0,
                swap_kb=0,
                cpu_pct=7,
                cmdline="kswapd0",
            ),
        ]

        by_name = {bucket.name: bucket for bucket in summarize_processes(processes)}

        self.assertEqual(by_name["build/tools"].count, 1)
        self.assertEqual(by_name["kernel/system"].count, 1)

    def test_recommendations_preserve_browser_protection_and_docker_gate(self) -> None:
        buckets = summarize_processes(
            [
                ProcessInfo(
                    pid=1,
                    ppid=0,
                    pgid=1,
                    sid=1,
                    name="brave",
                    state="S",
                    rss_kb=3 * 1024 * 1024,
                    swap_kb=0,
                    cpu_pct=1,
                    cmdline="brave",
                    tags={"protect"},
                )
            ]
        )
        actions = [
            Action(
                kind="docker-stop",
                target="kind",
                reason="test",
                command=["docker", "stop", "kind"],
            )
        ]
        memory = MemoryInfo(mem_total_kb=10 * 1024 * 1024, mem_available_kb=2 * 1024 * 1024, swap_total_kb=10_000, swap_free_kb=1_000)

        messages = [item.message for item in recommendations(memory, buckets, actions, [])]

        self.assertTrue(any("Browsers are large but protected" in message for message in messages))
        self.assertTrue(any("--allow-docker" in message for message in messages))

    def test_explain_action_marks_review_as_review_only(self) -> None:
        action = Action(kind="review", target="pid:123", reason="possible ephemeral workload", risk="review")

        explanation = explain_action(action)

        self.assertEqual(explanation["status"], "review")
        self.assertFalse(explanation["gates"][0]["pass"])
        self.assertIn("never executed", explanation["gates"][0]["detail"])

    def test_explain_action_requires_docker_allow_flag(self) -> None:
        action = Action(
            kind="docker-stop",
            target="zen-owned",
            reason="expired Zen-owned container",
            risk="safe",
            meta={"owned_by_zen": True},
        )

        self.assertEqual(explain_action(action, allow_docker=True)["status"], "blocked")
        _, labels = build_docker_run_command("busybox", [], ttl_seconds=10, now=100)
        action.meta.update(container_id="a"*64, labels=labels)
        blocked = explain_action(action, allow_docker=False)
        executable = explain_action(action, allow_docker=True)

        self.assertEqual(blocked["status"], "blocked")
        self.assertEqual(executable["status"], "executable")

    def test_explain_action_requires_owned_process_identity(self) -> None:
        blocked = Action(
            kind="kill-tree",
            target="lease:abc",
            reason="expired lease",
            risk="safe",
            meta={"owned_by_zen": True},
        )
        executable = Action(
            kind="kill-tree",
            target="lease:def",
            reason="expired lease",
            risk="safe",
            meta={"owned_by_zen": True, "identity": {"uid": 1}},
        )

        self.assertEqual(explain_action(blocked)["status"], "blocked")
        self.assertEqual(explain_action(executable)["status"], "executable")

    def test_cmd_explain_json_output(self) -> None:
        with _capture_stdout() as captured:
            result = cmd_explain(Policy(), tier="normal", allow_docker=False, json_output=True)

        self.assertEqual(result, 0)
        self.assertIn('"actions"', captured.getvalue())

    def test_swap_refresh_blocks_when_ram_headroom_is_low(self) -> None:
        memory = MemoryInfo(
            mem_total_kb=16 * 1024 * 1024,
            mem_available_kb=2 * 1024 * 1024,
            swap_total_kb=8 * 1024 * 1024,
            swap_free_kb=5 * 1024 * 1024,
        )

        plan = plan_swap_refresh(memory, min_headroom_gb=1.0)

        self.assertEqual(plan["status"], "blocked")
        self.assertFalse(plan["executable"])

    def test_swap_refresh_ready_when_ram_headroom_is_sufficient(self) -> None:
        memory = MemoryInfo(
            mem_total_kb=16 * 1024 * 1024,
            mem_available_kb=8 * 1024 * 1024,
            swap_total_kb=8 * 1024 * 1024,
            swap_free_kb=5 * 1024 * 1024,
        )

        plan = plan_swap_refresh(memory, min_headroom_gb=1.0)

        self.assertEqual(plan["status"], "ready")
        self.assertTrue(plan["executable"])
        self.assertEqual(plan["commands"][0], ["sudo", "-n", "swapoff", "-a"])

    def test_cmd_swap_refresh_json_is_read_only(self) -> None:
        with _capture_stdout() as captured:
            result = cmd_swap_refresh(execute=False, min_headroom_gb=2.0, json_output=True)

        self.assertEqual(result, 0)
        self.assertIn('"commands"', captured.getvalue())

    def test_clean_audit_json_shape(self) -> None:
        memory = MemoryInfo(mem_total_kb=10, mem_available_kb=5, swap_total_kb=10, swap_free_kb=9)
        audit = CleanAudit(
            pressure="green",
            load=(1.0, 2.0, 3.0),
            memory=memory,
            buckets=[],
            recommendations=[],
            top_cpu=[],
            top_memory=[],
            actions=[],
            containers=[],
        )

        data = audit.to_dict()

        self.assertEqual(data["schema_version"], 1)
        self.assertEqual(data["pressure"], "green")
        self.assertEqual(data["load"]["1m"], 1.0)
        self.assertEqual(data["memory"]["swap_used_kb"], 1)
        self.assertIn("actions", data)


def _terminate(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGTERM)
    except ProcessLookupError:
        return
    _wait_exited(proc)


def _wait_exited(proc: subprocess.Popen) -> None:
    deadline = time.time() + 5
    while time.time() < deadline:
        if proc.poll() is not None:
            return
        time.sleep(0.05)
    try:
        os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except ProcessLookupError:
        pass
    proc.wait(timeout=5)


def _process_info(proc: subprocess.Popen, cmdline: str) -> ProcessInfo:
    identity = process_identity(proc.pid)
    return ProcessInfo(
        pid=proc.pid,
        ppid=os.getpid(),
        pgid=os.getpgid(proc.pid),
        sid=os.getsid(proc.pid),
        uid=identity.get("uid"),
        start_time_ticks=identity.get("start_time_ticks"),
        name="sleep",
        state="S",
        rss_kb=0,
        swap_kb=0,
        cpu_pct=0,
        cmdline=cmdline,
    )


@contextmanager
def _capture_stdout():
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        yield buffer


if __name__ == "__main__":
    unittest.main()
