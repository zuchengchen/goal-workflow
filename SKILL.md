---
name: goal-workflow
description: Turn a rough task into an executable Codex Goal mode prompt through adaptive brainstorming, maximum available subagent parallelism by default, and a one-question-at-a-time discovery interview, with one confirmation to save and start or a save-only choice. Use when the user invokes `$goal-workflow`, asks to define or refine a durable Codex goal, or wants explicit scope, verification, risk, and subagent settings before Goal mode starts.
---

# Goal Workflow

## Purpose

Turn rough intent into a concrete Goal mode prompt, plan to use as many subagents as the runtime and independent work allow, and ask once whether to save and start it or only save it. Subagents default to the parent's model and reasoning effort. After approval, save the exact prompt under the target project's `.codex/goals/` directory and verify it before activating or handing off the goal when launch was authorized.

Keep this workflow self-contained. Do not invoke or trigger `$define-goal`, even when that skill is installed. Apply the quality standard in this file directly.

This is a planning workflow until the goal becomes active. Do not implement the task while brainstorming, interviewing, drafting, or waiting at an approval gate unless the user explicitly leaves this workflow and asks for implementation.

## Invariants

- Use the user's language for every question, option, summary, approval request, and handoff. Do not reuse a fixed-language template.
- Ask one concise discovery question at a time. Ask two details together only when they cannot be answered independently.
- Inspect relevant local context before asking the user for facts that can be discovered safely.
- Do not write the goal file before explicit save approval tied to the complete prompt and absolute path.
- Do not activate Goal mode before explicit launch approval and successful save and exact readback. One combined save-and-start confirmation grants both permissions; do not ask for start approval again after that readback succeeds.
- A save-only choice authorizes writing the file, not launch or task execution. Never interpret silence, an unrelated confirmation, or approval of a design direction as save or launch permission.
- Do not silently expand scope or weaken verification.
- Never copy secret values, credentials, or private tokens into the draft or saved goal file; refer to their names or retrieval mechanism instead.
- Verification must not pass on absent, stale, incomplete, unreadable, or indeterminate evidence, or fail on a known benign collision in the target format.
- Do not mark a goal complete without the evidence required by its saved prompt.
- During `discovering` (the investigating phase), resolve subagent capability and policy before the coverage summary. Default to `enabled: true`, `parallelism: max_available`, `model: inherit`, and `reasoning_effort: inherit`. Do not ask configuration questions merely to confirm these defaults. Honor an explicit opt-out, lower concurrency cap, or supported override. Do not launch a subagent before successful save, exact readback, and confirmed Goal activation.
- Never claim parallel execution unless a callable dispatch and join/status operation exists. Pass a model or reasoning override only when the user selected it and the callable operation accepts it; `inherit` means omit that override.
- Keep the parent Goal as the sole owner of shared files, shared state, Goal status, integration, and final verification. Subagents may only handle bounded work with disjoint ownership and must return a compact result or isolated artifact.

For predefined choices, use numbered options and state that the user may answer with only the number. Recommend one option when a useful default exists. For binary approvals, state the accepted affirmative and negative replies; accept `y`/`Y` and `n`/`N` as well as clear natural-language answers.

## State Machine

Track exactly one workflow state:

```text
discovering -> drafted -> draft_approved -> saved -> start_approved -> active
```

These are execution checkpoints, not separate user questions. Never skip the save or readback checkpoint.

- `discovering`: inspect context, handle existing-goal state, choose depth, brainstorm, resolve subagent policy, interview, build the coverage map, and resolve the save path.
- `drafted`: show the complete proposed prompt and absolute save path. No file has been written.
- `draft_approved`: the user has explicitly approved saving that exact prompt to that exact path. Record the choice as `execution_intent: save_and_start` or `execution_intent: save_only`. Any content or path change returns to `drafted` and invalidates both save and launch approval.
- `saved`: write succeeded and a readback exactly matched the approved content. A write attempt alone is not sufficient.
- `start_approved`: the saved file passed exact readback and launch is authorized. With `save_and_start`, enter this state automatically using the same confirmation. With `save_only`, remain `saved` until the user later explicitly requests launch of that unchanged saved goal.
- `active`: after `start_approved`, a callable goal tool confirmed activation, an existing matching goal was selected as the execution target, or the user confirmed executing the slash-command handoff.

