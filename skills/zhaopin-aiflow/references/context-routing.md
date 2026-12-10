# AIFLOW Context Routing

Use this reference when an AIFLOW task needs precise context routing, initialization decisions, existing tool-context harvesting, development paradigm routing, or context update placement.

`context/layer/README.md` is the source design for the four-layer governance model. This reference operationalizes that design for agents using installed AIFLOW context.

The AIFLOW source repository is a distribution source for CLI, Skill, and `context/layer` materials, not proof of target initialization. If the source repository itself is used as an AIFLOW target, initialize and verify it like any other target before Work, Review, or Context-update mode.

## Governance Flow

- **Forward propagation**: route from the target `AGENTS.md` into `.aiflow/context/AGENTS.md`; read L3 project facts first, add L2 workspace facts only for shared or cross-repo tasks, add L1 engineering baselines for standards/paradigms/templates/skills, and always apply L0 safety, permission, confirmation, verification, and reporting constraints.
- **Reverse propagation**: after each init, update, or work task, record evidence and decide whether any long-term context candidate exists. Do not write task lessons directly into L0/L1/L2/L3 as authoritative facts.
- **Evaluation feedback**: use validation failures, review comments, owner feedback, missed context, stale facts, route ambiguity, and model capability gaps to create candidates or route fixes.
- **Candidate pool**: unresolved or not-yet-approved items stay under `08-任务跟踪/` as candidates until periodic or incident-triggered review.
- **Write gate**: promotion into long-term context needs source evidence, applicability scope, conflict and drift analysis, validation evidence, model review, and owner approval.
- **Target model adaptation**: when model generation or capability tier changes, review affected layers only; create candidates for rules that became unclear, too detailed, too weak, or unstable.

## Entry Chain

Start from the target root:

1. `AGENTS.md`
2. `.aiflow/context/AGENTS.md`
3. `.aiflow/context/manifest.json`
4. Routed L3/L2 local context files
5. User cache under `<user-home>/.aiflow/context` for L0/L1 and L2/L3 templates

Root `AGENTS.md` is mandatory for AIFLOW mode. If missing, initialize the target so the CLI creates it. If it already exists, preserve user content and update only the AIFLOW managed block.

Do not continue to Work, Review, or Context-update mode until the target is fully initialized and verified. A complete initialization requires user-level L0/L1 layers, user-level L2/L3 templates, a user manifest whose CLI/Skill versions and hashes match local files, root `AGENTS.md`, `.aiflow/context/AGENTS.md`, `.aiflow/context/manifest.json`, a manifest scope of `project` or `workspace`, current target userContext snapshot, confirmed `Project type` for project scope, evidence-backed local context facts, and `target.taskTracking.complete=true` with task tracking directories indexed by `08-任务跟踪/00-索引.md`. A target that only contains copied placeholder templates is not initialized.

For project scope, root `AGENTS.md` must also contain `Project type`. If it is missing, `待确认`, or different from the target manifest, ask the user to confirm the L1 engineering standard type before treating initialization as complete or applying engineering standards, then update that line in the project root `AGENTS.md` and sync the same value to `.aiflow/context/manifest.json`.

The root `AGENTS.md` AIFLOW managed block is the only part AIFLOW may rewrite. It must be bounded by `<!-- aiflow:context:start -->` and `<!-- aiflow:context:end -->`, state the local scope, local entry, user context location/version, Project type for project scope, L0/L1 entries, L2/L3 routing summary, and task tracking location.

## Manifest And Version Routing

User manifest:

- Path: `<user-home>/.aiflow/context/manifest.json`.
- Records schema/tool/scope, CLI and Skill version, source type, package path, ref, fetchedAt, L0/L1 content hashes, and L2/L3 template hashes.
- The AI should use `aiflow context update --check --json` to compare `cliPackage` against the npm registry latest version and compare local cache against the packaged L0/L1/template materials from the installed CLI. External source, branch, or bundle inputs are not part of the update flow.

Target manifest:

- Path: `<target-root>/.aiflow/context/manifest.json`.
- Records target scope, CLI and Skill version, Project type when relevant, and the user context package source/ref/hash snapshot used for initialization or latest update revalidation. For project scope, `Project type` must match the root `AGENTS.md` managed block.
- When user context changes, revalidate and update only the manifest userContext snapshot and root AGENTS managed block unless the user confirms a L2/L3 fact migration.

## Scope Detection

For every uninitialized target, scope confirmation is mandatory before initialization. The AI should analyze before asking, report the recommended scope, confidence, evidence, and risk, then wait for the user to confirm `project` or `workspace` before running `aiflow context init`.

| Signal | Recommended Scope |
| --- | --- |
| Multiple independent Git repositories, independently released services or SDKs, shared platform ownership, cross-project contracts, unified workspace release/observability paths, or explicit multi-service/shared SDK/unified release language | `workspace` |
| One repository, one root build/release authority, one owner or delivery stream, root README/source/test/release files, no multi-repo or independently released project signs | `project` |
| Maven/Gradle multi-module, parent POM, Gradle `include`, or several modules under one Java repository | project-complexity signal; default recommendation should remain `project` unless there is separate evidence for workspace scope. |

Do not equate a Java multi-module repository with an AIFLOW workspace. AIFLOW workspace means L2 shared context across several projects or repositories; a single Java repository with modules normally belongs in L3 Project context.

## Initialization Discovery

Before writing `.aiflow/context`, inspect the target as evidence:

| Source | How to Use |
| --- | --- |
| `AGENTS.md` | Preserve existing user/project instructions; add or update only the AIFLOW managed block. |
| `CLAUDE.md`, `GEMINI.md`, `.github/copilot-instructions.md` | Extract stable project conventions, commands, safety boundaries, and validation hints. |
| `.cursor/`, `.codex/`, `.qoder/`, `.agents/` | Treat as existing agent-tool context. Use it as evidence for AI-filled L2/L3 facts when supported, but do not make these AIFLOW-managed paths. |
| `README*`, build files, package manifests, CI files | Use for project identity, tech stack, commands, test/build entrypoints, and ownership hints. |
| Real directory scan and Git metadata | Use for directories, module boundaries, repository identity, generated/read-only paths, and workspace membership hints. |

Rules:

- Never overwrite existing tool-specific context during AIFLOW init.
- Do not blindly copy tool-specific prompts into `.aiflow/context`; summarize stable facts and keep uncertain content as `待确认`.
- Do not copy secrets, tokens, private keys, local credentials, or machine-specific absolute paths into L2/L3 templates.
- In an empty project, existing agent-tool directories can be the best available source, but they remain evidence, not authority by themselves.
- CLI init must not hydrate L2/L3 files with inferred facts. It copies templates, writes entrypoints/manifests/task tracking, then the AI fills L2/L3 facts from available evidence.
- AI must fill facts that can be inferred from available evidence, summarize those conclusions for user confirmation, and keep blocking facts as `待确认` until answered. If core identity, directory facts, validation entrypoints, release/safety boundaries, or workspace scope cannot be inferred, ask the user for confirmation before treating initialization as complete.
- Keep initial fact hydration separate from long-term candidate promotion: initial fact hydration happens after CLI scaffold to make the target's copied L2/L3 facts usable, while long-term candidate promotion happens after task tracking review and approval before changing authoritative L0/L1/L2/L3 content.

## Layer Responsibilities

| Layer | Use For | Do Not Put Here |
| --- | --- | --- |
| L0 Global | AI behavior, interaction mode, permissions, high-risk confirmation, verification/reporting rules. | Language-specific engineering facts, project commands, service relations. |
| L1 Infrastructure | Engineering standards, development paradigms, delivery templates, reusable methods, shared skills, common CLI guidance. | Service names, environment URLs, project-only commands, project release steps. |
| L2 Workspace | Multi-repo relations, shared platforms, common SDKs, cross-project contracts, shared validation/release/observability paths. | Single-project directories, business rules, endpoint field details, project-only tests. |
| L3 Project | Project facts, module boundaries, contract authority, verification commands, safety boundary, release entrypoint, project skill routing. | Global behavior rules, shared platform defaults, workspace-wide facts. |

