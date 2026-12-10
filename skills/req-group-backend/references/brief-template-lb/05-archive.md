# 阶段 5：Archive（归档）

> 目标：把已验证的需求收口，沉淀长期文档，留下可追溯记录。
> 门禁：G5 —— 验证通过、目录已归档、长期文档已同步、MR 已引用归档路径。

归档不是"把文件挪走"，而是**把本次行为变化沉淀进团队长期可读的文档**，
让下一次需求能直接查到"当时怎么定的、为什么这么定"。

---

## 1. 归档前检查

- [ ] G4 已通过，`verify.md` 结论为"通过"或"有条件通过且风险已接受"
- [ ] `plan.md` 所有任务已勾选
- [ ] 验收标准追溯表中无 ❌
- [ ] 需求文档中没有 `TODO` / `TBD` / 占位符
- [ ] 代码改动已提交（或确认只差本次提交）
- [ ] 没有把本地配置、密钥、临时文件混进提交

```bash
git status
rg -n "TODO|TBD" docs/changes/<id>/
```

---

## 2. 归档操作

```bash
mkdir -p docs/changes/archive
git mv docs/changes/<id> docs/changes/archive/YYYY-MM-DD-<id>
```

未纳入 git 的文件用 `mv`。

归档后的目录：

```
docs/changes/archive/YYYY-MM-DD-<id>/
├── requirement.md    # 需求、现状链路、改动面、验收标准
├── plan.md           # 技术方案、决策、任务（全部勾选）
└── verify.md         # 编译/分层/追溯结果
```

如果小需求只写了 `plan.md`，归档目录里只有这一份也可以。

**不要**回头修改已归档目录的内容。它是一次决策的快照。

---

## 3. 归档后检查

```bash
ls docs/changes/archive/YYYY-MM-DD-<id>/
ls docs/changes/
```

- [ ] 目录名为 `YYYY-MM-DD-<id>`
- [ ] `docs/changes/` 下不再有该需求目录
- [ ] `verify.md` 存在且结论明确
- [ ] `plan.md` 任务全部勾选

---

## 4. 长期文档同步

归档目录是历史快照；**长期文档**才是后续开发会读的内容。按实际改动同步：

| 文档 | 何时更新 |
|---|---|
| `docs/` 下已有方案文档（如 `「开发方案」OfferClaw自动投递模块-2026.07.md`） | 方案有变化时补充结论 |
| 接口文档（Confluence / `gen-api-doc` 产物） | 新增或修改 Thrift 接口时 |
| 配置说明（Apollo key、默认值、负责人） | 新增配置项时 |
| DDL / 表设计说明 | 建表、加字段、加索引时 |
| README / 部署说明 | 启动方式、依赖、任务配置变化时 |

规则：

- 只沉淀**稳定结论**，不要把过程讨论、临时方案搬进长期文档。
- 没有对应长期文档时不必强行新建；`archive/` 下的记录已足够追溯。
- 文档里的术语要与代码一致（类名、表名、字段名）。

---

## 5. MR 检查清单

MR 标题建议：`feat(<domain>): <一句话业务变化>`

MR 描述必须包含：

```markdown
## 需求
- 变更记录: `docs/changes/archive/YYYY-MM-DD-<id>/`
- 关联需求/缺陷：

## 改动
- api：
- base：
- 配置：
- DDL：

## 验证
- 编译：
- 分层检查：
- 运行时验证：

## 风险与回滚
- 风险：
- 回滚步骤：
```

检查：

- [ ] MR 引用了归档路径
- [ ] 没有提交本地环境配置、密钥、临时文件
- [ ] 没有修改自动生成区块（buildscript 文件头）
- [ ] DDL 变更单独说明，并附执行顺序
- [ ] 配置变更单独说明，并附默认值/回滚值

---

## 6. 归档后需求又变了怎么办

不要改已归档目录。新建一个需求目录：

```bash
mkdir -p docs/changes/<new-id>
```

在 `requirement.md` 里引用旧记录：

```markdown
## 背景

补充 `<old-id>` 未覆盖的场景：...
旧记录：`docs/changes/archive/YYYY-MM-DD-<old-id>/`
```

这样演进有完整历史链，不会出现"偷偷改旧文档"。

如果只是小修（typo、日志文案），按第 0 节直接改，不必新建目录。

---

## 7. G5 检查清单

- [ ] `verify.md` 结论为通过或有条件通过
- [ ] 目录已移动到 `docs/changes/archive/YYYY-MM-DD-<id>/`
- [ ] 归档目录内容完整（`requirement.md` / `plan.md` / `verify.md`）
- [ ] 长期文档已按需更新（方案/接口/配置/DDL）
- [ ] MR 已引用归档路径
- [ ] 配置/DDL/回滚信息已交代
