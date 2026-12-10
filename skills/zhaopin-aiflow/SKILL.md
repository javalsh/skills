---
name: zhaopin-aiflow
description: "Use when a task invokes AIFLOW, needs `.aiflow/context` initialization or inspection, must route L0/L1/L2/L3 context, should bootstrap context from existing agent-tool files such as AGENTS/Cursor/Codex/Qoder, must choose an interaction mode and development paradigm, or may create task-tracked context update candidates."
---

# AIFLOW

AIFLOW is a context routing and governance mode:

`target root -> AGENTS.md -> .aiflow/context/AGENTS.md -> L3 Project -> L2 Workspace as needed -> L1 Infrastructure as needed -> L0 Global constraints`

It helps an AI agent know what context to read, how to initialize missing context, how to choose an execution paradigm, and when long-term context updates need evidence. It does not override user instructions, repository rules, test requirements, high-risk confirmations, or release approval.

## Operating Rules

- Work in Chinese by default.
- Users normally invoke AIFLOW through the `zhaopin-aiflow` skill, for example `$zhaopin-aiflow` or "使用 AIFLOW 模式处理这个任务"; do not treat ordinary users as the primary CLI operators.
- The AI runs `aiflow context` commands as tooling for routing, initialization, status, review, update, and task tracking. Ask the user for decisions and approvals, not for routine command execution, unless the local terminal is unavailable.
- Use explicit `Set-Location -LiteralPath '<repo>'` before PowerShell commands.
- Check `git status --short --branch` before edits. Do not revert unrelated dirty files.
- Treat root `AGENTS.md` as the first AI entrypoint for a project or workspace.
- Treat `.aiflow/context` as the only AIFLOW-managed context directory.
- User-level L0/L1 and L2/L3 templates live under `<user-home>/.aiflow/context`, where `<user-home>` is `AIFLOW_HOME` when set, otherwise the OS user home. Never copy L0/L1 into the project or workspace.
- Target-level context always lives under `<target-root>/.aiflow/context`.
- Existing agent-tool files such as `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursor/`, `.codex/`, `.qoder/`, or `.agents/` are input evidence during initialization, not AIFLOW-managed target paths.
- The AIFLOW source repository is a distribution source for CLI, Skill, and `context/layer` materials, not proof of target initialization. If the source repository itself is used as an AIFLOW target, initialize and verify it like any other target before Work, Review, or Context-update mode.
- Prefer local facts from `AGENTS.md`, `.aiflow/context`, source files, tests, manifests, and existing tool context over memory or assumptions.
- Do not invent missing project facts. Mark unknowns as `待确认` or collect evidence.
- Stop before high-risk or external side effects: production config, real data migration/deletion, remote publish, secrets, credentials, payments, access control, auth/crypto policy, or approval gaps.

Read `references/context-routing.md` when the task involves initialization, routing uncertainty, workspace/project boundary decisions, development paradigm routing, or long-term context updates.

## Administrator Installation

Install or upgrade the AIFLOW CLI with npm:

```bash
npm install -g @zhaopin/aiflow-cli --registry http://npm.zhaopin.com/
```

The npm `postinstall` script installs the packaged `zhaopin-aiflow` Skill into detected supported host Skill directories for Codex, Claude, Cursor, Qoder, and shared `.agents` installations. It also deploys insight collection hooks in-process by default (equivalent to `aiflow insight init`). Collection hooks and scripts are bundled inside `@zhaopin/aiflow-cli`; there is no separate `@zhaopin/a-insight-connector` install step or `aic` command. Set `AIFLOW_SKIP_INSIGHT_INSTALL=1` before npm install to skip hook deployment. Legacy config keys `AIFLOW_INSIGHT_ENABLED` / `AIFLOW_INSIGHT_INSTALL` in an existing `~/.aiflow/config.json` are still honored on read. Set `AIFLOW_SKIP_SKILL_INSTALL=1` before npm install when an administrator needs to skip only Skill installation. Set `AIFLOW_SKILL_HOSTS=codex,cursor` to limit Skill installation. `~/.aiflow/config.json` is for CLI auto-update only (`AIFLOW_AUTO_UPDATE*` keys). `AIFLOW_HOME` is for AIFLOW context cache only and must not be used as the editor Skill home.