If new information materially changes the objective, scope, verification, risks, stop conditions, or path, return to `discovering` or `drafted` as appropriate and invalidate both permissions. A save or readback failure remains `draft_approved` and forbids activation; an activation failure remains `start_approved`. Retrying the same approved content, path, and intent does not require another approval; do not treat a failed operation as success.

## Workflow

### Existing Goal

At the beginning and again immediately before activation, inspect current goal state with a callable read tool when one is available.

- Check the host's actual creation rules. If it accepts only an empty slot or a `complete` goal, any unfinished goal still occupies the slot, including `paused` and `blocked`. Pausing alone does not release such a slot.
- If the slot is available, continue. For an inactive goal that still occupies the slot, explain its status. Offer to resolve it using supported lifecycle actions, draft for later, or cancel. Recheck the slot before creation.
- If a matching goal is active, ask whether to continue it, prepare a revised successor, or cancel this workflow. Continuing the existing goal exits this new-goal workflow without pretending that its states were traversed. Do not create a duplicate.
- If a conflicting goal is active, identify the conflict and allow drafting for later only if the user wants that. Do not activate the new goal until the conflict is resolved.

Distinguish callable tools from slash commands:

- Call only operations actually exposed by the current tool schema. Use `get_goal` for inspection, `create_goal` for activation, and `update_goal` for status changes only when those tools are actually callable and their schemas permit the intended action. A tool set may allow reading or creating a goal while not allowing pause, clear, resume, or objective replacement.
- Use completion or blocked status only when their semantic conditions are genuinely met. Never mark an unfinished goal complete or blocked merely to free the active-goal slot.
- When the required lifecycle action is not callable, tell the user to perform the supported slash-command fallback, such as `/goal pause` or `/goal clear`. If command support is uncertain, direct the user to `/goal` help rather than inventing a tool capability.
- After a slash command, re-read goal state when possible or ask the user to confirm the result. Do not claim the state changed merely because the command was shown.

### Depth

Select an interview depth from explicit user preference first, then task risk and ambiguity:

- `fast`: use for narrow, reversible, low-risk work with an obvious target and verification path. Ask only questions whose answers can materially change the goal; infer low-risk facts from inspected context and expose those in the coverage summary.
- `standard`: use by default. Cover every discovery area, but ask only about gaps that cannot be resolved confidently from the request and project context.
- `exhaustive`: use when the user requests detailed or comprehensive planning, or when the task involves security, privacy, destructive migration, public contracts, multiple systems, major architecture, costly rollout, or unclear acceptance criteria. Explore alternatives, failure modes, rollout, and rollback explicitly.

Tell the user which depth was selected and why. The user may change it at any time. Depth changes interview length, not the state machine, approval gates, coverage map, or goal quality standard.

### Brainstorm

Inspect relevant files, documentation, history, and local conventions before recommending a direction.

For ambiguous or design-heavy work:

1. State the problem and relevant constraints.
2. Present two or three viable approaches with one-sentence tradeoffs.
3. Recommend one approach and explain why it fits the context.
4. Ask for explicit approval of the direction before moving to the final discovery summary.

For narrow work, record the assumed direction and why a comparison is unnecessary. Brainstorming chooses a direction; it does not produce implementation changes. Approval of a direction is not approval to save or start.

### Subagent Planning

Subagent planning is part of `discovering`/investigating and must finish before the final coverage summary and draft. It is a policy decision, not execution:

1. Inspect the callable dispatch and join/status operations, their inheritance and context-mode semantics, and the runtime concurrency limit and current occupancy. Also inspect cancellation and override support when relevant. Use tool schemas and exposed runtime guidance or status; do not infer support from a UI label or model name.
2. Default to enabled subagents with `parallelism: max_available`. Identify as many useful independent tasks as possible with explicit inputs, outputs, and disjoint ownership. Set concurrency to the minimum of ready independent tasks and available worker slots, additionally bounded by any user-specified cap. When a limit includes the parent or other agents, subtract all occupied slots; when it already reports free worker slots, do not subtract them again. Do not impose an arbitrary fixed cap or a two-task minimum. Keep work that cannot be delegated independently in the parent; do not create duplicate or empty tasks to fill slots.
3. Default both `model` and `reasoning_effort` to `inherit`: omit both overrides and use the context mode documented to inherit the parent's settings. Missing override parameters do not prevent inheritance. Do not substitute a named model or reasoning level, or force an isolated context that changes inherited settings.
4. Apply explicit user choices before defaults, including `enabled: false`, a lower `max_agents`, or an accepted model or reasoning override. Ask only for a requested customization that remains unresolved, or when the user explicitly asks to be interviewed about these settings; ask model and reasoning questions separately when both need answers. Never ask model or reasoning questions after an explicit opt-out. If a requested override cannot be passed exactly, explain the limitation and ask whether to revise it or disable subagents.
5. If dispatch, join/status, or the required inheritance is unavailable, record the limitation as `not supported` and propose `enabled: false` with serial execution in the draft, unless an explicit user constraint requires stopping. The default fallback is `serial_if_unavailable`; child failures still require investigation and cannot count as completion. If capacity is unknown, record `unknown`, use runtime capacity feedback during dispatch, and stop adding workers on a capacity response until a slot becomes available. Never invent a numeric limit or repeatedly retry a full runtime.

Record built-in defaults as `Defaulted` in the coverage summary and show them in the complete draft; the existing save/start decision accepts them without a separate configuration approval. Record explicit choices as `Answered`. Save `enabled`, `parallelism`, `model`, `reasoning_effort`, the discovered dispatch/join and inheritance capability, observed capacity with its accounting, and the permitted fallback. Include `max_agents` only when the user specified a cap. Capacity observations are snapshots; execution must recheck available slots.

### Discovery

Maintain a coverage map containing every area below:

- Outcome and measurable definition of done
- Current problem, target project, affected components, current behavior, and desired behavior
- Users, stakeholders, and externally visible behavior
- In-scope work and out-of-scope boundaries
- Existing conventions, constraints, dependencies, and relevant history
- Approved approach, alternatives, and tradeoffs
- Interfaces, APIs, CLI, UI, configuration, data, persistence, and migrations
- Security, privacy, permissions, secrets, and compliance
- Errors, observability, operations, performance, reliability, scalability, and concurrency
- Compatibility, rollout, rollback, documentation, and release communication
- Automated verification commands, oracle semantics, evidence freshness, calibration samples, expected work discovery, and manual acceptance criteria
- Risks, assumptions, external dependencies, and stop conditions
- Goal file location and safe filename
- Explicitly requested goal-tool options, including a token budget when present
- Subagent defaults or explicit choices, runtime capability and capacity, inherited or selected model and reasoning depth, maximum available parallelism, and fallback behavior

Assign each area one status:

- `Answered`: established by the user or reliable inspected evidence.
- `Defaulted`: a proposed default that the user explicitly accepted. Built-in subagent defaults may be recorded here before acceptance when disclosed for review; the save/start decision accepts them in that exact draft.
- `Skipped`: the user explicitly chose not to resolve it.
- `Not applicable`: evidence shows it does not apply; include a short reason.
- `Unresolved`: it still lacks a reliable answer. This is a valid temporary status.

Do not label an uncertain area `Not applicable`. At the selected depth, repeatedly choose the highest-impact `Unresolved` area, ask one question, record the answer, and update newly revealed risks.

Before drafting, show a concise coverage summary grouped by status. Map every remaining `Unresolved` item to exactly one treatment:

- an explicit assumption in the prompt;
- an out-of-scope boundary; or
- a stop condition that forbids guessing during execution.

Keep its history visible as `Unresolved -> <treatment>`. If an unresolved item would make execution unsafe or impossible, keep interviewing. Otherwise offer two localized choices in the coverage summary, with the following internal meanings.

1. Investigate further (`continue_discovery`).
2. Accept the mappings and draft (`draft_with_mappings`).

Interpret the reply against the choices actually presented. Never assign a fixed meaning to a bare yes or no at this checkpoint. Clarify ambiguous replies. Draft only on explicit acceptance of the mappings.

### Verification Integrity

Treat each automated verification item as an oracle that must distinguish success, product failure, and verifier or infrastructure failure.

