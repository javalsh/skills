# ZPFE API 工程封装方式总览（locate-api-source 参考）

> 注明：本文所述工程为**其他团队前端工程参考**（求职侠项目本身为 Java 后端工程，无 ZPFE 前端 API 工程）；工程注册表以统一配置 `locate_api_source.projects` 为准，未在注册表中的工程仅作封装模式参考。

本文件说明各 ZPFE API 工程的**后端请求封装方式**，供定位到 entry 之后继续追踪"该入口请求了哪些后端接口"使用。机器可读的工程注册表（host/root/GitLab/分支）见统一配置 `locate_api_source`（`~/.zhaopin/team-config.yaml`），此处只讲封装模式与追踪方法。

## 通用约定

- 工程均为 `@zpfe/api` 脚手架 Node BFF：`entries/` 下每个文件夹是一个 HTTP 接口入口，文件夹名用 `.` 分隔，实际请求路径为 `host + zpfe-config.js 的 url.root + 文件夹名（. 换成 /）`。
- 入口文件固定为 `index.js` 或 `index.ts`，导出 `GET/POST/PUT/DELETE(ctx)` 处理器；部分工程入口旁有 `_schema.js/_schema.ts`（GraphQL 形式）或 `Result.js`（出参结构）。
- `import env from 'env'` 是脚手架注入的多环境配置模块（对应 `env/local.json|qa.json|pre.json|production.json`），后端地址一律从 env key 取。
- 预发与生产地址：zpfe-config.js 中 `env.pre.host` 与 `env.production.host`，二者加上 `url.root` 即完整请求地址前缀。
- 分支约定：绝大多数工程同时有 `master` 与 `pre` 分支（个别工程只有其一，见统一配置 `locate_api_source.projects` 的 `branches`）。本地没代码时用 `lookup.py --remote --branch master|pre` 从 GitLab clone 后查询。

## 封装模式分类

| pattern | 特征 | 追踪后端接口的方法 |
|---|---|---|
| `common-graphql-http` | `common/graphql`（createSchema/execute）+ `_schema.(js|ts)`，真正的后端调用在 `_schema` 的 `resolve` 里 | 读 `_schema` 的 `resolve`：`post/get(ctx, '<path>', ...)` 相对路径 + `common/http` 的 baseURL（env key），或 `${env.xxx}/path` 模板串绝对 URL |
| `api-functions` | `api/`（或 `api/index*.js`）把每个后端接口封装成具名函数，entry 只调函数 | 顺着 entry 的 import 找到 `api/` 下对应函数，函数体内是 `env.xxx` 拼的完整 URL 或 `get/post` |
| `shared-const-axios` | `shared/*-api.ts`（或 shared/api.ts）集中导出 URL 常量（env key 拼好），entry 裸 `import axios` 调用 | 顺着 entry import 的常量名，去 `shared/*-api.ts` 查该常量的定义（`${envKey}/path`） |
| `mixed-env-axios` | 无统一封装，entry 内 `import { xxx } from 'env'` + axios 或 `utils/request` 直拼 URL | 直接看 entry 内的 URL 模板串 |
| `server-actions` | `server/<业务域>/index.ts` 定义 urls + actions（get/post），entry 调 actions | 顺着 entry import 去 `server/<域>/index.ts` 查 `urls` 定义（`${env.gateApi}/...`） |
| `core-graphql` | `core/http` + `@zpfe/graphql-helper` + `core/service/<域>/<动作>.ts`，入口是 GraphQL Schema | 读 `core/service/<域>/*.ts`，动作函数体内是 `core/http` 的 post/get + env key 拼 URL |
| `proxy` | 通用透传代理：entry 从 `?url=` 取路径拼 env 域名后 axios 转发 | 直接看 entry 的 env key 拼接 |
| `skeleton` | 脚手架示例，未接后端 | 无 |

## 各工程说明