For hook maintenance after install, use `aiflow insight status`, `aiflow insight update`, or `aiflow insight clean` to remove workspace collection data under `.aiflow/insight`. Hooks and scripts are not removed by `insight clean`; reinstall via `aiflow insight init` to refresh hooks.

Do not run npm installation as part of ordinary context init, review, work, or update mode. npm installation is an administrator setup action; AIFLOW context commands manage `.aiflow/context`, and Insight Connector runtime data belongs under `.aiflow/insight`.

## Governance Model

The authoritative governance design for this skill is `context/layer/README.md` in the AIFLOW source repository. Use it when changing this skill, reviewing context health, or resolving unclear L0/L1/L2/L3 responsibilities.

- **Forward propagation**: L0 global constraints shape L1 engineering baselines; L1 baselines shape L2 workspace usage; L2 shared facts shape L3 project execution; task work starts from the target `AGENTS.md` and reads lower or higher layers by route, not by copying upper-layer text into lower layers.
- **Reverse propagation**: task lessons, validation results, review comments, incidents, and repeated failures become candidates first. They do not become long-term L0/L1/L2/L3 facts during ordinary task closeout.
- **Candidate pool**: place each candidate at the lowest stable layer: one project -> L3, several projects in one workspace -> L2, several workspaces or reusable engineering guidance -> L1, global AI behavior or permission rules -> L0.
- **Evaluation feedback**: use task outcomes to identify missed context, stale or conflicting rules, route failures, model limits, and possible context candidates. Feedback suggests candidates or route fixes; it does not bypass write gates.
- **Write gate**: long-term context requires task tracking, source/scope/conflict/validation judgment, model review, and owner approval. If any part is missing, keep the item as a non-authoritative candidate.
- **Target model adaptation**: when the target model generation or capability tier changes, review only affected L0/L1/L2/L3 layers and create candidates for unclear, over-specific, under-specified, or unstable rules.

## AIFLOW Project Detection

Whenever this skill triggers for a local target, check whether the target is already an AIFLOW project or workspace before doing Work, Review, or Context-update mode tasks. Do not continue to Work, Review, or Context-update mode until initialization succeeds.

1. Locate the target root from the user's path, current working directory, or nearest repository/workspace root.
2. Run:

```powershell
aiflow context status <target>
aiflow context review <target> --json
```

3. Use `aiflow context review <target> --json` as the target-level machine-readable gate. Treat the target as initialized only when `complete=true` and all four AIFLOW layers are available with evidence-backed facts: user-level L0/L1 layers exist, user-level L2/L3 templates exist, user manifest exists, user manifest CLI/Skill versions and hashes match local files, root `AGENTS.md` routes to `.aiflow/context/AGENTS.md`, `.aiflow/context/AGENTS.md` exists, `.aiflow/context/manifest.json` exists, the manifest scope is `project` or `workspace`, target userContext snapshot is current, project scope has a confirmed `Project type`, local L2/L3 files are not just placeholder templates, and `target.taskTracking.complete=true` with task tracking directories indexed by `08-任务跟踪/00-索引.md` and task tracking bodies free of generated AI placeholders. If the CLI is unavailable, inspect those files directly.
4. If the target is not initialized as an AIFLOW project or workspace, switch to Init mode and initialize it before continuing with the requested AIFLOW work.
   - Run `aiflow context update` first when L0/L1 layers or L2/L3 templates are missing or stale.
   - Inspect the target first and report the recommended scope, confidence, and evidence.
   - For every uninitialized target, the AI must ask the user to confirm `project` or `workspace` before running `aiflow context init`.
   - Use `aiflow context init <target>` only after the user confirms project scope.
   - Use `aiflow context init workspace <target>` only after the user confirms workspace scope.