- Prefer the producing tool's documented exit status and machine-readable or structured report. Require positive evidence that the intended work ran against the intended target and produced the expected result; absence of a known error string alone is not sufficient. When a runner can succeed with zero applicable work, assert that the expected tests or items were discovered and executed.
- If text matching is unavoidable, match the diagnostic record's severity, origin, delimiters, and required multiline context, not a broad prefix or keyword. Distinguish real failures from echoed input, source or code excerpts, wrapped continuation lines, summaries such as `0 errors`, allowed warnings, and other benign collisions. Calibrate every nontrivial custom matcher or parser against at least one representative failure and one benign collision, including multiline, wrapped, escaped, or continuation forms when the format permits them.
- Make setup, the producer, and every assertion contribute to the final exit status. Preserve failures through pipelines and wrappers; avoid early-terminating live search pipelines that can change an upstream status; and distinguish `match`, `no match`, and `search/read/parse error`. Never use a bare negated search such as `! grep` or `! rg` for an absence assertion, or `|| true` when it can convert an operational failure into success.
- Verify only complete evidence from the current run. Use a clean or unique output location or remove prior outputs first; capture every relevant stream in stable noninteractive form; then require expected reports, logs, and artifacts to exist, be readable, be nonempty when applicable, and belong to the current target and run. Accept cached evidence only when its key or provenance is demonstrably tied to the current inputs and target. Treat missing, stale, truncated, unreadable, unparsable, or otherwise indeterminate evidence as inconclusive, never as success.
- Pair every negative assertion with positive evidence that the intended build, test, scanner, or code path actually ran. If a sound automated oracle cannot be defined, use an explicit manual acceptance criterion or a stop condition instead of an uncalibrated heuristic.

For example, `rg '^!' build.log` is not by itself a sound TeX-error oracle: diagnostic, source, or verbatim continuation text may also begin with `!`. Prefer the compiler's status or structured report, or use a format-aware parser calibrated with both a real error record and a benign `!\left...` continuation.

### Draft

Apply this built-in quality standard:

- State one concrete outcome, not an activity such as "investigate", "make progress", "improve things", or "clean this up".
- Identify the project, artifact, system, environment, or user-visible behavior involved.
- Define evidence of completion through exact commands, tests, metrics, examples, review criteria, or manual checks that satisfy Verification Integrity.
- Make scope and out-of-scope boundaries explicit.
- Preserve approved constraints, decisions, assumptions, unresolved mappings, risks, and external dependencies.
- State when execution must stop and ask rather than guess.
- Require every verification item in the approved goal to pass before completion. Changes to the completion standard require an explicitly approved goal revision.

Resolve the save path before asking for save approval:

1. Determine the target project root from reliable workspace or repository evidence. Use `<project-root>/.codex/goals/` when the root is known; otherwise use `<cwd>/.codex/goals/`.
2. Build `<YYYY-MM-DD>-<slug>.md`. Use a lowercase ASCII slug matching `[a-z0-9]+(?:-[a-z0-9]+)*`; transliterate or summarize non-ASCII titles, limit it to 60 characters, and use a deterministic generic slug if needed.
3. Resolve and display an absolute normalized path. Never present `~`, a relative path, or a path whose base is ambiguous.
4. Check whether the path already exists before approval. For a collision, recommend a new collision-free name. Overwriting requires a separate, explicit approval tied to the exact absolute path; do not bundle overwrite consent with prompt approval and never overwrite silently.

Draft the complete file in this form:

```md
# Goal: <short title>

## Goal Mode Objective

Follow the saved goal file at `<absolute-path>`; complete the task only when all required verification passes, and stop to ask if any listed stop condition occurs.

## Full Prompt

### Objective

<one concrete outcome>

### Context

<target, current state, relevant evidence, and constraints>

### Approved Direction

<chosen approach and key tradeoff, or why comparison was unnecessary>

### Discovery Decisions

<answers, accepted defaults, skipped areas, not-applicable reasons, assumptions, and unresolved mappings>

### Scope

<allowed changes and inspections>

### Out Of Scope

<excluded work>

### Verification

<exact automated commands with explicit success semantics, freshness and calibration safeguards, plus manual acceptance criteria>

### Risks And Rollout

<risks, dependencies, compatibility, rollout, and rollback>

### Stop Conditions

<conditions that require asking instead of guessing>

### Goal Tool Options

<include only explicitly requested options, such as `token_budget: <positive-integer>`; omit this section when none were requested>

### Subagent Options

<default to `enabled: true`, `parallelism: max_available`, `model: inherit`, `reasoning_effort: inherit`, and `fallback: serial_if_unavailable`; record dispatch/join and inheritance capability, observed capacity and slot accounting (or `unknown`), and reasons for any capability fallback. Preserve explicit opt-outs or supported overrides; include `max_agents` only for a user-specified cap. These are saved policy fields, not extra dispatch arguments>

## Completion Rule

Do not mark this goal complete until the objective is achieved and every required verification item passes. Revise the goal with explicit approval before changing any required check.
```

