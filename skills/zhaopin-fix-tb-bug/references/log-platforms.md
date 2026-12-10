# Kibana 日志平台 Index 定位指南

index 运行时经 KibanaGuider / 统一配置获取，不维护静态快照。
KibanaGuider 地址来自统一配置 `urls.kibana_guider`（读取器 `~/.zhaopin/team_config.py`），实时查询：`$(python3 "$HOME/.zhaopin/team_config.py" get urls.kibana_guider)?q=<服务名/关键词>`，返回匹配的 team + index pattern + Kibana 链接。

## 链接模板

将 team 与 index参数 代入（index参数 为 KibanaGuider 返回的 index pattern 或 UUID）：

```
https://{team}.dev.zhaopin.com/app/kibana#/discover?_g=()&_a=(columns:!(_source),index:'{index参数}',interval:auto,query:(language:lucene,query:''),sort:!('@timestamp',desc))
```

## 工程名 → Index 匹配规则

已知工程名（Git 仓库名）时，按此规则在 KibanaGuider 结果中定位日志 index。

**归一化**（比较前对双方执行）：

- Index：去掉 `logstash-` 前缀、去掉 `-*` 及日期后缀，得到「index 主体」
- 工程名与 index 主体：转小写，按 `-` 分段

**逐级放宽匹配**（命中即停，进入消歧）：

| 级别 | 规则 | 示例 |
|------|------|------|
| L1 精确 | index 主体 == 工程名 | `java-a-jobhunt-hero` ↔ `logstash-java-a-jobhunt-hero-*` |
| L2 前缀 | index 主体以工程名开头，多出的尾段为模块名或末段重复 | `java-a-jobhunt` ↔ `logstash-java-a-jobhunt-hero-*` |
| L3 简写/变体 | 见下方三条简写规则，任一命中即算 | `b-login-web` ↔ `logstash-nodeserver-b-login-web-*` |
| L4 关键词兜底 | 取工程名最具区分度的 1~2 段（去掉 `api`/`web`/`service`/`impl`/`admin` 等通用后缀段）做子串搜索 | `java-a-jobhunt-hero` → 搜 `jobhunt-hero` 或 `jobhunt` |

**简写规则（L3）**：

1. 技术栈前缀等价互换：`node` / `nodeserver` / `nodeapiserver` 视为同一前缀（前端工程可能同时命中多个，取日志量正常的 `nodeserver` 优先）；工程名未带技术栈前缀时，允许 index 补上 `java`/`go`/`iis`/`nodeserver` 任一前缀再比
2. 去连字符拼接等价：分段拼接后相等视为同段，如 `clue-management` ≈ `cluemanagement`
3. 有序子序列：工程名各段按原顺序出现在 index 分段中即命中，允许 index 中间多插入域/团队段，如 `jobhunt-hero` ↔ `logstash-java-a-jobhunt-hero-*`

**消歧与校验**：

- 命中多条时排序：技术栈一致 > 业务域（team）与 bug 所属业务一致 > 分段差最少；仍不唯一 → 列表请用户指认
- 命中结果与工程技术栈矛盾（如 Java 工程命中 `nodeserver` index）→ 直接丢弃该命中
- L1~L4 全部落空 → 用 KibanaGuider 实时查（地址取统一配置 `urls.kibana_guider`，`?q=<关键词>`）；仍查不到 → 请用户提供 index，并建议把日志入口补充进 SKILL.md Step 3 的日志入口表