### nodeapi-crm-hunter-bapi（卓聘 BPC 端，374 entry）
- host：`zhuopin(-pre).zhaopin.com`，root `/api/`；GitLab `rpo/nodeapi-crm-hunter-bapi`；master+pre
- 模式：`common-graphql-http`。约 99% entry 是 `index.js + _schema.js` 的 graphql 形式；默认 baseURL=env.highpin（crm-highpin-recruit.zpidc.com/recruit）；另有约 1/4 entry 在 resolve 里用 `${op}/${hapi}/${paymentApi}/${bapi}` 等 env 绝对 URL 直连其他后端；少量纯 http 模式（index.js 直接 post/get）
- env 主要后端 key：`highpin`、`bapi`、`passportApi`、`hapi`、`rpo`、`sxh`、`hpc`、`rd6`、`op`、`newhighpin`、`bus`、`salaryReportApi`、`paymentApi`、`statisticsApi`
- 追踪：看 `_schema.js` 的 resolve 内 post/get 路径与 `${env.xxx}` 前缀

### nodeapi-crm-r-api（卓聘 R 端，430 entry）
- host：`r(-pre).zhaopin.com`，root `/zphunter/api/`；GitLab `rpo/nodeapi-crm-r-api`；master+pre
- 模式：`common-graphql-http`（98%）。默认 baseURL=env.h（crm-highpin-hunter.zpidc.com/hunter）；少数 resolve 用 `${rpo}/${localApi}` 等绝对 URL；http 函数支持 optsConfig（下载）
- env 主要后端 key：`h`、`orgapi`、`localApi`、`bapi`、`passportApi`、`rpo`、`sxh`、`rd6`、`hzhaopin`、`storage`、`crmApi`、`statisticsApi`

### nodeapi-crm-kankan-api（看看 CRM 端，253 entry）
- host：`kankan(-pre).zhaopin.com`，root `/api/`；GitLab `CRM/nodeapi-crm-kankan-api`；master+pre
- 模式：`common-graphql-http`（TS）。默认 baseURL=env.kankan（crm-highpin-hunter.zpidc.com/hunter）；`common/http/index2.ts` 为 60s 超时变体（仅 aiAnalysis.analyze 用）；少数 entry 用 `${env.rpo}`、`${env.kankan}` 前缀
- env 主要后端 key：`kan`、`kankan`、`hunter`、`rpo`、`storage`、`payment`

### rpo-api（启明 RPO 管理端，1168 entry）
- host：`qiming(-pre).zhaopin.com`，root `/api/`；GitLab `rpo/rpo-api`；master+pre
- 模式：`common-graphql-http`（88%）。默认 baseURL=env.rpo（crm-rpo-rpo.zpidc.com）；显著特点是大量 resolve 用 `${brpo}/${bapi}/${hunter}/${zporderapi}` 等 env 绝对 URL + 手动拼 bapi 风格 headers；http 封装含 getUnique/postUnique 并发合并
- env 主要后端 key：`rpo`、`bapi`、`brpo`、`aiService`、`qiming`、`qimingApi`、`qimingOpenApi`、`gw`、`innerLogin`、`itService`、`openApi`、`hunter`、`zporderapi`、`hunterapi`、`gpt`、`storage`、`highpinStatistics`

### rpo-api-open（启明开放/轻应用，104 entry）
- host：`qiming-open(-pre).zhaopin.com`，root `/api/`；GitLab `rpo/rpo-api-open`；master+pre
- 模式：`common-graphql-http`（86%）。默认 baseURL=env.rpo；约 74 个模板串 URL 几乎全走 `${bapi}/brpo/...` 直连 bapi 网关；`/rpo/ydl` 开头特殊放行不带 Authorization
- env key 同 rpo-api