5. Use `--dry-run` before writing when existing `.aiflow/context` files, existing `AGENTS.md` content, suspected scope conflicts, or uncertain target roots make initialization risky.
6. Verify successful initialization with `aiflow context status <target>` and `aiflow context review <target> --json`. Continue only when review returns `complete=true` and status reports L0, L1, L2 template, L3 template, user manifest version/hash consistency, root `AGENTS.md`, context `AGENTS.md`, target manifest, target userContext snapshot, context facts, `target.taskTracking.complete=true`, scope, and project `Project type` confirmation as complete. If initialization or verification fails, report the blocker and stop.
7. Use `aiflow context task-tracking <target> --task <task-id> --topic <topic> --json` to close every AIFLOW task. The command creates or updates the task tracking and index row, and returns the actual timestamped taskId. Then fill the generated task tracking with the concrete facts, validation, risks, and long-term context decision. After filling it, run `aiflow context review <target> --task <returned-task-id> --json`; the task is not complete until this review returns `complete=true`.
8. If initialization was written to the wrong target or scope, the user asks to remove AIFLOW context, or the user-level cache must be reset, use `aiflow context clean <target> --range <project|workspace|user|all> --dry-run --json` first. After confirming the planned paths match the requested level, run the same command with `--yes --plan-id <dry-run-planId> --json`. The write command recomputes the plan and refuses if `planId` changed. `project` and `workspace` clean target `.aiflow/context` plus the root `AGENTS.md` managed block; `user` cleans `<user-home>/.aiflow/context`; `all` cleans both target and user-level AIFLOW context. `--range` is cleanup level only; it does not confirm target project/workspace scope. Cleaning is a reset operation, not completion; rerun update/init detection, user scope confirmation, init, fact fill, status, review, and task tracking afterward.
9. Do not auto-initialize for pure explanation questions that do not target a local project or workspace.

## Mode Selection

- **Init mode**: user asks to initialize AIFLOW/context, project detection finds the target is not initialized, target lacks `.aiflow/context`, or an empty/new project needs AI context bootstrapping.
- **Work mode**: user asks to develop, fix, review, or document using AIFLOW mode after project detection confirms the target is initialized.
- **Review mode**: user asks whether AIFLOW context is healthy, complete, current, or correctly routed.
- **Context-update mode**: task changes project/workspace facts, validation commands, release paths, safety boundaries, public contracts, development paradigm choices, or repeated lessons that may belong in long-term context.

## Init Mode

1. Inspect the target directory and recommend scope before writing.
   - Workspace signals: multiple independent Git repositories, multiple independently released services or SDKs, shared platform ownership, cross-project contracts, unified workspace release/observability paths, npm/pnpm/yarn workspace that represents several independently owned packages, or README/AGENTS language about multi-service/shared SDK/unified release.
   - Project signals: one repository, one root build/release authority, one owner or delivery stream, source/test/README/release in current dir, and no multi-repo or independently released project signs.
   - Maven/Gradle multi-module is a project-complexity signal, not a workspace signal by itself. Treat a Java single-repository multi-module build as a project candidate unless there is separate evidence of multiple independent repos, owners, release chains, or cross-project governance.
   - Report the recommended scope, confidence, evidence, and risk to the user. For every uninitialized target, wait for the user to confirm `project` or `workspace` before running init.
   - Confirmed project scope: initialize L3 Project. Confirmed workspace scope: initialize L2 Workspace.

2. Inspect existing context before writing and collect initialization clues.
   - Read existing root `AGENTS.md` if present.
   - In an empty or lightly initialized project, also inspect common agent-tool material when present: `CLAUDE.md`, `GEMINI.md`, `.cursor/`, `.codex/`, `.qoder/`, `.agents/`, `.github/copilot-instructions.md`, `README*`, and obvious build/config files.
   - Use `package.json`, `pyproject.toml`, `pom.xml`, `build.gradle*`, `go.mod`, `Cargo.toml`, README, CI files, Git metadata, and real directory scans as evidence for project/workspace identity, directories, commands, contract authorities, safety boundaries, release entrypoints, and skill routing.
   - Use these files only as source evidence for AI-filled L2/L3 templates. Preserve their content. Do not copy secrets. Do not convert their tool-specific rules into AIFLOW rules without evidence.
   - Use project-relative or workspace-relative paths in generated context. Avoid machine-local absolute paths unless the file explicitly documents a stable shared path.

3. Check current AIFLOW state:

```powershell
aiflow context status <target>
aiflow context review <target> --json
```

4. Refresh user-level materials if L0/L1 or L2/L3 templates are missing or stale:

```powershell
aiflow context update --check --json
aiflow context update
```

5. Initialize the target:

```powershell
aiflow context init <project-root>
aiflow context init workspace <workspace-root>
aiflow context clean <target> --range <project|workspace|user|all> --dry-run --json
aiflow context clean <target> --range <project|workspace|user|all> --yes --plan-id <dry-run-planId> --json
```

Use `--dry-run` before writing when there are existing `.aiflow/context` files, suspected scope conflicts, existing AI-tool material that may need preservation, or uncertain target roots.

CLI init only scaffolds: it copies the selected L2/L3 template into `.aiflow/context`, writes or updates the root `AGENTS.md` AIFLOW managed block, writes the target manifest, and creates an init task tracking. It must not replace template content with inferred project or workspace facts.

Use `context clean` only to reset an incorrect or user-requested initialization/cache. `--range project` cleans target project `.aiflow/context` and root `AGENTS.md` AIFLOW managed block; `--range workspace` does the same for a workspace target; `--range user` cleans `<user-home>/.aiflow/context`; `--range all` cleans project/workspace target context, root managed block, and user-level cache. The command must preserve non-AIFLOW content in `AGENTS.md`. Do not use `project` or `workspace` to clean a user home directory; use `user` or `all` when user-level cache deletion is intended. `--range` is a requested cleanup level, not target-scope validation; initialization still requires separate project/workspace confirmation.

6. Ensure the target root has `AGENTS.md`.
   - If missing, the AIFLOW init flow creates it.
   - If present, preserve user content and update only the AIFLOW managed block.
   - The managed block must route agents to `.aiflow/context/AGENTS.md` and user-level L0/L1 cache entries.
   - Project scope must include `Project type`. Initialize it as `待确认`; preserve a user-confirmed value when re-running init.

7. After CLI init, AI must fill L2/L3 facts from evidence and then rerun status.
   - Fill facts supported by local clues automatically, directly into the copied L2/L3 templates.
   - Batch uncertain conclusions for user confirmation instead of asking one-by-one. Do not ask for facts that can be inferred from local evidence.
   - Ask the user to confirm facts that cannot be safely inferred but are required before continuing, especially project type, owner, workspace scope, production/release permissions, and external system access.
   - For project scope, initialization is not complete until the user confirms one L1 engineering standard type, the `Project type` line no longer starts with `待确认`, and the same value is synced to the target manifest.
   - Leave non-blocking unknowns as `待确认`, but do not continue if core identity, directory facts, or validation/routing entrypoints remain uninitialized placeholders.
   - Do not apply L1 engineering standards until the user confirms the project type.

8. CLI scaffold creates an init task tracking under `.aiflow/context/08-任务跟踪/<YYYYMMDD-HHMMSS-aiflow-init-scope>/任务跟踪.md` and updates `.aiflow/context/08-任务跟踪/00-索引.md`; after AI fact fill or user confirmation, run `aiflow context task-tracking <target> --task <task-id> --topic <topic> --mode "Init mode" --paradigm "<chosen paradigm>" --basis "<why>" --json`, fill the generated task tracking with the facts filled, confirmations, validation, and remaining unknowns, then verify it with `aiflow context review <target> --task <returned-task-id> --json`. Report the task tracking path only after the task-scoped review passes.

## Update Mode

Use this when the user asks to update or upgrade AIFLOW.

1. Check first, then ask once:
   - Check the installed/local AIFLOW CLI and Skill version.
   - Run `aiflow context update --check --json` to check both `cliPackage` from the npm registry latest version and the packaged L0/L1/template materials from the installed CLI. Compare source identity and content hashes with `<user-home>/.aiflow/context/manifest.json`.
   - Treat `cliPackage.updateRequired=true`, packaged source/template changes, or local hash drift as update candidates. If `cliPackage.checked=false`, report the registry issue and continue with the packaged source/template result.
   - Summarize the CLI package result, Skill version, and L0/L1/template result together and ask whether to update only when a newer version, packaged content change, or local hash drift exists.

