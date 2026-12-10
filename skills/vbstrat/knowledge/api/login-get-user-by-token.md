# 登录：getUserByToken（统一登录网关，已接入）

获取当前登录用户的鉴权身份，是 username/rolename/operatorId 的**主来源**。不在 meta 后台，而在统一登录网关 `gateway-login`。

**流程**：浏览器登录统一平台 `zpsso.zhaopin.com`（`?service=<回调地址>`）→ 登录成功后 `zpsearch.zhaopin.com` 域种 `INNER_AUTHENTICATION` cookie（值即 token）→ 用 token 调本接口换用户信息。

## 入参

`GET {loginServer}/login/getUserByToken?token=<token>`

## 出参

`data`（节选）：`empId`(数字，→operatorId)、`loginName`(→username)、`cnName`、`roles[]` 等。

**映射**：`empId`→`operatorId`，`loginName`→`username`（经 `encodeUsername` AES-128-CBC/PKCS7+Base64 加密，与服务端 AESUtil 对齐）。`rolename` SSO 返回里没有，`login` 不覆盖（保留 identity.json 现值）。

## CLI 映射

`vbstrat login`（默认 SSO 回调全自动）。

- 流程：① **自动把 `callbackHost → 127.0.0.1` 写进 hosts**（已有则跳过；需提权时 macOS 弹授权框 / Linux pkexec / Windows UAC，失败打印手动指引；`--no-hosts` 关闭）② 起本地回调服务（绑 `127.0.0.1`）③ 开浏览器到 `{ssoLoginUrl}?service=http://{callbackHost}:{callbackPort}/callback` → 登录成功后 `.zhaopin.com` 域种 `INNER_AUTHENTICATION` cookie 并 302 回调 → 浏览器带同域 cookie 请求本地 `/callback` → 服务端从 `req.headers.cookie` 取 token → `getUserByToken` 解析 → 写 `identity.json` → 回调页显示成功。
- **为什么要 hosts 映射**：`callbackHost` 须是 `*.zhaopin.com`（SSO service 白名单只收该域，且 cookie 同域才回传）。已做成自动写入，无需用户手动改。配置项 `loginEndpoints.callbackHost`（默认 `vbstrat-local.zhaopin.com`）/ `callbackPort`（默认 `8765`）。
- **写 hosts 必须先换行**：追加前先看原文件末尾有没有 `\n`，没有就先补一个（`needsLeadingNewline`）。直接接在末行后面会跟末行并成一行，而 hosts 末行很常见是 `# xxx` 注释，映射就**被注释掉、静默不生效**（表现：回调拿不到 cookie，降级成粘 token 表单）。`ensureHostMapped` 在非提权直写和提权写（macOS `printf '\n%s\n'` / Windows `Add-Content -Value "` + backtick-n + `…"` / Linux pkexec·sudo）两条路径上都带上了这个判断；手动指引里也提醒了。已被注释掉的旧行不影响下次修复：`hostMappedToLoopback` 只认行首为 `127.0.0.1` 的行，注释行不算已映射，会重新追加一条。
- **自动触发**：写操作（`strategy upload` / `predefined create`，非 dry-run）检测到未登录会**直接发起 SSO 登录（含自动改 hosts）**，登录完再继续，无需手动先 `login`。
- **兜底（隐藏）**：回调没带到 cookie 时，回调页降级为「粘 token」表单；`vbstrat login --token <值>` 也可直接传 `INNER_AUTHENTICATION` 值（不碰 hosts）。
- 配置项 `loginServer`（`gateway-login`）+ `loginEndpoints.userByToken`（`/login/getUserByToken`）/ `ssoLoginUrl`（`zpsso.zhaopin.com/login`），均已填。
- 解析成功后写 `vbstrat/context/identity.json`；`authHeaders` 与 `getOperatorId` 只从该文件读。token 过期重新 `login`。