Conflict rule: L0 safety, permission, high-risk, verification, and reporting rules win first. Within that boundary, more specific facts win: L3 project facts over L2/L1 defaults, and L2 shared facts over L1 generic guidance. If specificity and evidence do not resolve the conflict, stop and explain the conflict instead of guessing.

## Development Paradigm Routing

Route in this order:

1. User explicitly specified paradigm.
2. Target project/workspace context specifies a paradigm.
3. L1 development-paradigm routing matches the task signal.
4. Default to the L1 fallback, usually `Superpowers standard`.

Interaction mode is chosen from L0 before choosing the paradigm. The task-start declaration must be visible to the user for non-trivial work. For task tracking entries, retain only the compact execution declaration: `交互模式、开发范式、选择依据`.

## Project Routing

For a single project task, read L3 first:

- `00-项目索引.md` for project identity, owner, workspace, project type, tech stack, status.
- `01-项目定位与职责边界.md` for project responsibility and upstream/downstream impact.
- `02-目录结构与模块职责.md` for editable/read-only/generated directories.
- `03-契约权威源.md` for API, events, DDL, config, state machines, errors, and docs authority.
- `04-验证运行与排障入口.md` for build, test, run, health, logs, metrics, trace.
- `05-安全边界与敏感信息.md` for credentials, production data, permissions, external systems.
- `06-发布与回滚入口.md` for release, AI-executable range, approvals, rollback.
- `07-AI技能路由.md` for project-specific AI skills.
- `08-任务跟踪/AGENTS.md` for context update candidates and task tracking rules; `08-任务跟踪/00-索引.md` is only the task tracking index.

## Workspace Routing

For a multi-repo or shared-platform task, read L2:

- `00-工作区索引.md` for workspace scope, repository list, owner, facts, status.
- `01-仓库关系与职责边界.md` for repo responsibilities and dependency boundaries.
- `02-公共平台与基础设施.md` for middleware, config, registry, gateways, cache, messaging, storage.
- `03-公共组件与 SDK.md` for shared SDKs, recommended versions, compatibility, deprecation, upgrade validation.
- `04-发布与回滚入口.md` for unified release platform, approvals, task tracking, rollback.
- `05-跨项目契约与调用关系.md` for cross-project contracts, authorities, ownership, impact.
- `06-验证观测与排障入口.md` for shared validation, observability, incident/debug entrypoints.
- `07-AI技能路由.md` for workspace-shared AI skills.
- `08-任务跟踪/AGENTS.md` for workspace-level context update candidates and task tracking rules; `08-任务跟踪/00-索引.md` is only the task tracking index.

## Initialization Commands

These commands are AI/Skill tooling, not the primary user interface. Users normally trigger the `aiflow` skill and confirm decisions; the AI runs these commands from a shell after setting the target directory explicitly:

```powershell
aiflow context status <target>
aiflow context review <target> --json
aiflow context review <target> --task <returned-task-id> --json
aiflow context update --check --json
aiflow context update
aiflow context update --target <target>
aiflow context init <project-root>
aiflow context init workspace <workspace-root>
aiflow context task-tracking <target> --task <task-id> --topic <topic> --json
aiflow context clean <target> --range <project|workspace|user|all> --dry-run --json
aiflow context clean <target> --range <project|workspace|user|all> --yes --plan-id <dry-run-planId> --json
```

Use `--dry-run` before writing if the directory has existing `.aiflow/context`, existing agent-tool context, uncertain target root, or possible scope conflict.

Use `context clean` only when the user asks to remove AIFLOW context, when the AI has already determined that the previous scaffold was written to the wrong target or wrong scope, or when the user-level cache must be reset. Always run the dry-run form first, check that planned paths match the requested level, and pass the returned `planId` to the write command with `--yes --plan-id <dry-run-planId>`. The write command recomputes the plan and refuses if the plan changed. `--range project` cleans the target project `.aiflow/context` and root `AGENTS.md` AIFLOW managed block; `--range workspace` cleans the target workspace `.aiflow/context` and root managed block; `--range user` cleans `<user-home>/.aiflow/context`; `--range all` cleans target project/workspace context, root managed block, and user-level cache. `--range` is cleanup level only; it does not validate or confirm the target project/workspace scope. `project` and `workspace` must refuse when the target context path equals the user cache; use `user` or `all` when user cache deletion is intended. Cleaning does not preserve task completion and must be followed by fresh scope confirmation, init, fact fill, task tracking, status, and review before any AIFLOW work continues.