### rd6-api（人才测评 6.0，1172 entry，全 TS）
- host：`rd6(-pre).zhaopin.com`，root `/api/`；GitLab `RD/rd6-api`；master+pre
- 模式：`common-graphql-http`（近 100%）。**完全统一**：baseURL 唯一指向 env.bapi（b-bapi-bapi.zpidc.com），resolve 内全部相对路径，无模板串绝对 URL；http 层带 axios-retry、请求去重；仅约 10 个流式 AI 接口直接 `import axios`
- env 主要后端 key：`bapi`、`passport`、`rd6Web`、`rd6Api`、`bestApi`、`ihr`、`pay`、`security`、`brpo`、`aiApi`、`publicServer`

### node-b-wxmp-api（B 端小程序，231 entry）
- host：`rd5(-pre).zhaopin.com`，root `/api/wxmp/`；GitLab `b-mobile/node-b-wxmp-api`；master+pre（与 nodeapi-b-rd5-highpin 共享 rd5 域，靠 root 区分）
- 模式：`api-functions`。`utils/axios` 工厂 + `api/index.js` 提供 get/post，`api/*.js` 按业务域封装具名函数（函数体内 `env.域名 + 路径`）；entry 只组装参数 + `utils/http` 的 ok/error 输出；较新 entry 用 `@zpfe/utils-axios`、`@zpfe/utils-base-data`
- env 后端 key 40+：`rdApi`、`apiOpen`、`passport`、`zpd`、`ihr`、`pay`、`highPinApi`、`appApi`、`message`、`mobileApi`、`bapi`、`sxh`、`cgate` 等

### nodeapi-b-rd5-highpin（B 端猎头，335 entry）
- host：`rd5(-pre).zhaopin.com`，root `/api/highpin/`；GitLab `BMSonsite/nodeapi-b-rd5-highpin`；master+pre
- 模式：`api-functions`。与 wxmp 同源架构，但更"野"：`api/*.js` 内大量硬编码 zpidc 内部域名（p-resumeextend、p-newassets、b-mgservice 等）、`getUri` 点转斜杠约定、access_token 手动拼 params
- env key 同 wxmp 家族 + `bus`、`highpinrpoApi`、`salaryReportApi`、`baomsApi` 等

### cliveapi（直播教育，390 entry）
- host：`clive(-pre).zhaopin.com`，root `/api/`；GitLab `liang.shan/cliveapi`；master+pre-release
- 模式：`shared-const-axios` 混合。无 common/；`utils/axios` 是无 baseURL 的共享裸实例；JS 老风格 entry 内 `env.KEY + 路径` 直拼（15+ 个域名 key）；TS 新风格用 `shared/api.ts` 常量 + 裸 axios + `shared/models/result`
- env 主要后端 key：`KONGXUAN`、`KONGXUAN_ZPIDC`、`LIVE_ZPIDC`、`KONGXUAN_SXH`、`SHEZHAO_ZHIBO`、`CAPI`、`CGATE`、`liveCore`、`ALI_OSS` 等

### nodeapi-c-zhibo-operationapi（直播运营后台，243 entry，全 TS）
- host：`zhibo(-pre).zhaopin.com`，root `/operation/api/`；GitLab `camx/nodeapi-c-zhibo-operationapi`；仅 master
- 模式：`shared-const-axios`。无任何 axios 封装，每个 entry 裸 `import axios` + `shared/*-api.ts` URL 常量 + `Result` + `getHeaders`（erp token）；域名集中 4 个 env key
- env 后端 key：`cLiveOperation`、`yxcBackend`、`camExt`、`camx`

### nodeapi-cam-pcweb-home（校园 PC 首页，60 entry）
- host：`xiaoyuan(-pre).zhaopin.com`，root `/api/`；GitLab `Cam/nodeapi-cam-pcweb-home`；master+pre
- 模式：`mixed-env-axios`。entry 内 `import { javaDomain } from 'env'` 直拼 URL + axios，或 `utils/request`（`~key/` 前缀自动拼 env）+ `utils/cache` 缓存 + `utils/httpResponse` 输出
- env 后端 key：`apiDomain`、`javaDomain`、`javaSouDomain`、`javaFileDomain`、`cApi`、`capi2`、`cgate`、`security`

