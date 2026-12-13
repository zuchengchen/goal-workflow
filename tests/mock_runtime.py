#!/usr/bin/env python3
"""Exercise combined approval, verified saving, and the subagent contract."""

from __future__ import annotations

from dataclasses import dataclass
import unittest
from unittest.mock import patch


@dataclass(frozen=True)
class ToolSchema:
    dispatch: bool = True
    join: bool = True
    models: tuple[str, ...] = ("model.test",)
    reasoning: tuple[str, ...] = ("low", "medium", "high")
    total_slots: int = 4
    occupied_slots: int = 1  # Includes the parent and any unrelated agents.
    create: bool = True
    create_budget: bool = True
    handoff_budget: bool = False


class MockRuntime:
    def __init__(self, schema: ToolSchema = ToolSchema()) -> None:
        self.schema = schema
        self.events: list[tuple[str, object]] = []
        self._next_handle = 1
        self.statuses: dict[str, str] = {}
        self.active_handles: set[str] = set()
        self.files: dict[str, bytes] = {}
        self.fail_write = False
        self.fail_read = False
        self.readback_override: bytes | None = None
        self.fail_activation = False
        self.goal_status: str | None = None

    def inspect(self) -> ToolSchema:
        self.events.append(("inspect_subagent_capability", self.schema))
        return self.schema

    def dispatch(
        self, tasks: list[str], model: str | None, reasoning: str | None
    ) -> list[str]:
        if not self.schema.dispatch:
            raise RuntimeError("dispatch is not available")
        if len(tasks) > self.available_slots():
            raise RuntimeError("runtime capacity reached")
        if (
            model is not None and model not in self.schema.models
        ) or (
            reasoning is not None and reasoning not in self.schema.reasoning
        ):
            raise RuntimeError("selected subagent override was not accepted")
        handles = []
        for task in tasks:
            handle = f"child-{self._next_handle}"
            self._next_handle += 1
            handles.append(handle)
            self.statuses.setdefault(handle, "completed")
            self.active_handles.add(handle)
            self.events.append(("dispatch_subagent", (handle, task, model, reasoning)))
        return handles

    def available_slots(self) -> int:
        return max(0, self.schema.total_slots - self.schema.occupied_slots - len(self.active_handles))

    def join(self, handles: list[str]) -> dict[str, str]:
        if not self.schema.join:
            raise RuntimeError("join is not available")
        self.events.append(("join_subagents", tuple(handles)))
        return {handle: self.statuses.get(handle, "pending") for handle in handles}

    def release(self, handles: list[str]) -> None:
        self.events.append(("release_subagents", tuple(handles)))
        self.active_handles.difference_update(handles)

    def write_goal(self, path: str, content: bytes) -> None:
        if path in self.files:
            raise FileExistsError(path)
        self.events.append(("write_goal_file", path))
        if self.fail_write:
            raise OSError("simulated write failure")
        self.files[path] = content

    def read_goal(self, path: str) -> bytes:
        self.events.append(("read_goal_file", path))
        if self.fail_read:
            raise OSError("simulated readback failure")
        if path not in self.files:
            raise FileNotFoundError(path)
        return self.files[path] if self.readback_override is None else self.readback_override

    def activate(self, token_budget: int | None) -> None:
        self.events.append(("create_goal", token_budget))
        if self.fail_activation:
            raise RuntimeError("simulated activation failure")