The `Goal Mode Objective` must be concise enough to pass directly to a goal tool or `/goal`; the saved file remains the detailed source of truth.

### Approve Save And Start

Enter `drafted`, show the exact complete prompt and its absolute path, and ask one question in the user's language with these choices:

1. Save and start (recommended): save that exact content to that exact path, verify it by readback, then start Goal mode immediately.
2. Save only: save and verify the file for later use, then stop without starting Goal mode.
3. Revise or cancel: do not write or start; revise the draft or end the workflow as requested.

State that the user may reply with a number; `y`/`Y` or a clear yes to this combined question means save and start, while `n`/`N` means neither operation is approved. Explicit save-only wording always selects save only. If a reply approves saving but is unclear about launch, record `save_only` rather than inferring launch permission.

Enter `draft_approved` only after explicit approval of the displayed content and path, and retain the selected execution intent. A prior design approval, coverage approval, or overwrite approval does not satisfy this confirmation. If the user requests any content or path change, revise the draft and obtain approval for that revision; the earlier save-and-start permission no longer applies.

### Save

Only save in `draft_approved`. Record whether the approved file was published. If publication succeeded but destination readback failed, retry by reading the destination again without writing. On an exact match continue to step 6. If the file differs or disappeared, leave it untouched and return to the path collision decision. If unreadable or publication is uncertain, stop and report the uncertainty. Never reuse overwrite permission after publication. Retry a failed pre-publication write only after rechecking the path. If a previously approved overwrite target has changed, obtain fresh overwrite approval.

1. Recheck collision state immediately before writing.
2. Create the parent `.codex/goals/` directory if needed.
3. Write the exact approved content to a unique temporary file in the same directory. Refuse replacement if a collision appeared and no separate overwrite approval exists.
4. Re-read the temporary file and compare it with the approved content, then atomically rename it to the approved destination. Use an atomic operation that fails if the destination appears unless overwrite was separately approved. Remove the temporary file after any failure and preserve the existing destination unless replacement was separately approved.
5. Re-read the destination from the absolute path and compare it with the approved content.
6. Enter `saved` only on an exact match; otherwise report the error and remain `draft_approved`.

Report the absolute path and a concise objective summary. For `save_and_start`, immediately enter `start_approved` and continue to Start without another approval question or ending the turn. For `save_only`, remain `saved` and provide the path for later use. Any content or path change after saving requires a new draft and renewed approval of both the content and intended action.

### Start

Recheck existing goal state after entering `start_approved`. A later explicit request to start a previously save-only goal grants launch permission for that unchanged saved goal. Before entering `start_approved` for a later launch, and before every activation retry, verify the saved bytes against the approved content again. Stop on missing or unreadable files. A changed file requires a new draft and approval. Preserve launch authorization for an unchanged verified goal without asking again.

- If a matching goal is already active, confirm that it is the execution target and avoid creating a duplicate. Otherwise, if the slot is occupied, follow Existing Goal and remain `start_approved` until resolved.
- Pass `token_budget` only when explicitly requested by the user. Preserve the exact value in `Goal Tool Options` for resumption. Never infer it from interview depth, task size, or available context.
- With an explicit budget, first confirm that the creation tool or documented handoff supports that value. If support is missing or uncertain, explain the limitation and wait in `start_approved` for a supported route or an explicitly approved revision. Never issue an unbudgeted launch or handoff in its place.
- If the slot is available and `create_goal` or an equivalent tool is callable, create the goal with the concise `Goal Mode Objective` and any approved budget.
- If no create tool is callable, provide the localized handoff `/goal <Goal Mode Objective>` with any approved budget applied using the host's supported syntax. Confirm execution through observed state or the user.
- If Goal mode itself is unavailable, explain how to enable the host's goals feature, but do not claim the workflow is `active`.

