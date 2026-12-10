# 团队约定配置（team_profile）

## 目录

- [覆盖优先级](#覆盖优先级)
- [可覆盖的键](#可覆盖的键)：`wiki` / `apollo` / `xxljob` / `repo` / `observability`
- [三条硬约束](#三条硬约束)
- [示例](#示例)
- [测试隔离](#测试隔离)

域名、平台地址、仓库文件形态、日志与看板深链这些**因团队而异的约定**集中在
统一配置 `~/.zhaopin/team-config.yaml` 的 `gen_release_steps` 节，由
`scripts/team_profile.py` 经 `~/.zhaopin/team_config.py` 读取（配置缺失即报错退出，
无硬编码回退；环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径）。当前配置值为原猎头团队
参考值（AI 项目研发组接手后按本项目补充，未补充前保持原值），**不做任何覆盖时行为与解耦前一致**。

其他团队复用本 skill 时，只需覆盖与自己团队不同的键，其余继承统一配置默认值。

## 覆盖优先级

由高到低，只写要改的键：

1. `GEN_RELEASE_STEPS_PROFILE=/path/to/profile.json` — 环境变量显式指定路径
2. `~/.zhaopin/team-profile.json` — 用户级配置，自动发现
3. 统一配置 `gen_release_steps` 节 — 默认值来源（无硬编码回退）

查看当前生效值与告警：

```bash
python3 "$SKILL/scripts/team_profile.py" --print
python3 "$SKILL/scripts/team_profile.py" --print --profile /path/to/profile.json
```

## 可覆盖的键

下表「默认值」即统一配置 `gen_release_steps.<节>.<键>` 的当前值；改统一配置即可调整默认行为。

### `wiki`

| 键 | 默认值 | 用途 |
|----|--------|------|
| `base_url` | `https://wiki.zhaopin.com` | Confluence 站点根，publish.py 发布与 wiki_user.py 解析都基于它拼 URL |
| `credential_path` | `~/.zhaopin/credential` | Basic Auth 凭证文件，内容为 `用户名:密码` |

### `apollo`

| 键 | 默认值 | 用途 |
|----|--------|------|
| `pre_host` | `http://z-apollo-configservice-pre.zpidc.com` | Apollo config-service 只读地址，**固定预上线** |
| `default_cluster` | `default` | `--cluster` 未指定时的缺省集群 |
| `secret_path` | `~/.zhaopin/apollo_secret` | 访问密钥文件，仅当环境启用密钥时需要 |

### `xxljob`

| 键 | 默认值 | 用途 |
|----|--------|------|
| `pre_host` | `https://xxljob-admin-pre.zhaopin.com` | XXL-JOB admin 只读地址，**固定预上线** |
| `sso_login_url` | `https://zpsso.zhaopin.com/login` | SSO 登录入口 |
| `zsg_next_jump_url` | `https://zsg.zhaopin.com/nextJump.html` | SSO 登录后的跳转中继 |
| `credential_path` | `~/.zhaopin/credential` | SSO 登录用的账号密码，与 wiki 同源 |

### `repo`

代码仓库里的文件形态约定，collect_diff.py 用它们在工程里定位信息：

| 键 | 默认值 | 用途 |
|----|--------|------|
| `default_target` | `origin/master` | diff 的目标分支缺省值 |
| `xxljob_app_name_key` | `zhaopin.xxljob.app-name` | 从配置文件里取 XXL-JOB 执行器 app_name 的键名 |
| `log_config_glob` | `**/log4j2*.xml` | 日志配置文件位置，用于推导部署 app_name |
| `app_properties_glob` | `**/META-INF/app.properties` | 部署元信息文件位置 |
| `api_artifact_suffix` | `-api` | 上游依赖里识别 API 构件的后缀 |
| `prod_env_keyword` | `prod` | 路径里含该关键词即判定为生产环境配置，用于排序时把生产配置排在后面 |

### `observability`

「五、可用性保障方案」表格里日志与看板深链的拼法：

| 键 | 默认值 | 用途 |
|----|--------|------|
| `kibana_base_url` | `https://team-public.dev.zhaopin.com/app/kibana` | Kibana 站点根 |
| `log_index_prefix` | `logstash-` | 索引名前缀，与部署 app_name 拼成完整索引 |
| `grafana_base_url` | `https://grafana.zhaopin.com` | Grafana 站点根 |
| `grafana_dashboard_uid` | `pnx2KLxmk` | 看板 UID（原团队参考值，按本项目补充） |
| `grafana_dashboard_slug` | `app-center` | 看板 URL 里的可读段，只影响观感不影响跳转（原团队参考值，按本项目补充） |
| `grafana_environments` | `["docker-b", "docker-a"]` | **列表**，几个环境就渲染几条深链；顺序即渲染顺序 |

## 三条硬约束

- **配置文件不得放在 skill 安装目录内**：`install.sh` 每次安装都会先清空安装目录，
  放在里面的自定义配置会被抹掉。只放 `~/.zhaopin/`，或用
  `GEN_RELEASE_STEPS_PROFILE` 指向任意路径。
- **不提供环境维度**：`DEFAULTS` 里没有、也 MUST NOT 出现 `env` / `environment` /
  `profiles` / `qa` / `prod` / `pre` / `stage` 这类按环境分组的键。平台环境已在代码里
  锁死（Apollo、XXL-JOB 与数据库三处都只查 PRE，数据库经 DBServe 只读通道），给一个
  「能切生产」的配置出口比不给更坏——它会让人以为切环境是常规操作。
- **配置错误只告警不中断**：用户覆盖文件的未知键、类型不符、空值一律告警后回落到
  统一配置默认值，退出码仍为 0。告警写 stderr，会一并出现在 Step 7 报告里。以 `_path`
  结尾的键会自动 `expanduser`。统一配置本身缺失或缺键则按读取器约定报错退出。

## 示例

只改看板与日志站点，其余继承默认：

```json
{
  "observability": {
    "kibana_base_url": "https://logs.example.com/app/kibana",
    "grafana_base_url": "https://grafana.example.com",
    "grafana_dashboard_uid": "abc123",
    "grafana_environments": ["az-1"]
  }
}
```

## 测试隔离

`load(ignore_files=True)` 会跳过环境变量与用户目录的自动发现，只用统一配置默认值。
单元测试 MUST 用它，否则用例结果会取决于开发机上是否恰好存在
`~/.zhaopin/team-profile.json`。