class GoalProtocol:
    def __init__(self, runtime: MockRuntime) -> None:
        self.runtime = runtime
        self.enabled = False
        self.model: str | None = None
        self.reasoning: str | None = None
        self.max_agents: int | None = None
        self.state = "discovering"
        self.draft: tuple[str, bytes] | None = None
        self.approved_draft: tuple[str, bytes] | None = None
        self.execution_intent: str | None = None
        self.launch_authorized = False
        self.published = False
        self.token_budget: int | None = None

    def slot_available(self) -> bool:
        # This host permits creating only with no goal or a completed goal.
        status = self.runtime.goal_status
        self.runtime.events.append(("check_active_goal", status))
        if status in (None, "complete"):
            return True
        self.runtime.events.append(("present_goal_conflict_choices", status))
        return False

    def investigate(
        self, enabled: bool = True, model: str | None = None, reasoning: str | None = None,
        max_agents: int | None = None,
    ) -> None:
        if not self.slot_available():
            return
        schema = self.runtime.inspect()
        self.enabled = enabled
        if not enabled:
            self.runtime.events.append(("configure_subagents", {"enabled": False}))
            return
        if not schema.dispatch or not schema.join:
            self.enabled = False
            self.runtime.events.append(("serial_fallback", "parallel execution is not supported"))
            return
        if (model is not None and model not in schema.models) or (
            reasoning is not None and reasoning not in schema.reasoning
        ):
            raise RuntimeError("selected subagent option is not supported")
        self.model = model
        self.reasoning = reasoning
        if max_agents is not None and max_agents < 1:
            raise ValueError("a concurrency cap must be positive")
        self.max_agents = max_agents
        options: dict[str, object] = {
            "enabled": True, "parallelism": "max_available", "model": model or "inherit",
            "reasoning_effort": reasoning or "inherit",
        }
        if max_agents is not None:
            options["max_agents"] = max_agents
        self.runtime.events.append(("configure_subagents", options))

    def show_draft(self, path: str, content: bytes, *, token_budget: int | None = None) -> None:
        if token_budget is not None:
            content += f"\n### Goal Tool Options\n\ntoken_budget: {token_budget}\n".encode()
        proposed = (path, content)
        if proposed != self.draft or token_budget != self.token_budget:
            self.invalidate_approval()
        self.draft = proposed
        self.token_budget = token_budget
        self.runtime.events.append(("show_draft", proposed))

    def invalidate_approval(self) -> None:
        self.approved_draft = None
        self.execution_intent = None
        self.launch_authorized = False
        self.published = False
        self.state = "drafted"

    def approve_draft(self, choice: str) -> None:
        if self.state != "drafted":
            raise RuntimeError("approval requires a displayed draft")
        self.runtime.events.append(("save_start_approval", choice))
        if choice.lower() == "n":
            return
        if choice.lower() not in {"1", "y", "2"}:
            raise ValueError("unknown save/start choice")
        self.execution_intent = "save_only" if choice == "2" else "save_and_start"
        self.launch_authorized = self.execution_intent == "save_and_start"
        self.approved_draft = self.draft
        self.state = "draft_approved"
        action = "approve_save_and_start" if self.launch_authorized else "approve_save"
        self.runtime.events.append((action, self.approved_draft))

    def verify_saved_file(self) -> None:
        if self.approved_draft is None or self.approved_draft != self.draft:
            raise RuntimeError("the displayed content and path are not approved")
        path, content = self.approved_draft
        if self.runtime.read_goal(path) != content:
            if self.state in {"saved", "start_approved"}:
                self.invalidate_approval()
            raise RuntimeError("saved content does not match the approved draft")
        self.runtime.events.append(("verify_saved_file", path))

    def save_and_maybe_start(self, tasks: list[str]) -> bool:
        if self.state != "draft_approved" or self.approved_draft != self.draft:
            raise RuntimeError("saving requires approval for the current draft")
        if self.approved_draft is None:
            raise RuntimeError("no approved draft")
        path, content = self.approved_draft
        retry_read = self.published
        if retry_read:
            self.runtime.events.append(("recheck_retry_path", path))
        else:
            self.runtime.events.append(("recheck_path", path))
            try:
                self.runtime.write_goal(path, content)
            except OSError:
                self.runtime.events.append(("report_save_failure", path))
                raise
            self.published = True
        try:
            self.verify_saved_file()
        except (OSError, RuntimeError) as error:
            self.runtime.events.append(("report_readback_failure", path))
            if retry_read and isinstance(error, (FileNotFoundError, RuntimeError)):
                self.runtime.events.append(("prompt_path_collision", path))
            raise
        self.state = "saved"
        if not self.launch_authorized:
            return False
        return self.start(tasks)

    def request_start_later(self, tasks: list[str]) -> bool:
        if self.state != "saved" or self.execution_intent != "save_only":
            raise RuntimeError("a later launch request requires an unchanged saved goal")
        self.runtime.events.append(("approve_start", self.approved_draft))
        self.launch_authorized = True
        return self.start(tasks)

    def start(self, tasks: list[str]) -> bool:
        if self.state not in {"saved", "start_approved"} or not self.launch_authorized:
            raise RuntimeError("activation requires launch permission and a verified save")
        self.verify_saved_file()
        self.state = "start_approved"
        self.runtime.events.append(("start_approved", True))
        if not self.slot_available():
            return False
        schema = self.runtime.schema
        budget_supported = schema.create_budget if schema.create else schema.handoff_budget
        if self.token_budget is not None and not budget_supported:
            self.runtime.events.append(("explain_budget_limitation", self.token_budget))
            return False
        if not schema.create:
            self.runtime.events.append(("slash_handoff", self.token_budget))
            return False
        self.runtime.activate(self.token_budget)
        self.state = "active"
        if not self.enabled:
            return True
        ready = list(tasks)
        handles: list[str] = []
        dispatched: set[str] = set()
        while ready or handles:
            capacity = self.runtime.available_slots()
            if self.max_agents is not None:
                capacity = min(capacity, max(0, self.max_agents - len(handles)))
            count = min(len(ready), capacity)
            if count:
                batch = self.runtime.dispatch(ready[:count], self.model, self.reasoning)
                if (
                    len(batch) != count
                    or any(not isinstance(handle, str) or not handle.strip() for handle in batch)
                    or len(set(batch)) != count
                    or not dispatched.isdisjoint(batch)
                ):
                    self.runtime.events.append(("report_dispatch_mismatch", tuple(batch)))
                    return False
                dispatched.update(batch)
                handles.extend(batch)
                del ready[:count]
            if not handles:
                self.runtime.events.append(("wait_for_capacity", tuple(ready)))
                return False
            statuses = self.runtime.join(handles)
            if set(statuses) != set(handles) or any(
                status not in {"completed", "pending"} for status in statuses.values()
            ):
                return False
            completed = [handle for handle, status in statuses.items() if status == "completed"]
            if not completed:
                self.runtime.events.append(("wait_for_agents", tuple(handles)))
                return False
            self.runtime.release(completed)
            handles = [handle for handle in handles if handle not in completed]
        return True


