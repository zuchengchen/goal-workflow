#!/usr/bin/env python3
"""Regressions for updater data loss, process safety, and smoke isolation."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import ctypes
import importlib.util
from io import StringIO
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch


sys.dont_write_bytecode = True
ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "skills" / "goal-workflow"
UPDATER_PATH = ROOT / "scripts" / "update-installed-skill.py"
SPEC = importlib.util.spec_from_file_location("goal_workflow_updater", UPDATER_PATH)
if SPEC is None or SPEC.loader is None:
    raise RuntimeError("could not load updater")
UPDATER = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(UPDATER)
UNINSTALL_SPEC = importlib.util.spec_from_file_location(
    "goal_workflow_uninstaller", ROOT / "scripts" / "uninstall-installed-skill.py"
)
if UNINSTALL_SPEC is None or UNINSTALL_SPEC.loader is None:
    raise RuntimeError("could not load uninstaller")
UNINSTALLER = importlib.util.module_from_spec(UNINSTALL_SPEC)
UNINSTALL_SPEC.loader.exec_module(UNINSTALLER)


def snapshot(path: Path) -> dict[str, bytes]:
    return {
        item.relative_to(path).as_posix(): item.read_bytes()
        for item in path.rglob("*")
        if item.is_file()
    }


class UpdaterSafetyTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="goal-workflow-safety-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.destination = self.root / "codex" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, self.destination)

    def assert_installed(self) -> None:
        self.assertEqual(snapshot(self.destination), snapshot(CANONICAL))

    def track_process(self, command: list[str]) -> subprocess.Popen[str]:
        process = subprocess.Popen(
            command, cwd=self.root, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True
        )

        def cleanup() -> None:
            if process.poll() is None:
                process.kill()
            process.communicate(timeout=10)

        self.addCleanup(cleanup)
        return process

    def await_file(self, path: Path) -> None:
        deadline = time.monotonic() + 10
        while not path.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(path.exists(), f"child process did not reach {path}")

    def lock_process(self, body: str, *args: Path) -> subprocess.Popen[str]:
        code = (
            "import importlib.util, json, os, sys, time\n"
            "from pathlib import Path\n"
            "sys.dont_write_bytecode = True\n"
            "spec = importlib.util.spec_from_file_location('updater', sys.argv[1])\n"
            "updater = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(updater)\n"
            "lock = updater.UpdateLock(Path(sys.argv[2]))\n"
            + body
        )
        return self.track_process(
            [sys.executable, "-c", code, str(UPDATER_PATH), str(self.destination.parent),
             *(str(argument) for argument in args)]
        )

    def directory_link(self, link: Path, target: Path) -> None:
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            link.symlink_to(target, target_is_directory=True)
        except OSError as exc:
            if sys.platform != "win32":
                raise
            self.skipTest(f"directory symlinks are unavailable: {exc}")

    def update(self, candidates: list[Path], *options: str, source: Path = ROOT) -> str:
        # Keep deletion tests entirely inside this fixture even if the caller
        # has installations in HOME, the repository, or temporary ancestors.
        output = StringIO()
        with (
            patch.object(UPDATER, "candidate_duplicate_paths", return_value=candidates),
            redirect_stdout(output),
            redirect_stderr(output),
        ):
            result = UPDATER.main(
                ["--source-dir", str(source), "--dest", str(self.destination), *options]
            )
        self.assertEqual(result, 0, output.getvalue())
        return output.getvalue()

    def test_source_checkout_and_its_canonical_bundle_are_never_pruned(self) -> None:
        checkout = self.root / ".agents" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, checkout)
        canonical = checkout / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, canonical)
        (checkout / "uncommitted.md").write_text("local draft", encoding="utf-8")
        before = snapshot(checkout)
        output = self.update([checkout, canonical], "--prune-duplicates", source=checkout)
        self.assertIn(str(checkout), output)
        self.assertIn(str(canonical), output)
        self.assertEqual(snapshot(checkout), before)
        self.assert_installed()

    def test_parent_alias_to_source_is_preserved(self) -> None:
        checkout = self.root / "repo"
        canonical = checkout / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, canonical)
        alias = self.root / ".agents" / "skills"
        self.directory_link(alias, canonical.parent)
        output = self.update([alias / "goal-workflow"], source=checkout)
        self.assertIn("alias", output)
        self.assertEqual(snapshot(canonical), snapshot(CANONICAL))
        self.assert_installed()

    def test_explicit_target_cannot_replace_source_or_uninstall_through_parent_alias(self) -> None:
        checkout = self.root / "source"
        canonical = checkout / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, canonical)
        with redirect_stderr(StringIO()) as error:
            self.assertEqual(UPDATER.main([
                "--source-dir", str(checkout), "--dest", str(canonical), "--keep-duplicates",
            ]), 1)
        self.assertIn("overlap", error.getvalue())
        alias = self.root / ".agents" / "skills"
        self.directory_link(alias, canonical.parent)
        with redirect_stderr(StringIO()) as error:
            self.assertEqual(UNINSTALLER.main(["--dest", str(alias / canonical.name)]), 1)
        self.assertIn("alias", error.getvalue())
        self.assertEqual(snapshot(canonical), snapshot(CANONICAL))

    def test_keep_ambiguous_or_busy_candidates(self) -> None:
        duplicate = self.root / "project" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, duplicate)
        with UPDATER.UpdateLock(duplicate.parent):
            output = self.update([duplicate])
            self.assertIn("in progress", output)
            self.assertEqual(snapshot(duplicate), snapshot(CANONICAL))
        for name in ("personal.md", ".git", "agents/notes"):
            with self.subTest(name=name):
                extra = duplicate / name
                extra.write_text("user data", encoding="utf-8")
                before = snapshot(duplicate)
                self.assertIn(str(duplicate), self.update([duplicate]))
                self.assertEqual(snapshot(duplicate), before)
                extra.unlink()
        self.update([duplicate], "--prune-duplicates")
        self.assertFalse(duplicate.exists())

    def test_replaced_candidate_is_not_pruned(self) -> None:
        duplicate = self.root / "other" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, duplicate)
        install = UPDATER.install_bundle

        def refresh(source: Path, destination: Path) -> None:
            install(source, destination)
            with UPDATER.UpdateLock(duplicate.parent):
                install(source, duplicate)

        with patch.object(UPDATER, "install_bundle", side_effect=refresh):
            self.assertIn("changed during update", self.update([duplicate]))
        self.assertEqual(snapshot(duplicate), snapshot(CANONICAL))

    def test_concurrent_updates_cannot_prune_each_other(self) -> None:
        other = self.root / "other" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, other)
        paths = [self.destination, other]
        barrier = threading.Barrier(2, timeout=10)
        install = UPDATER.install_bundle

        def synchronized_install(source: Path, destination: Path) -> None:
            barrier.wait()  # Both have already inventoried their duplicates.
            install(source, destination)
            barrier.wait()  # Neither may prune before both have published.

        def update(dest: Path) -> int:
            return UPDATER.main(["--source-dir", str(ROOT), "--dest", str(dest)])

        with (
            patch.object(UPDATER, "candidate_duplicate_paths", return_value=paths),
            patch.object(UPDATER, "install_bundle", side_effect=synchronized_install),
            redirect_stdout(StringIO()),
            redirect_stderr(StringIO()) as warnings,
            ThreadPoolExecutor(max_workers=2) as pool,
        ):
            self.assertEqual(list(pool.map(update, paths)), [0, 0])
        for dest in paths:
            self.assertEqual(snapshot(dest), snapshot(CANONICAL))
            self.assertIn(f"Keeping possible duplicate {dest}:", warnings.getvalue())

    def test_empty_destination_never_uses_default_installation(self) -> None:
        scripts = ROOT / "scripts"
        commands = [
            [sys.executable, str(UPDATER_PATH), "--source-dir", str(ROOT), "--keep-duplicates"],
            [sys.executable, str(scripts / "uninstall-installed-skill.py")],
        ]
        if sys.platform != "win32":
            commands.extend([
                ["bash", str(scripts / "install-local.sh"), "--replace"],
                ["bash", str(scripts / "uninstall-local.sh")],
            ])
        env = dict(os.environ, CODEX_HOME=str(self.destination.parents[1]))
        original = self.destination.stat()
        for command in commands:
            with self.subTest(command=command):
                result = subprocess.run(
                    [*command, "--dest", ""], cwd=self.root, env=env,
                    capture_output=True, text=True, timeout=10,
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("--dest", result.stderr)
                self.assert_installed()
                self.assertTrue(os.path.samestat(original, self.destination.stat()))
                self.assertFalse(UPDATER.UpdateLock(self.destination.parent).guard_path.exists())

    def test_unknown_staging_residue_is_preserved_even_when_uninstall_fails(self) -> None:
        missing = self.root / "empty" / "skills" / "goal-workflow"
        stage = missing.parent / ".goal-workflow.install.manual"
        stage.mkdir(parents=True)
        payload = stage / "user-file"
        payload.write_text("keep", encoding="utf-8")
        for marker in (None, "wrong", stage.name):
            with self.subTest(marker=marker), redirect_stderr(StringIO()) as error:
                if marker is not None:
                    (stage / UPDATER.STAGE_MARKER).write_text(marker, encoding="utf-8")
                self.assertEqual(UNINSTALLER.main(["--dest", str(missing)]), 1)
                self.assertIn("unrecognized staging", error.getvalue())
                self.assertEqual(payload.read_text(encoding="utf-8"), "keep")

    def test_reject_empty_skill_before_replacing_installation(self) -> None:
        source = self.root / "source"
        bundle = source / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, bundle)
        md = bundle / "SKILL.md"
        header = md.read_text(encoding="utf-8").split("\n---\n")[0]
        md.write_text(header + "\n---\n  \n", encoding="utf-8")
        with self.assertRaisesRegex(UPDATER.UpdateError, "skill instructions"):
            UPDATER.install_bundle(source, self.destination)
        self.assert_installed()

    def test_default_update_removes_a_distinct_duplicate(self) -> None:
        duplicate = self.root / "project" / ".agents" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, duplicate)
        (self.destination / "stale-marker").write_text("old\n", encoding="utf-8")
        self.update([self.destination, duplicate])
        self.assertFalse(duplicate.exists())
        self.assert_installed()

    def test_keep_duplicates_preserves_the_other_installation(self) -> None:
        duplicate = self.root / "user" / ".agents" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, duplicate)
        before = snapshot(duplicate)
        self.update([self.destination, duplicate], "--keep-duplicates")
        self.assertEqual(snapshot(duplicate), before)
        self.assert_installed()

    def test_parent_directory_alias_does_not_delete_destination(self) -> None:
        alias_parent = self.root / "user" / ".agents" / "skills"
        self.directory_link(alias_parent, self.destination.parent)
        self.update([self.destination, alias_parent / "goal-workflow"])
        self.assert_installed()

    def test_leaf_symlink_is_removed_without_deleting_destination(self) -> None:
        link = self.root / "user" / ".agents" / "skills" / "goal-workflow"
        self.directory_link(link, self.destination)
        self.update([self.destination, link])
        self.assertFalse(link.is_symlink())
        self.assert_installed()

    def test_alias_is_rechecked_after_replacement(self) -> None:
        duplicate = self.root / "project" / ".agents" / "skills" / "goal-workflow"
        shutil.copytree(CANONICAL, duplicate)
        # Check symlink support before entering the updater's exception path.
        probe = self.root / "probe"
        self.directory_link(probe, self.destination.parent)
        probe.unlink()
        install = UPDATER.install_bundle

        def replace_and_retarget(source: Path, destination: Path) -> None:
            install(source, destination)
            shutil.rmtree(duplicate.parent)
            duplicate.parent.symlink_to(destination.parent, target_is_directory=True)

        with patch.object(UPDATER, "install_bundle", side_effect=replace_and_retarget):
            self.update([self.destination, duplicate])
        self.assert_installed()

    def test_partial_old_cleanup_failure_preserves_new_installation(self) -> None:
        (self.destination / "old-only-marker").write_text("old\n", encoding="utf-8")
        remove = UPDATER.remove_path
        residues: list[Path] = []

        def partial_cleanup(path: Path) -> None:
            if path.name.startswith(".goal-workflow.replace."):
                residues.append(path)
                (path / "SKILL.md").unlink()
                raise PermissionError("simulated failure during old directory cleanup")
            remove(path)

        with patch.object(UPDATER, "remove_path", side_effect=partial_cleanup):
            with self.assertRaises(UPDATER.UpdateError) as failure:
                UPDATER.install_bundle(ROOT, self.destination)
        self.assert_installed()
        self.assertIn("new installation retained", str(failure.exception))
        self.assertEqual(len(residues), 1)
        self.assertTrue(residues[0].is_dir())
        self.assertFalse((residues[0] / "SKILL.md").exists())
        self.assertEqual(list(self.destination.parent.glob(".goal-workflow.install.*")), [])

    def test_failed_replacement_restores_the_complete_previous_installation(self) -> None:
        (self.destination / "old-only-marker").write_text("old\n", encoding="utf-8")
        before = snapshot(self.destination)
        rename = UPDATER.os.rename

        def fail_commit(source: Path, destination: Path) -> None:
            if source.parent.name.startswith(".goal-workflow.install."):
                raise PermissionError("simulated commit failure")
            rename(source, destination)

        with patch.object(UPDATER.os, "rename", side_effect=fail_commit):
            with self.assertRaisesRegex(UPDATER.UpdateError, "skill replacement failed"):
                UPDATER.install_bundle(ROOT, self.destination)
        self.assertEqual(snapshot(self.destination), before)
        self.assertEqual(list(self.destination.parent.glob(".goal-workflow.replace.*")), [])
        self.assertEqual(list(self.destination.parent.glob(".goal-workflow.install.*")), [])

    def test_staging_cleanup_failure_is_reported_without_rollback(self) -> None:
        remove = UPDATER.remove_path

        def fail_staging_cleanup(path: Path) -> None:
            if path.name.startswith(".goal-workflow.install."):
                raise PermissionError("simulated staging cleanup failure")
            remove(path)

        with patch.object(UPDATER, "remove_path", side_effect=fail_staging_cleanup):
            with self.assertRaisesRegex(UPDATER.UpdateError, "could not remove staging"):
                UPDATER.install_bundle(ROOT, self.destination)
        self.assert_installed()

    def test_native_process_probe_does_not_terminate_a_live_child(self) -> None:
        child = subprocess.Popen(
            [sys.executable, "-c", "import sys; sys.stdin.read()"],
            stdin=subprocess.PIPE,
        )
        lock = UPDATER.UpdateLock(self.destination.parent)
        try:
            self.assertTrue(lock._pid_alive(child.pid))
            self.assertIsNone(child.poll())
        finally:
            child.communicate(timeout=10)
        self.assertEqual(child.returncode, 0)
        self.assertFalse(lock._pid_alive(child.pid))

    def test_windows_probe_only_observes_process_handles(self) -> None:
        lock = UPDATER.UpdateLock(self.destination.parent)
        cases = (
            (123, 258, 0, True),       # live process
            (123, 0, 0, False),       # exited process
            (123, 0xFFFFFFFF, 0, True),  # failed wait: do not evict
            (None, 0, 87, False),     # no such PID
            (None, 0, 5, True),       # access denied: do not evict
            (None, 0, 31, True),      # unknown error: do not evict
        )
        for handle, wait_status, error, expected in cases:
            with self.subTest(handle=handle, wait=wait_status, error=error):
                kernel = Mock()
                kernel.OpenProcess.return_value = handle
                kernel.WaitForSingleObject.return_value = wait_status
                with (
                    patch.object(UPDATER.sys, "platform", "win32"),
                    patch.object(ctypes, "WinDLL", return_value=kernel, create=True),
                    patch.object(ctypes, "get_last_error", return_value=error, create=True),
                    patch.object(UPDATER.os, "kill") as kill,
                ):
                    self.assertEqual(lock._pid_alive(123), expected)
                kill.assert_not_called()
                if handle:
                    kernel.WaitForSingleObject.assert_called_once_with(handle, 0)
                    kernel.CloseHandle.assert_called_once_with(handle)
                else:
                    kernel.CloseHandle.assert_not_called()

    def test_crashed_owner_lock_is_recovered_without_waiting(self) -> None:
        code = (
            "import importlib.util, os, sys\n"
            "from pathlib import Path\n"
            "sys.dont_write_bytecode = True\n"
            "spec = importlib.util.spec_from_file_location('updater', sys.argv[1])\n"
            "updater = importlib.util.module_from_spec(spec)\n"
            "spec.loader.exec_module(updater)\n"
            "with updater.UpdateLock(Path(sys.argv[2])):\n"
            "    os._exit(19)\n"
        )
        result = subprocess.run(
            [sys.executable, "-c", code, str(UPDATER_PATH), str(self.destination.parent)],
            check=False,
            timeout=10,
        )
        self.assertEqual(result.returncode, 19)
        lock = UPDATER.UpdateLock(self.destination.parent)
        self.assertTrue(lock.owner_path.is_file())
        with patch.object(UPDATER.time, "sleep", side_effect=AssertionError("waited on dead owner")):
            with lock:
                owner = json.loads(lock.owner_path.read_text(encoding="utf-8"))
                self.assertEqual(owner["pid"], os.getpid())
        self.assertFalse(lock.path.exists())
        self.assertTrue(lock.guard_path.is_file())

    def test_stale_lock_eviction_is_serialized_across_processes(self) -> None:
        lock_path = self.destination.parent / UPDATER.LOCK_NAME
        lock_path.mkdir()
        past = time.time() - UPDATER.LOCK_INIT_GRACE_SECONDS - 1
        os.utime(lock_path, (past, past))
        stale_checked = self.root / "stale-checked"
        resume_first = self.root / "resume-first"
        first_entered = self.root / "first-entered"
        release_first = self.root / "release-first"
        second_started = self.root / "second-started"
        second_entered = self.root / "second-entered"
        first = self.lock_process(
            "original = lock._is_stale\n"
            "def pause_after_check():\n"
            "    stale = original()\n"
            "    assert stale\n"
            "    Path(sys.argv[3]).touch()\n"
            "    while not Path(sys.argv[4]).exists(): time.sleep(0.01)\n"
            "    return stale\n"
            "lock._is_stale = pause_after_check\n"
            "with lock:\n"
            "    Path(sys.argv[5]).touch()\n"
            "    while not Path(sys.argv[6]).exists(): time.sleep(0.01)\n",
            stale_checked, resume_first, first_entered, release_first,
        )
        self.await_file(stale_checked)
        second = self.lock_process(
            "Path(sys.argv[3]).touch()\n"
            "with lock:\n"
            "    Path(sys.argv[4]).touch()\n",
            second_started, second_entered,
        )
        self.await_file(second_started)
        with self.assertRaises(subprocess.TimeoutExpired):
            second.communicate(timeout=0.3)
        self.assertFalse(second_entered.exists())
        resume_first.touch()
        self.await_file(first_entered)
        self.assertFalse(second_entered.exists())
        release_first.touch()
        for process in (first, second):
            stdout, stderr = process.communicate(timeout=10)
            self.assertEqual(process.returncode, 0, stdout + stderr)
        self.assertTrue(second_entered.exists())

    def test_guard_file_is_reused_after_release(self) -> None:
        with UPDATER.UpdateLock(self.destination.parent) as first:
            identity = first.guard_path.stat()
        with UPDATER.UpdateLock(self.destination.parent) as second:
            self.assertEqual(second.guard_path.stat().st_ino, identity.st_ino)
        self.assertFalse(second.path.exists())
        self.assertTrue(second.guard_path.is_file())

    def test_uninstall_partial_removal_keeps_residue_quarantined(self) -> None:
        remove = UPDATER.remove_path
        residues: list[Path] = []

        def partial_remove(path: Path) -> None:
            if path.name.startswith(".goal-workflow.uninstall."):
                residues.append(path)
                (path / "SKILL.md").unlink()
                raise PermissionError("simulated failure after removing identity")
            remove(path)

        output = StringIO()
        with (
            patch.object(UNINSTALLER, "load_updater", return_value=UPDATER),
            patch.object(UPDATER, "remove_path", side_effect=partial_remove),
            redirect_stderr(output),
        ):
            result = UNINSTALLER.main(["--dest", str(self.destination)])
        self.assertEqual(result, 1)
        self.assertFalse(self.destination.exists())
        self.assertEqual(len(residues), 1)
        self.assertTrue((residues[0] / "agents" / "openai.yaml").exists())
        self.assertIn(str(residues[0]), output.getvalue())
        self.assertIn("inspect remaining files", output.getvalue())
        self.update([self.destination])
        self.assert_installed()
        self.assertTrue(residues[0].exists())

    def test_old_live_owner_is_never_evicted(self) -> None:
        with UPDATER.UpdateLock(self.destination.parent) as holder:
            past = time.time() - 7200
            os.utime(holder.path, (past, past))
            contender = UPDATER.UpdateLock(self.destination.parent)
            self.assertFalse(contender._is_stale())
            with patch.object(UPDATER, "LOCK_TIMEOUT_SECONDS", 0):
                with self.assertRaisesRegex(UPDATER.UpdateError, "in progress"):
                    with contender:
                        self.fail("stole the active lock")
            self.assertTrue(holder.owner_path.is_file())

    def test_incomplete_owner_gets_only_an_initialization_grace(self) -> None:
        lock = UPDATER.UpdateLock(self.destination.parent)
        lock.path.mkdir()
        for content in (None, '{"pid":', '[]', '{"pid": 0, "token": "invalid"}'):
            with self.subTest(content=content):
                if content is not None:
                    lock.owner_path.write_text(content, encoding="utf-8")
                current = time.time()
                os.utime(lock.path, (current, current))
                self.assertFalse(lock._is_stale())
                past = current - UPDATER.LOCK_INIT_GRACE_SECONDS - 1
                os.utime(lock.path, (past, past))
                self.assertTrue(lock._is_stale())

    @unittest.skipIf(sys.platform == "win32", "POSIX installer requires Bash")
    def test_shell_lifecycle_waits_for_python_transaction(self) -> None:
        for script, options in (("install-local.sh", ["--replace"]), ("uninstall-local.sh", [])):
            with self.subTest(script=script):
                if not self.destination.exists():
                    shutil.copytree(CANONICAL, self.destination)
                replacement = self.destination.parent / ".goal-workflow.replace.live"
                with UPDATER.UpdateLock(self.destination.parent):
                    self.destination.rename(replacement)
                    staging = UPDATER.create_stage(self.destination.parent)
                    marker = staging / UPDATER.STAGE_MARKER
                    process = self.track_process(
                        ["bash", str(ROOT / "scripts" / script), "--dest", str(self.destination), *options]
                    )
                    with self.assertRaises(subprocess.TimeoutExpired):
                        process.communicate(timeout=0.3)
                    self.assertTrue(marker.exists())
                    self.assertTrue((replacement / "SKILL.md").exists())
                stdout, stderr = process.communicate(timeout=10)
                self.assertEqual(process.returncode, 0, stdout + stderr)
                self.assertFalse(replacement.exists())
                self.assertFalse(staging.exists())
                if script == "install-local.sh":
                    self.assert_installed()
                else:
                    self.assertFalse(self.destination.exists())

    @unittest.skipIf(sys.platform == "win32", "POSIX installer requires Bash")
    def test_shell_no_replace_checks_destination_after_recovery_under_lock(self) -> None:
        (self.destination / "old-marker").write_text("preserve me\n", encoding="utf-8")
        before = snapshot(self.destination)
        replacement = self.destination.parent / ".goal-workflow.replace.live"
        with UPDATER.UpdateLock(self.destination.parent):
            self.destination.rename(replacement)
            process = self.track_process(
                ["bash", str(ROOT / "scripts" / "install-local.sh"), "--dest", str(self.destination)]
            )
            with self.assertRaises(subprocess.TimeoutExpired):
                process.communicate(timeout=0.3)
            self.assertFalse(self.destination.exists())
        stdout, stderr = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 1, stdout + stderr)
        self.assertIn("already exists", stderr)
        self.assertEqual(snapshot(self.destination), before)

    def check_smoke_isolation(self, script: str) -> None:
        ancestor = self.root / "caller"
        checkout = ancestor / "repo"
        for directory in ("scripts", "skills"):
            shutil.copytree(ROOT / directory, checkout / directory)
        caller_user_dir = ancestor / "user"
        caller_codex_dir = ancestor / "codex"
        caller_project = ancestor / "project"
        temporary_dir = ancestor / "tmp"
        caller_project.mkdir()
        temporary_dir.mkdir()
        sentinels = [
            caller_user_dir / ".agents" / "skills" / "goal-workflow",
            caller_codex_dir / "skills" / "goal-workflow",
            checkout / ".agents" / "skills" / "goal-workflow",
            caller_project / ".agents" / "skills" / "goal-workflow",
            ancestor / ".agents" / "skills" / "goal-workflow",
        ]
        for path in sentinels:
            shutil.copytree(CANONICAL, path)
            (path / "caller-owned-marker").write_text(str(path), encoding="utf-8")
        before = [snapshot(path) for path in sentinels]
        env = dict(
            os.environ,
            HOME=str(caller_user_dir),
            USERPROFILE=str(caller_user_dir),
            CODEX_HOME=str(caller_codex_dir),
            TMPDIR=str(temporary_dir),
            TEMP=str(temporary_dir),
            TMP=str(temporary_dir),
            PYTHONDONTWRITEBYTECODE="1",
        )
        executable = "bash" if script.endswith(".sh") else sys.executable
        result = subprocess.run(
            [executable, str(checkout / "scripts" / script)],
            cwd=caller_project,
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=45,
        )
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for path, expected in zip(sentinels, before):
            self.assertEqual(snapshot(path), expected, f"smoke test changed {path}")

    def test_python_smoke_preserves_all_caller_installations(self) -> None:
        self.check_smoke_isolation("smoke-update.py")

    @unittest.skipIf(sys.platform == "win32", "POSIX smoke test requires Bash")
    def test_shell_smoke_preserves_all_caller_installations(self) -> None:
        self.check_smoke_isolation("smoke-install.sh")


if __name__ == "__main__":
    unittest.main(verbosity=2)