Initialization counts as the first task for an AIFLOW target. The init task tracking and `08-任务跟踪/00-索引.md` row are required even when the CLI only scaffolded templates and the AI still needs to fill facts.

After CLI init, treat the target as scaffolded but not complete. The AI must fill the copied L2/L3 templates from fact sources, sync Project type for project scope, write/update task tracking, then run `aiflow context status <target>` and `aiflow context review <target> --json` again. For the init/fill task tracking, also run `aiflow context review <target> --task <returned-task-id> --json`, where the returned task id is the timestamped value from `context task-tracking --json`. If review does not return `complete=true`, or status does not report all four layer inputs, user manifest version/hash consistency, local target entrypoints, target userContext snapshot, Project type confirmation for project scope, `target.taskTracking.complete=true`, and context facts as complete, stop and report the blocker instead of continuing the AIFLOW task.

For an AIFLOW update request, check `cliPackage` npm registry latest version, Skill version, and packaged L0/L1/template version first with `aiflow context update --check --json`, summarize all results, and ask once before updating. After confirmation, run update with `--target` for the active initialized project or workspace, then re-run status and review. The update task tracking must capture before/after version/hash/package-source data and post-update revalidation.

`aiflow context update --check` 会先返回 CLI 包版本、Skill 版本和包内材料差异，再异步触发 CLI npm 包自动更新。该异步更新只影响全局 CLI 包，不会自动刷新用户级或目标 `.aiflow/context`。需要更新上下文缓存时，仍按确认后的 `aiflow context update` 流程执行。

## Context Candidate Placement

Place candidates at the lowest layer where the fact is stable:

- One project only: L3.
- Several projects in one workspace: L2.
- Several workspaces or reusable engineering guidance: L1.
- AI behavior, interaction mode, permission, risk confirmation, or reporting rule: L0.

Every AIFLOW mode task, including init, update, work, and review, must write or update task tracking and register the task in `08-任务跟踪/00-索引.md`. Prefer `aiflow context task-tracking <target> --task <task-id> --topic <topic> --json` to create or update the task tracking file and index, then fill the generated file with concrete task facts. Every task tracking directory must use `YYYYMMDD-HHMMSS-任务标识-简短主题`; if the input `--task` does not include that prefix, the CLI adds it and returns the actual taskId. After filling it, run `aiflow context review <target> --task <returned-task-id> --json`; the task remains incomplete while the task tracking body still contains generated AI placeholders. Do not write long-term context without evidence:

- execution declaration: interaction mode, development paradigm, selection basis
- source evidence
- affected scope and non-applicable boundary
- validation result and unverified items
- conflict/risk judgment
- model review: accurate, necessary, executable, and conflict-free
- owner or human approval when required
- for init: scope analysis, confirmation/correction, written files, user manifest version, Project type, unknowns
- for update: before/after CLI/Skill version, package source/ref, L0/L1/template hash, local drift, revalidation result, migration needs
- for work: user context package source/ref, L0/L1 hashes, validation result, and `是否可写入长期上下文：否` when no candidate exists
- for review: checked entrypoints, layer files, status findings, blockers, validation/read-only commands, and whether repair is needed
- When `是否可写入长期上下文：是`, model review and owner or human approval must be concrete; missing, pending, or no-approval-needed values make `review --task` incomplete.

If task tracking is incomplete, keep the item as a candidate in `08-任务跟踪/` and report it as not yet authoritative. After creating or updating task tracking, update `08-任务跟踪/00-索引.md`; keep generation rules in `08-任务跟踪/AGENTS.md`, not in the index. Status and revalidation must treat task tracking as incomplete when `08-任务跟踪/00-索引.md` is missing, when task tracking directory is not indexed, when an index row points to a missing task tracking file, or when the task tracking body still contains generated placeholders such as `待 AI 填写`, `变更前/变更后：待 AI 根据本次任务事实补充`, or `是否可写入长期上下文：待确认`.
