#!/usr/bin/env python3
"""Run INSTALL.md examples against temporary installations and local Git history."""

from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


ROOT = Path(__file__).resolve().parents[1]
CANONICAL = ROOT / "skills" / "goal-workflow"
BASH = shutil.which("bash")


def examples(heading: str) -> list[str]:
    document = (ROOT / "INSTALL.md").read_text(encoding="utf-8")
    section = document.split(f"\n{heading}\n", 1)[1].split("\n##", 1)[0]
    return re.findall(r"```bash\n(.*?)\n```", section, re.DOTALL)


def snapshot(directory: Path) -> dict[str, bytes]:
    return {
        path.relative_to(directory).as_posix(): path.read_bytes()
        for path in directory.rglob("*")
        if path.is_file()
    }


@unittest.skipIf(sys.platform == "win32" or BASH is None, "POSIX Bash examples only")
class DocumentedCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory(prefix="goal-workflow-docs-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        home = self.root / "user home"
        codex = self.root / "codex home"
        project = self.root / "target project"
        self.tools = self.root / "current tools"
        for directory in (home, codex, project, self.tools):
            directory.mkdir()
        self.user = codex / "skills" / "goal-workflow"
        self.legacy = home / ".agents" / "skills" / "goal-workflow"
        self.project_root = project
        self.project = project / ".agents" / "skills" / "goal-workflow"
        self.env = {
            "PATH": os.environ["PATH"],
            "HOME": str(home),
            "USERPROFILE": str(home),
            "CODEX_HOME": str(codex),
            "GOAL_WORKFLOW_PROJECT": str(project),
            "GOAL_WORKFLOW_TOOLS": str(self.tools),
            "TMPDIR": str(self.root),
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_ALLOW_PROTOCOL": "file",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        shutil.copytree(CANONICAL, self.tools / "skills" / "goal-workflow")
        shutil.copytree(ROOT / "scripts", self.tools / "scripts")

    def run_example(self, command: str, *, success: bool) -> subprocess.CompletedProcess[str]:
        result = subprocess.run(
            [str(BASH), "--noprofile", "--norc", "-c", command],
            cwd=self.project_root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=20,
            check=False,
        )
        if success:
            self.assertEqual(result.returncode, 0, result.stderr)
        else:
            self.assertNotEqual(result.returncode, 0, result.stdout)
        return result

    def check_uninstall(self, identity: str | None) -> None:
        commands = {
            self.user: examples("### 卸载用户级安装"),
            self.legacy: examples("### 卸载旧用户级独立副本"),
            self.project: examples("### 卸载项目级安装"),
        }
        for dest in commands:
            shutil.copytree(CANONICAL, dest)
            skill = dest / "SKILL.md"
            if identity is None:
                skill.unlink()
            elif identity != "goal-workflow":
                original = skill.read_text(encoding="utf-8")
                amended = original.replace("name: goal-workflow", f"name: {identity}", 1)
                if identity == "body-only":
                    amended += "\n```yaml\nname: goal-workflow\n```\n"
                skill.write_text(amended, encoding="utf-8")
        valid = identity == "goal-workflow"
        for target, (preview, uninstall) in commands.items():
            with self.subTest(target=target):
                before = {path: snapshot(path) for path in commands}
                result = self.run_example(preview, success=valid)
                self.assertEqual({path: snapshot(path) for path in commands}, before)
                if valid:
                    self.assertIn(str(target), result.stdout)
                # Even if a user skips the preview, the removal step checks identity.
                self.run_example(uninstall, success=valid)
                self.assertEqual(target.exists(), not valid)
                for path in commands:
                    if path != target or not valid:
                        self.assertEqual(snapshot(path), before[path])
                if valid:
                    shutil.copytree(CANONICAL, target)

    def test_wrong_identity_preserves_installations(self) -> None:
        self.check_uninstall("unrelated-skill")

    def test_missing_identity_preserves_installations(self) -> None:
        self.check_uninstall(None)

    def test_name_in_body_is_not_identity(self) -> None:
        self.check_uninstall("body-only")

    def test_matching_identity_removes_only_the_selected_installation(self) -> None:
        self.check_uninstall("goal-workflow")

    def test_migration_keeps_unrelated_and_source_directories(self) -> None:
        (command,) = examples("## 从 0.1.x 仓库根安装迁移")
        self.legacy.mkdir(parents=True)
        (self.legacy / "SKILL.md").write_text("---\nname: unrelated\n---\n", encoding="utf-8")
        shutil.copytree(CANONICAL, self.project)
        (self.project / ".git").mkdir()
        (self.project / "user-notes").write_bytes(b"keep")
        before = [snapshot(path) for path in (self.legacy, self.project)]
        self.run_example(command, success=True)
        self.assertEqual(snapshot(self.user), snapshot(CANONICAL))
        self.assertEqual([snapshot(path) for path in (self.legacy, self.project)], before)
        self.assertTrue((self.project / ".git").is_dir())

    def test_migration_refuses_to_replace_existing_target_via_alias(self) -> None:
        (command,) = examples("## 从 0.1.x 仓库根安装迁移")
        shutil.copytree(CANONICAL, self.user)
        self.legacy.parent.parent.mkdir()
        self.legacy.parent.symlink_to(self.user.parent, target_is_directory=True)
        self.assertTrue(self.legacy.samefile(self.user))
        self.run_example(command, success=False)
        self.assertEqual(snapshot(self.user), snapshot(CANONICAL))
        self.assertTrue(self.legacy.samefile(self.user))

    @unittest.skipUnless(shutil.which("git"), "local Git history requires Git")
    def test_install_old_commit_without_using_an_old_updater(self) -> None:
        def git(*args: str) -> str:
            return subprocess.run(
                ["git", "-c", "user.name=Docs Test", "-c", "user.email=test@example.invalid", *args],
                cwd=self.tools, env=self.env, text=True, capture_output=True, check=True,
            ).stdout.strip()

        (command,) = examples("### 从本地历史安装")
        git("init")
        source = self.tools / "skills" / "goal-workflow" / "SKILL.md"
        source.write_bytes(source.read_bytes() + b"\nHistorical copy.\n")
        git("add", "skills")
        git("commit", "-m", "Old skill without scripts")
        old = git("rev-parse", "HEAD")
        shutil.copyfile(CANONICAL / "SKILL.md", source)
        git("add", "scripts", "skills")
        git("commit", "-m", "Current tools and skill")
        latest = git("rev-parse", "HEAD")
        self.env["GOAL_WORKFLOW_SHA"] = old
        self.run_example(command, success=True)
        expected = snapshot(CANONICAL)
        expected["SKILL.md"] += b"\nHistorical copy.\n"
        self.assertEqual(snapshot(self.user), expected)
        self.env["GOAL_WORKFLOW_SHA"] = "a" * 40
        self.run_example(command, success=False)
        self.assertEqual(snapshot(self.user), expected)
        self.assertEqual(git("rev-parse", "HEAD"), latest)


if __name__ == "__main__":
    unittest.main(verbosity=2)