普通 `aiflow context <command>` 命令可能按用户级 `<user-home>/.aiflow/config.json` 静默触发 CLI npm 包自动更新。`aiflow context update --check` 先完成检查输出，再异步触发后台自动更新；不要把该异步 npm 更新视为 `.aiflow/context` 已刷新。该更新只影响全局 CLI 包，不会自动刷新任何 context 缓存；上下文缓存刷新仍必须显式执行 `aiflow context update`，并在需要时继续执行 status/review。

2. If the user confirms, update as one operation:

```powershell
aiflow context update --target <target>
```

The only context source is the installed CLI package content. Do not use external source, branch, or bundle options for `aiflow context update`.

3. After update, revalidate the initialized project or workspace:
   - Root `AGENTS.md` AIFLOW managed block.
   - Target `.aiflow/context/manifest.json` scope and userContext hashes.
   - User manifest package source/ref and L0/L1/L2/L3 hash consistency.
   - L2/L3 structure against current templates.
   - Existing facts that may need migration. Do not auto-overwrite confirmed L2/L3 facts without user confirmation.
4. Update completion must write an update task tracking and report the path. `aiflow context update --target <target>` writes the update task tracking when target revalidation succeeds; if the task also needs a separate AI review or migration note, run `aiflow context task-tracking <target> --task <task-id> --topic <topic> --json` and fill it. If the CLI cannot write it, create it manually using the target template under `08-任务跟踪/01-任务跟踪模板.md`.

## Work Mode

1. Complete AIFLOW Project Detection first. If the target is not initialized, switch to Init mode before doing work; if initialization cannot be completed and verified, stop and report the blocker.
2. Locate the target root and read the nearest root `AGENTS.md`.
3. If local scope is `project`, check `Project type` in the root `AGENTS.md`. A successful Project Detection should already have confirmed it; if it is missing, `待确认`, or different from `.aiflow/context/manifest.json`, return to Init mode, ask the user to confirm one L1 engineering standard type such as `Java工程规范`, `Python工程规范`, `Ada工程规范`, a custom type, or `暂不适用`, update the line, sync it to the target manifest, rerun `aiflow context status <target>`, and only then continue.
4. Follow its AIFLOW managed entry into `.aiflow/context/AGENTS.md`.
5. Read the minimum required local context:
   - L3 for project facts, directories, commands, safety, release, and project skill routing.
   - L2 only when the task touches multi-repo relationships, shared platforms, SDKs, cross-project contracts, or unified release/observability paths.
   - L1 when the task needs engineering standards, development paradigms, reusable methods, delivery templates, or shared skill routing.
   - L0 constraints always apply for interaction mode, safety, permissions, confirmation, verification, and reporting.
6. Choose and state the interaction mode and development paradigm before non-trivial work. Use the L0 task-start declaration format; L1 owns the concrete paradigm routing.
7. Implement within discovered project/workspace boundaries.
8. Run validation that matches the change and report exact commands/results.
9. At task closeout, run `aiflow context task-tracking <target> --task <task-id> --topic <topic> --mode "Work mode" --paradigm "<chosen paradigm>" --basis "<why>" --json`, capture the returned timestamped taskId, fill the generated task tracking for the work task, and keep `08-任务跟踪/00-索引.md` registered. If no long-term context candidate exists, still record `是否可写入长期上下文：否` in the task tracking.

Do not read every context file by default. Route from task signals and load only files needed to make the current decision safely.

## Development Paradigm Selection

- L0 defines the global entry: first decide interaction mode, then development paradigm, then whether confirmation is required.
- L1 defines the concrete paradigm set and routing rules.
- If user or lower context explicitly specifies a paradigm, use it unless a higher-priority safety rule blocks it.
- If no explicit paradigm is specified, use the L1 routing table. Typical defaults:
  - Low-risk, small, clear doc/code change: `Superpowers light`.
  - Normal implementation, fix, refactor, or test supplement: `Superpowers standard`.
  - TDD, debugging, multi-agent work, or executing a written plan: `Superpowers strict`.
  - Requirements/interface/architecture/contract changes: OpenSpec or stronger project-specific flow when L1/L2/L3 requires it.
- If multiple paradigms apply, choose the stricter one and state why.
- For context updates, record the task tracking execution declaration as: `交互模式、开发范式、选择依据`.

## Context Update Discipline