### nodeapi-campus-sxhs-api（校招社招调试代理，3 entry）
- host：`sxhs(-pre).zhaopin.com`，root `/api/`；GitLab `lian.duan/sxhs-debug-api`（个人仓库）；仅 main
- 模式：`proxy`。entry 从 `?url=` 取目标路径，拼 `${env.sxhs}` 或 `${env.xycy}` 后 axios 透传（Cookie/INNER_AUTHENTICATION 头透传）

### nodeapi-camx-sxh-cm（校招社招 CM，5 entry）
- host：`sxh(-pre).zhaopin.com`，root `/cm/api/`；GitLab `camx/nodeapi-camx-sxh-cm`；仅 master
- 模式：`shared-const-axios`。`shared/api.ts` 5 个常量（全部 `${env.backend}/...`）+ 裸 axios + Result + getHeaders/handleError

### nodeapi-camx-sxh-weex（校招社招 weex，204 entry）
- host：`sxh(-pre).zhaopin.com`，root `/weex/api/`；GitLab `camx/nodeapi-camx-sxh-weex`；仅 master
- 模式：`shared-const-axios`。`shared/api.ts` 150+ URL 常量覆盖 15+ 域名 key；entry 模板为 axios + 常量 + querystring 表单 + Result + getHeaders；新代码用 `axios({ baseURL: env.xxx })`
- env 后端 key 26 个：`backend`、`backendZpidc`、`backendBSxhZpidc`、`backendBClient`、`backendExt`、`backendTrtc`、`backendBYunYing`、`bus`、`rdApi`、`cgateHost`、`cApi`、`apiOpen`、`SHEZHAO_ZHIBO`、`liveBApi`、`KONGXUAN`、`kongxuanApi` 等

### nodeapi-camx-sxhb-api（B 端社招，空壳）
- host：`cct(-pre).zhaopin.com`，root `/api/`；GitLab `camx/nodeapi-camx-sxhb-api`；仅 pre
- 模式：`skeleton`。仅脚手架示例 entry（返回本机 IP），env 配置为空

### nodeapi-camx-videointerview（视频面试，453 entry）
- host：`vi(-pre).zhaopin.com`，root `/api/`；GitLab `Cam/nodeapi-camx-videointerview`；master+pre
- 模式：`api-functions`（封装最重）。`api/index.js`（755 行）等把所有后端接口封装成具名函数；3 套自制 axios 包装：普通（api/axios.js）、bus 中台（api/axios.bus.js，env.bus + /videoInterviewApi）、带登录校验（api/axios.valid.js）；entry 只做参数转换 + `core/return` 输出
- env 后端 key：`host`、`host_mini`、`bus`、`rd6Api`、`live`

### nodeapi-camx-xjh-api（宣讲会，39 entry）
- host：`xjh(-pre).zhaopin.com`，root `/api/`；GitLab `camx/nodeapi-camx-xjh-api`；master+pre
- 模式：`shared-const-axios`。100% 裸 axios；`shared/api.ts` 100+ 常量（`env.javaDomain`、`env.cgate`、`env.camCApi`、`env.polyvApiChat`）；部分 entry 直接 env 拼 URL

### nodeapi-camx-zhibo-weex（直播 weex，478 entry，全 TS）
- host：`zhibo(-pre).zhaopin.com`，root `/weex/api/`；GitLab `camx/nodeapi-camx-zhibo-weex`；仅 master
- 模式：`shared-const-axios`。`shared/` 按后端域名拆 10 个 URL 常量文件（live-b-api 257 个、live-c-api 80 个等）；entry 裸 axios + Result + getHeaders + apidoc 注释；个别用 `@zpfe/utils-base-data`
- env 后端 key 36 个：`liveBApi`、`liveCApi`、`cApi`、`bus`、`rdApi`、`cgateHost`、`kongxuanApi`、`backendZpidc` 等