def assert_event_order(events: list[tuple[str, object]], names: list[str]) -> None:
    positions = [next(i for i, event in enumerate(events) if event[0] == name) for name in names]
    if positions != sorted(positions):
        raise AssertionError(f"unexpected event order: {events}")


class GoalProtocolTests(unittest.TestCase):
    def make_protocol(self, enabled: bool = True) -> GoalProtocol:
        protocol = GoalProtocol(MockRuntime())
        protocol.investigate(enabled, "model.test", "high")
        protocol.show_draft("/project/.codex/goals/task.md", b"Approved goal\n")
        return protocol

    def assert_not_started(self, protocol: GoalProtocol) -> None:
        names = [name for name, _ in protocol.runtime.events]
        self.assertNotIn("create_goal", names)
        self.assertNotIn("slash_handoff", names)
        self.assertNotIn("dispatch_subagent", names)

    def test_one_combined_approval_saves_verifies_activates_and_dispatches(self) -> None:
        protocol = self.make_protocol()
        protocol.approve_draft("1")
        self.assertTrue(protocol.save_and_maybe_start(["one", "two"]))
        self.assertEqual(protocol.state, "active")
        assert_event_order(protocol.runtime.events, [
            "inspect_subagent_capability", "configure_subagents", "show_draft", "approve_save_and_start",
            "write_goal_file", "verify_saved_file", "start_approved", "create_goal",
            "dispatch_subagent", "join_subagents",
        ])
        names = [name for name, _ in protocol.runtime.events]
        self.assertEqual(names.count("save_start_approval"), 1)
        self.assertNotIn("approve_start", names)
        self.assertNotIn("ask_start_again", names)
        dispatches = [value for name, value in protocol.runtime.events if name == "dispatch_subagent"]
        self.assertEqual(len(dispatches), 2)
        self.assertTrue(all(value[2:] == ("model.test", "high") for value in dispatches))

    def test_inherited_model_and_reasoning_omit_overrides(self) -> None:
        protocol = GoalProtocol(MockRuntime(ToolSchema(models=(), reasoning=())))
        protocol.investigate()
        protocol.show_draft("/project/goal.md", b"Goal\n")
        protocol.approve_draft("y")
        self.assertTrue(protocol.save_and_maybe_start(["one", "two"]))
        dispatches = [value for name, value in protocol.runtime.events if name == "dispatch_subagent"]
        self.assertEqual(len(dispatches), 2)
        self.assertTrue(all(value[2:] == (None, None) for value in dispatches))
        self.assertFalse(any(name.startswith("ask_subagent_") for name, _ in protocol.runtime.events))
        options = next(value for name, value in protocol.runtime.events if name == "configure_subagents")
        self.assertNotIn("max_agents", options)

    def test_default_uses_all_available_slots_and_replenishes(self) -> None:
        protocol = GoalProtocol(MockRuntime())
        protocol.investigate()
        protocol.show_draft("/project/goal.md", b"Goal\n")
        protocol.approve_draft("1")
        tasks = [f"review-{index}" for index in range(8)]
        self.assertTrue(protocol.save_and_maybe_start(tasks))
        groups = [value for name, value in protocol.runtime.events if name == "join_subagents"]
        self.assertEqual([len(group) for group in groups], [3, 3, 2])
        dispatches = [value for name, value in protocol.runtime.events if name == "dispatch_subagent"]
        self.assertEqual([value[1] for value in dispatches], tasks)
        self.assertTrue(all(value[2:] == (None, None) for value in dispatches))
        self.assertEqual(protocol.runtime.active_handles, set())

    def test_ready_tasks_occupancy_and_user_cap_bound_concurrency(self) -> None:
        for total, occupied, cap, tasks, expected in (
            (4, 2, None, 5, [2, 2, 1]),
            (4, 1, 1, 3, [1, 1, 1]),
            (4, 1, None, 1, [1]),
            (4, 1, None, 0, []),
            (8, 1, None, 7, [7]),
        ):
            with self.subTest(total=total, occupied=occupied, cap=cap, tasks=tasks):
                protocol = GoalProtocol(MockRuntime(ToolSchema(total_slots=total, occupied_slots=occupied)))
                protocol.investigate(max_agents=cap)
                protocol.show_draft("/project/goal.md", b"Goal\n")
                protocol.approve_draft("1")
                self.assertTrue(protocol.save_and_maybe_start([str(index) for index in range(tasks)]))
                groups = [value for name, value in protocol.runtime.events if name == "join_subagents"]
                self.assertEqual([len(group) for group in groups], expected)

    def test_rechecks_capacity_at_dispatch_instead_of_using_discovery_snapshot(self) -> None:
        protocol = GoalProtocol(MockRuntime())
        protocol.investigate()
        protocol.runtime.schema = ToolSchema(occupied_slots=3)
        protocol.show_draft("/project/goal.md", b"Goal\n")
        protocol.approve_draft("1")
        self.assertTrue(protocol.save_and_maybe_start(["one", "two"]))
        groups = [value for name, value in protocol.runtime.events if name == "join_subagents"]
        self.assertEqual([len(group) for group in groups], [1, 1])

    def test_replenishes_completed_slots_while_sibling_is_pending(self) -> None:
        protocol = GoalProtocol(MockRuntime())
        protocol.investigate()
        protocol.show_draft("/project/goal.md", b"Goal\n")
        protocol.approve_draft("1")
        statuses = [
            {"child-1": "completed", "child-2": "pending", "child-3": "completed"},
            {"child-2": "completed", "child-4": "completed", "child-5": "completed"},
        ]
        with patch.object(protocol.runtime, "join", side_effect=statuses) as join:
            self.assertTrue(protocol.save_and_maybe_start(["one", "two", "three", "four", "five"]))
        self.assertEqual(join.call_args_list[0].args[0], ["child-1", "child-2", "child-3"])
        self.assertEqual(join.call_args_list[1].args[0], ["child-2", "child-4", "child-5"])
        self.assertEqual(protocol.runtime.active_handles, set())

    def test_full_runtime_waits_without_dispatch_or_retry_loop(self) -> None:
        protocol = GoalProtocol(MockRuntime(ToolSchema(occupied_slots=4)))
        protocol.investigate()
        protocol.show_draft("/project/goal.md", b"Goal\n")
        protocol.approve_draft("1")
        self.assertFalse(protocol.save_and_maybe_start(["one", "two"]))
        names = [name for name, _ in protocol.runtime.events]
        self.assertNotIn("dispatch_subagent", names)
        self.assertEqual(names.count("wait_for_capacity"), 1)
        self.assertNotIn("wait_for_agents", names)

    def test_disabled_subagents_continue_serially(self) -> None:
        protocol = self.make_protocol(enabled=False)
        protocol.approve_draft("Y")
        self.assertTrue(protocol.save_and_maybe_start(["serial"]))
        self.assertFalse(any(name == "dispatch_subagent" for name, _ in protocol.runtime.events))

    def test_failed_or_pending_children_prevent_completion(self) -> None:
        for status in ("failed", "pending"):
            with self.subTest(status=status):
                protocol = self.make_protocol()
                protocol.runtime.statuses["child-2"] = status
                protocol.approve_draft("1")
                self.assertFalse(protocol.save_and_maybe_start(["one", "two"]))
                if status == "pending":
                    self.assertIn(("wait_for_agents", ("child-2",)), protocol.runtime.events)
                    self.assertNotIn("wait_for_capacity", [name for name, _ in protocol.runtime.events])

    def test_dispatch_requires_one_distinct_handle_per_task(self) -> None:
        for batch in ([], ["a"], ["a", "b", "extra"], ["a", "a"], ["a", ""]):
            with self.subTest(batch=batch):
                protocol = self.make_protocol()
                protocol.approve_draft("1")
                # Mark every returned handle successful so a join-only check would pass.
                protocol.runtime.statuses = {handle: "completed" for handle in batch}
                with patch.object(protocol.runtime, "dispatch", return_value=batch):
                    self.assertFalse(protocol.save_and_maybe_start(["one", "two"]))
                self.assertIn(("report_dispatch_mismatch", tuple(batch)), protocol.runtime.events)
                self.assertNotIn("join_subagents", [name for name, _ in protocol.runtime.events])

    def test_new_dispatch_cannot_reuse_a_stale_receipt(self) -> None:
        protocol = self.make_protocol()
        protocol.runtime.schema = ToolSchema(occupied_slots=3)
        protocol.approve_draft("1")
        protocol.runtime.statuses["old"] = "completed"
        with patch.object(protocol.runtime, "dispatch", return_value=["old"]):
            self.assertFalse(protocol.save_and_maybe_start(["one", "two"]))
        self.assertIn(("report_dispatch_mismatch", ("old",)), protocol.runtime.events)

    def test_join_requires_exactly_all_dispatched_handles(self) -> None:
        for result in ({}, {"child-1": "completed"}, {
            "child-1": "completed", "child-2": "completed", "unrelated": "completed",
        }):
            with self.subTest(result=result):
                protocol = self.make_protocol()
                protocol.approve_draft("1")
                with patch.object(protocol.runtime, "join", return_value=result):
                    self.assertFalse(protocol.save_and_maybe_start(["one", "two"]))

    def test_missing_dispatch_or_join_proposes_serial_fallback_before_approval(self) -> None:
        for schema in (ToolSchema(dispatch=False), ToolSchema(join=False)):
            with self.subTest(schema=schema):
                protocol = GoalProtocol(MockRuntime(schema))
                protocol.investigate()
                self.assertFalse(protocol.enabled)
                self.assertIn(("serial_fallback", "parallel execution is not supported"), protocol.runtime.events)
                self.assert_not_started(protocol)

    def test_unavailable_explicit_overrides_are_not_silently_inherited(self) -> None:
        for model, reasoning in (("missing.model", None), (None, "unavailable")):
            with self.subTest(model=model, reasoning=reasoning):
                protocol = GoalProtocol(MockRuntime())
                with self.assertRaisesRegex(RuntimeError, "not supported"):
                    protocol.investigate(model=model, reasoning=reasoning)
                self.assert_not_started(protocol)

    def test_save_requires_approval_and_rejection_does_not_write(self) -> None:
        for choice in (None, "n", "N"):
            with self.subTest(choice=choice):
                protocol = self.make_protocol()
                if choice is not None:
                    protocol.approve_draft(choice)
                with self.assertRaisesRegex(RuntimeError, "requires approval"):
                    protocol.save_and_maybe_start(["one"])
                self.assertEqual(protocol.runtime.files, {})
                self.assert_not_started(protocol)

    def test_launch_permission_cannot_skip_saving(self) -> None:
        protocol = self.make_protocol()
        protocol.approve_draft("1")
        with self.assertRaisesRegex(RuntimeError, "verified save"):
            protocol.start(["one"])
        self.assert_not_started(protocol)

    def test_failed_write_or_readback_never_starts_and_unchanged_retry_reuses_approval(self) -> None:
        for failure in ("write", "read", "mismatch"):
            with self.subTest(failure=failure):
                protocol = self.make_protocol()
                protocol.approve_draft("1")
                protocol.runtime.fail_write = failure == "write"
                protocol.runtime.fail_read = failure == "read"
                protocol.runtime.readback_override = b"Wrong content\n" if failure == "mismatch" else None
                with self.assertRaises((OSError, RuntimeError)):
                    protocol.save_and_maybe_start(["one", "two"])
                self.assertEqual(protocol.state, "draft_approved")
                self.assert_not_started(protocol)
                self.assertFalse(any(name == "verify_saved_file" for name, _ in protocol.runtime.events))
                protocol.runtime.fail_write = False
                protocol.runtime.fail_read = False
                protocol.runtime.readback_override = None
                self.assertTrue(protocol.save_and_maybe_start(["one", "two"]))
                self.assertEqual(sum(name == "save_start_approval" for name, _ in protocol.runtime.events), 1)

    def test_readback_retry_preserves_an_external_edit_or_removal(self) -> None:
        for replacement in (b"Approved goal\n", b"External edit\n", None):
            with self.subTest(replacement=replacement):
                protocol = self.make_protocol()
                runtime = protocol.runtime
                protocol.approve_draft("1")
                runtime.fail_read = True
                with self.assertRaises(OSError):
                    protocol.save_and_maybe_start([])
                runtime.fail_read = False
                (path,) = runtime.files
                if replacement is None:
                    del runtime.files[path]
                else:
                    runtime.files[path] = replacement
                before = runtime.files.copy()
                if replacement == b"Approved goal\n":
                    self.assertTrue(protocol.save_and_maybe_start([]))
                else:
                    with self.assertRaises((RuntimeError, FileNotFoundError)):
                        protocol.save_and_maybe_start([])
                    self.assert_not_started(protocol)
                    assert_event_order(runtime.events, [
                        "write_goal_file", "report_readback_failure",
                        "recheck_retry_path", "prompt_path_collision",
                    ])
                self.assertEqual(runtime.files, before)
                self.assertEqual([name for name, _ in runtime.events].count("write_goal_file"), 1)

    def test_collision_after_failed_write_requires_overwrite_approval(self) -> None:
        protocol = self.make_protocol()
        runtime = protocol.runtime
        protocol.approve_draft("1")
        runtime.fail_write = True
        with self.assertRaises(OSError):
            protocol.save_and_maybe_start([])
        runtime.fail_write = False
        path = "/project/.codex/goals/task.md"
        runtime.files[path] = b"Unrelated content"
        with self.assertRaises(FileExistsError):
            protocol.save_and_maybe_start([])
        self.assertEqual(runtime.files[path], b"Unrelated content")
        self.assert_not_started(protocol)

    def test_save_only_stops_saved_until_a_later_explicit_launch_request(self) -> None:
        protocol = self.make_protocol()
        protocol.approve_draft("2")
        self.assertFalse(protocol.save_and_maybe_start(["one", "two"]))
        self.assertEqual(protocol.state, "saved")
        self.assert_not_started(protocol)
        with self.assertRaisesRegex(RuntimeError, "launch permission"):
            protocol.start(["one", "two"])
        self.assertTrue(protocol.request_start_later(["one", "two"]))
        names = [name for name, _ in protocol.runtime.events]
        self.assertEqual(names.count("save_start_approval"), 1)
        self.assertEqual(names.count("approve_start"), 1)
        self.assertNotIn("ask_start_again", names)
        self.assertEqual(names.count("write_goal_file"), 1)

    def test_later_launch_rechecks_the_saved_content(self) -> None:
        protocol = self.make_protocol()
        protocol.approve_draft("2")
        protocol.save_and_maybe_start(["one"])
        protocol.runtime.readback_override = b"Modified saved content\n"
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            protocol.request_start_later(["one"])
        self.assert_not_started(protocol)

    def test_content_or_path_changes_invalidate_both_permissions(self) -> None:
        for path, content in (("/project/new-goal.md", b"Approved goal\n"), (
            "/project/.codex/goals/task.md", b"Revised goal\n",
        )):
            with self.subTest(path=path, content=content):
                protocol = self.make_protocol()
                protocol.approve_draft("1")
                protocol.show_draft(path, content)
                self.assertEqual(protocol.state, "drafted")
                self.assertIsNone(protocol.execution_intent)
                self.assertFalse(protocol.launch_authorized)
                with self.assertRaisesRegex(RuntimeError, "requires approval"):
                    protocol.save_and_maybe_start(["one"])
                with self.assertRaisesRegex(RuntimeError, "launch permission"):
                    protocol.start(["one"])
                self.assert_not_started(protocol)
                protocol.approve_draft("2")
                self.assertFalse(protocol.save_and_maybe_start(["one"]))
                self.assertEqual(protocol.runtime.files[path], content)
                self.assert_not_started(protocol)

    def test_occupied_slot_is_checked_at_discovery_and_again_at_start(self) -> None:
        for status in ("active", "paused", "blocked"):
            with self.subTest(status=status):
                runtime = MockRuntime()
                runtime.goal_status = status
                GoalProtocol(runtime).investigate()
                self.assertIn(("present_goal_conflict_choices", status), runtime.events)
                protocol = self.make_protocol()
                protocol.approve_draft("1")
                protocol.runtime.goal_status = status
                self.assertFalse(protocol.save_and_maybe_start(["one"]))
                self.assertEqual(protocol.state, "start_approved")
                self.assert_not_started(protocol)
                protocol.runtime.goal_status = "complete"
                self.assertTrue(protocol.start(["one"]))

    def test_explicit_budget_requires_support_before_creation_or_handoff(self) -> None:
        for create in (True, False):
            with self.subTest(create=create):
                runtime = MockRuntime()
                protocol = GoalProtocol(runtime)
                protocol.investigate()
                protocol.show_draft("/goal.md", b"Goal\n", token_budget=24000)
                protocol.approve_draft("1")
                runtime.schema = ToolSchema(create=create, create_budget=False)
                self.assertFalse(protocol.save_and_maybe_start([]))
                self.assertIn(b"token_budget: 24000", runtime.files["/goal.md"])
                self.assertEqual(protocol.state, "start_approved")
                self.assertIn(("explain_budget_limitation", 24000), runtime.events)
                self.assert_not_started(protocol)
                assert_event_order(runtime.events, ["verify_saved_file", "explain_budget_limitation"])
                runtime.schema = ToolSchema(create=create, handoff_budget=True)
                self.assertEqual(protocol.start([]), create)
                self.assertIn(("create_goal" if create else "slash_handoff", 24000), runtime.events)
                self.assertEqual(protocol.state, "active" if create else "start_approved")

    def test_activation_retry_rechecks_saved_content_before_creating_goal(self) -> None:
        protocol = self.make_protocol()
        protocol.approve_draft("1")
        runtime = protocol.runtime
        runtime.fail_activation = True
        with self.assertRaisesRegex(RuntimeError, "activation failure"):
            protocol.save_and_maybe_start([])
        runtime.fail_activation = False
        (path,) = runtime.files
        runtime.files[path] = b"New file"
        with self.assertRaisesRegex(RuntimeError, "does not match"):
            protocol.start([])
        self.assertEqual(runtime.files[path], b"New file")
        self.assertEqual(protocol.state, "drafted")
        self.assertFalse(protocol.launch_authorized)
        self.assertEqual([name for name, _ in runtime.events].count("create_goal"), 1)

    def test_activation_failure_never_dispatches_and_retry_reuses_approval(self) -> None:
        protocol = self.make_protocol()
        protocol.approve_draft("1")
        protocol.runtime.fail_activation = True
        with self.assertRaisesRegex(RuntimeError, "activation failure"):
            protocol.save_and_maybe_start(["one", "two"])
        self.assertEqual(protocol.state, "start_approved")
        self.assertFalse(any(name == "dispatch_subagent" for name, _ in protocol.runtime.events))
        protocol.runtime.fail_activation = False
        self.assertTrue(protocol.start(["one", "two"]))
        self.assertEqual(sum(name == "save_start_approval" for name, _ in protocol.runtime.events), 1)


if __name__ == "__main__":
    unittest.main(verbosity=2)