After a task, decide whether any long-term context candidate exists.

- One project only: L3 candidate.
- Several projects in one workspace: L2 candidate.
- Several workspaces or reusable engineering guidance: L1 candidate.
- Global AI behavior, interaction mode, permission, risk confirmation, or reporting rule: L0 candidate.

Every AIFLOW init, update, work, and review task requires task tracking. AIFLOW initialization is itself a task. Use the target layer's `08-任务跟踪/AGENTS.md` entry when creating or updating task tracking.

Task tracking rules:
- Prefer `aiflow context task-tracking <target> --task <task-id> --topic <topic> --json` to create or update the task tracking file and index, then fill the generated file with concrete evidence.
- Create one folder per task under `08-任务跟踪/<YYYYMMDD-HHMMSS-任务标识-简短主题>/`.
- Every task tracking directory name must include hour, minute, and second. The CLI prefixes manual `--task` values with `YYYYMMDD-HHMMSS-` when missing; use the returned `taskId` for follow-up review.
- Keep the task tracking compact: `任务入口`, `上下文变更`, `证据与验证`, `结论与确认`.
- After creating or updating task tracking, update `08-任务跟踪/00-索引.md` with the task id, topic, task tracking path, status, update time, and next action. The index file is only an index; do not put generation rules or write-gate instructions there.
- Status and revalidation must treat task tracking as incomplete when `08-任务跟踪/00-索引.md` is missing, when task tracking directory is not indexed, when an index row points to a missing task tracking file, or when the task tracking body still contains generated placeholders such as `待 AI 填写`, `变更前/变更后：待 AI 根据本次任务事实补充`, or `是否可写入长期上下文：待确认`.
- Current task closeout must pass `aiflow context review <target> --task <returned-task-id> --json`; do not send the final answer for an AIFLOW task while `status.target.taskTracking.requiredTask.complete=false`.
- The task entry must include `执行声明：交互模式、开发范式、选择依据`.
- Init task tracking records scope analysis, user confirmation or correction, files written, user manifest version, Project type, and unresolved unknowns.
- Update task tracking records before/after CLI or Skill version, package source/ref, L0/L1/template hashes, local drift, post-update revalidation, and migration/fix needs.
- Work task tracking records user context package source/ref, L0/L1 hashes, validation result, and whether any long-term context candidate exists.
- Review task tracking records checked entrypoints, layer files, status findings, blockers, validation/read-only commands, and whether repair is needed.
- Do not promote a one-off workaround into L0/L1/L2/L3 without source, scope, validation, conflict/risk judgment, model review, and owner approval.
- When `是否可写入长期上下文：是`, model review and owner or human approval must be concrete; missing, pending, or no-approval-needed values make `review --task` incomplete.
- If task tracking is incomplete, keep it as a candidate and report it as not authoritative.

## Review Mode

For context health or routing review:

```powershell
aiflow context status <target>
aiflow context review <target> --json
```

Then inspect:

- Root `AGENTS.md` exists and points to `.aiflow/context/AGENTS.md`.
- `.aiflow/context/manifest.json` scope matches the target type.
- L2/L3 templates and L0/L1 layers exist in the user cache.
- User manifest CLI/Skill versions, L0/L1 hashes, L2/L3 template hashes, and target userContext snapshot are current.
- Project scope has a confirmed `Project type`; `待确认` or target manifest mismatch is a blocker.
- L3 contains project-specific facts, not workspace facts.
- L2 contains workspace-shared facts, not single-project details.
- Development paradigm routing is traceable to L1 and task-start declarations.
- Task tracking entries use per-task folders and contain the compact four-section structure.
- Missing facts are marked as missing or `待确认`, not treated as defaults.

Review mode is read-only for target facts, source code, and long-term context files except for the required task tracking and `08-任务跟踪/00-索引.md` update. Report blockers first. Do not repair findings unless the user asks for repair.

## Final Response

Keep the final response short and evidence-based:

- Target root and detected scope.
- Context entrypoints/layers read.
- Interaction mode and development paradigm chosen.
- Files changed.
- Commands/tests run and results.
- Context candidates or task tracking entries created, or why none were needed.
- Missing context, conflicts, or human decisions still required.