### nodeapi-zhiq-m-pisces（职 Q 移动端，162 entry，全 TS）
- host：`m(-pre).zhaopin.com`，root `/bapi/`；GitLab `liushuai1.liu/nodeapi-zhiq-m-pisces`；master+pre
- 模式：`server-actions`（分层最规整）。entry → `server/<域>/index.ts` 的 actions → `utils/request`（唯一 axios 实例，自动注入设备参数）→ `utils/http` 输出；后端仅 3 个 env key
- env 后端 key：`gateApi`（cgate，主力）、`cApi`、`askApi`

### sxh-b-api（B 端社招新工程，2 entry）
- host：`sxhb(-pre).zhaopin.com`，root `/api/`；GitLab `RD/sxh/sxh-b-api`；仅 master
- 模式：`core-graphql`（唯一企业级 GraphQL）。业务入口是 GraphQL Schema（`@zpfe/graphql-helper` + `core/graphql/EntryConfigFactory`）；后端动作在 `core/service/<域>/<动作>.ts` 单文件，内部走 `core/http` 的 post/get + env key 拼 URL；另一个 entry 是 discourse SSO（env 直拼 + HMAC 签名）
- env 后端 key：`bus`（最多）、`backendBSxhZpidc`、`cctApi`、`bapp`、`apiOpen`、`campusrdiapi`

## 追踪后端接口的通用步骤

1. 运行 `lookup.py` 得到工程、entry 目录、封装模式与"后端调用候选"。
2. 按上表"追踪后端接口的方法"读取 entry 及被引用的文件（`_schema` 的 resolve、`api/` 函数、`shared/*-api.ts` 常量、`server/<域>/index.ts`、`core/service/<域>/*.ts`），把候选 URL 字面量解析成完整后端地址。
3. 相对路径（如 `post(ctx, '/xxx/yyy')`）补 baseURL：读 `common/http`（或 `core/http`）的 `baseURL=env.<key>`，再从 `env/<env>.json` 取 `<key>` 的实际值（lookup.py 已自动完成这步）。
4. `${env.key}/path` 模板串：直接取 `env/<env>.json` 的 key 值拼接。
5. 输出每个后端调用的 **HTTP 方法 + 完整地址 + env key + 所在文件**。

## 反向定位（后端内部地址 → 前端工程 + 前端地址）

`lookup.py --reverse` 完成，原理：

1. 解析后端地址的 host + path；逐个工程读 `env/production.json`、`env/pre.json`，找 host 相同的 env key（本文档每个工程末尾的"env 后端 key"清单就是候选来源）。
2. 若 env key 值带路径前缀（如 `highpin=http://crm-highpin-recruit.zpidc.com/recruit`），先从后端地址 path 中剥离前缀得到后端接口路径（`/recruitOrder/listOrderPhase`）；无前缀则接口路径即完整 path。
3. 在候选工程的 `entries/` 中搜索接口路径：目录名精确匹配（斜杠换点）+ 代码全文搜索（后端接口路径与前端 entries 目录名不一定相同，目录名命中失败时必须全文搜索）。
4. 前端地址 = `https://<zpfe-config.js 的 env.pre|production.host>` + `url.root` + 目录名（`.` 换 `/`）。

查询模式：**默认远端**（并行 sparse clone `--filter=blob:none --sparse` 全部注册工程只拉 `env/` 定位候选，再对候选工程 sparse 扩展 `entries/` 后搜索；分支不存在时按注册表 branches（main/pre）回退 master；临时目录查询完自动清理）；显式指定 `--workspace`（或环境变量 `$ZPFE_WORKSPACE`）才走本地扫描，`--remote` 可强制远端。正向查询同样默认远端：按 host 匹配后 clone 对应工程扫描。

工程后端 host 清单按本文档各工程的"env 后端 key"读取；多工程共用同一后端 host（如 `crm-rpo-rpo.zpidc.com` 归 kankan、r-api、hunter-bapi、rpo-api、rpo-api-open）时以"接口路径在哪个工程的代码中出现"消歧。