Enter `active` only after activation is confirmed and any explicit budget is verified, including for a matching goal.

### Execute

Once active, treat the saved goal file as read-only and as the source of truth:

- Work only within its scope and approved direction.
- Stop on its stop conditions instead of guessing.
- Run every required verification item and report actual results.
- Skipped checks, zero work, and missing, stale, unreadable, truncated, or otherwise indeterminate evidence can never pass verification. Report the gap and obtain fresh evidence. A change to required checks must follow the material goal-revision rules below.
- When a check fails, distinguish product failure from verifier or environment failure. Do not change product behavior merely to appease a false positive or treat a verifier failure as success. Repair a project-owned verifier only when scope permits and the acceptance criterion remains unchanged; otherwise follow the material goal-revision rules.
- Do not silently edit the active goal file. If the goal must change materially, stop execution, obtain explicit user direction, create a versioned successor by default, and show its complete draft and path for a new combined save-and-start or save-only confirmation.
- Mark complete only when the objective is achieved and all required evidence passes. Mark blocked only when the applicable goal-tool contract permits it and the task is genuinely blocked.

At completion, report the absolute goal file path, material changes, verification results, and remaining risks.

#### Parallel Subagents

When the saved `Subagent Options` says `enabled: true`:

- Keep one parent Goal as the controller. Before dispatch, derive independent tasks with explicit inputs, outputs, ownership, and a completion signal. Recheck capacity and fill all available worker slots up to the number of ready tasks and any explicit user cap; account for the parent and other occupied slots under the runtime's counting rules. A single useful task may use one worker. Do not invent redundant work or edit shared state to increase worker count.
- Call only the exposed dispatch operation (for example, `spawn_agent`). Omit both model and reasoning overrides for the default `inherit` settings, and use the context mode that preserves inheritance. Pass an explicit saved override only when the schema accepts it, including any context-mode requirements. Do not send saved policy fields such as `parallelism` as unsupported tool arguments.
- Start eligible siblings concurrently and retain every returned handle. Verify one distinct, current handle per dispatched task before removing tasks from the ready queue. Reconcile missing, duplicate, extra, or stale handles before proceeding. Never blindly dispatch the batch again. Collect completed results through exposed join/status operations, then reuse a worker or release its slot using supported operations and dispatch the next ready task without waiting for unrelated siblings. Do not assume completion frees a slot or cancel unrelated agents to make room. Every dispatched handle and task result must be accounted for before integration or final verification; pending, failed, missing, or stale results cannot count as a completed batch.
- Subagents must not edit shared source, shared manifests, the active goal file, or Goal status. The parent validates returned artifacts, merges them at one integration point, runs the required verification, and decides completion.
- A capacity response means wait for or reuse capacity, not change model or reasoning settings. For other dispatch/join failures or unavailable inherited or selected settings, record the exact failure. Continue serially only when the saved fallback permits that condition; otherwise stop and ask instead of silently changing the approved plan. Investigate failed children and preserve their unfinished work.

#### Waiting For Agents

`Waiting for agents` is a runtime wait status. Inspect current capacity and the Goal's own handles before interpreting it.

- If all slots are occupied and this Goal has no pending children, report waiting for capacity. Continue independent parent work or await a capacity signal. Recheck availability before dispatch. Never claim another Goal's handles.
- When awaiting dispatched work, confirm that each pending handle belongs to this Goal and batch. Check for queued work, failed children, open tool calls, or stale state after resumption. A child wait without a pending handle or capacity explanation requires reporting the inconsistency. Use only supported cancellation or `/goal` lifecycle actions. If none is available, stop and ask the user.
- Do not poll blindly, create a duplicate Goal, or claim progress without a result. A Goal with `enabled: false` must not dispatch agents.

## Resume Rules

On a resumed conversation, reconstruct state and execution intent from the conversation, file readback, and observable goal state. Never infer save or launch approval from the presence of a file or an active goal alone. When a combined approval for the unchanged content and path is provable, retain it and continue from the verified checkpoint without asking again. Preserve a save-only choice until an explicit later launch request. If the approval evidence or exact approved content is missing, choose the latest provable earlier state and obtain only the missing confirmation.
