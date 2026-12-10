---
name: zpsso-login
description: Bypass the Zhaopin ZPSSO (CAS/SSO) login wall and optional 宁盾OTP MFA challenge when using agent-browser to automate internal Zhaopin web tools (ops.dev.zhaopin.com, baojing.zhaopin.com, etc.). Use whenever agent-browser is redirected to zpsso.zhaopin.com or zsg.zhaopin.com instead of the target page. Login must always be done through scripts/ensure-login.sh — never read or print the credential file.
---

# Zhaopin ZPSSO Login Bypass

Handles the Zhaopin internal SSO login wall so agent-browser can access any internal web tool that requires authentication.

## Prerequisites

- **`agent-browser`** CLI installed globally (`npm install -g agent-browser@latest`, requires Node.js >= 24)
- **Credential file** — path from unified config `credential_files.wiki` (default `~/.zhaopin/credential`); plain text file, single line: `username:password`

## 🚨 Credential Safety (hard constraint)

The username/password in `~/.zhaopin/credential` **must never enter the conversation context**. Any plaintext appearing in command output or in a tool-call argument already counts as a leak.

**Always do this**

- Log in **only** by running `scripts/ensure-login.sh` — it reads the credential file internally and fills the form itself, returning nothing but success/failure.

**Never do this**

- ❌ `Read` / `cat` / `cut` / `echo` / `grep` on `~/.zhaopin/credential`, or any command whose output could contain the username or password.
- ❌ Passing the username or password as an argument to `agent-browser find ... fill`, MCP `fill`/`type_text`, or any other tool call — even via `$(cut ...)` command substitution written inline in an ad-hoc command.
- ❌ Asking the user to paste their password into the chat.
- ❌ Re-implementing the login steps inline instead of calling the script; if the script needs fixing, edit the script.

The only credential-like value that may be handled directly is the **宁盾OTP** code (6 digits, 30-second lifetime) when the user supplies it on request.

## How ZPSSO Works

1. Navigating to any internal Zhaopin site (e.g. `https://ops.dev.zhaopin.com/`) redirects to
   `https://zpsso.zhaopin.com/login?service=<encoded-return-url>`
2. The page shows a **DingTalk QR-code** login by default — not usable by automation.
3. Clicking **"帐号登录"** tab reveals a plain **username + password** form.
4. After a successful login ZPSSO sets a session cookie and redirects back to the original target URL.
5. The cookie is stored in the `agent-browser` named session and persists across commands in the same daemon session.

## Step-by-step Instructions

When automation hits the SSO wall, run the helper script — this is the **only** supported way to log in:

```bash
$SKILL_DIR/zpsso-login/scripts/ensure-login.sh https://zpsso.zhaopin.com/
```

Pass the real target URL as the argument to land directly on the page you need. The script probes the session, logs in only if required (credential reading and form filling happen entirely inside the script), handles the MFA wall via `gopass`, waits out the SSO redirect hops, and reports where it ended up:

| Exit | Output | Meaning |
|------|--------|---------|
| `0` | `✅ session ready: <url>` | Authenticated and sitting on the target host — safe to continue. |
| `1` | `⚠️ did not reach <host> — stuck at: <url>` | Login or redirect did not complete; inspect the stuck URL. |
| `2` | `⚠️ 宁盾OTP challenge hit, but gopass is not installed` | Needs a human OTP — see [MFA Wall](#mfa-wall-宁盾otp-challenge). |

## Gotchas

- The initial `open` call **will time out** (25 s) because the SSO redirect page fires `load` but then the browser keeps spinning. Ignore the timeout error — the redirect has happened. Check `get url` to confirm.
- The hand-back to the target goes through `zsg.zhaopin.com/changeUrl.html?goto=<target>` (身份认证中). The script waits this out; if you check the URL yourself, compare the **host exactly** — that redirect URL contains the target host inside its `goto` parameter, so a substring match reports success too early.
- `agent-browser` named sessions persist the cookie jar across CLI invocations via a background daemon. As long as `AGENT_BROWSER_SESSION` is set to the same value for all subsequent commands, no re-login is needed.
- **Do not close the session after use.** Leave the daemon running so the authenticated session can be reused by later commands without re-logging in.
- If the session has already authenticated (e.g. because you ran a previous command), `get url` will already show the target domain and you can skip the login steps.
- The "帐号登录" text may appear inside an iframe on some environments. If `find text` fails, try `eval "document.querySelector('...')"` to inspect the DOM.

## MFA Wall (宁盾OTP Challenge)

Some sites trigger a **secondary MFA challenge** (`zsg.zhaopin.com/second/login.html?authTrigger=ChallengeAuth`) after ZPSSO. This is separate from the initial login and can appear mid-session when the site detects a "risk".

The challenge shows a **宁盾OTP** form with a 令牌码 (6-digit TOTP) field.

### Handling the MFA wall

`ensure-login.sh` already handles this via `gopass`. If `gopass` is not installed the script stops with exit code `2` — then drive the OTP step manually; the ephemeral 6-digit code is the one value allowed outside the script:

```bash
if command -v gopass &>/dev/null; then
  OTP=$(gopass otp -o otp/token.zhaopin.com)
else
  # gopass not available — ask the user for the 6-digit code (never the password)
  echo "Please open your 宁盾OTP app and enter the current 6-digit code for 智联招聘:"
  read -r OTP
fi
```

Then submit it:

```bash
agent-browser find placeholder "请输入令牌码" fill "$OTP"
agent-browser find role button click --name "登 录"
agent-browser wait --load networkidle || sleep 2
```

**Note:** The OTP is a standard TOTP (30-second window). Get it immediately before submitting — don't cache it.

### Combined flow (ZPSSO + MFA)

The full flow — session probe → 帐号登录 tab → username/password fill → MFA challenge → navigate to target — is already implemented in `scripts/ensure-login.sh`. Run the script instead of reproducing the steps:

```bash
export AGENT_BROWSER_SESSION="zhaopin"
$SKILL_DIR/zpsso-login/scripts/ensure-login.sh "$TARGET_URL"
```

If the script fails, debug it by inspecting `agent-browser get url` / the DOM and by **editing the script**. Never inline the username/password fill steps into an ad-hoc command — see [Credential Safety](#-credential-safety-hard-constraint).

## Sites Known to Use ZPSSO

| Site | Purpose | MFA? |
|------|---------|------|
| `ops.dev.zhaopin.com` | Ops platform — deploy tickets, infra, Pulsar mgmt | Rarely |
| `baojing.zhaopin.com` | Alarm centre | Rarely |
| `baojing-pre.zhaopin.com` | Alarm centre (pre-prod) | Rarely |
| `wiki.zhaopin.com` | Confluence wiki (uses same SSO) | Rarely |
| `team-public.dev.zhaopin.com` | Internal Kibana / team dashboards | Yes (on access) |

上表为知识性说明；脚本运行时的 SSO 地址、默认目标、凭据路径、OTP 引用与会话名均从统一配置读取。

## 统一配置

本技能统一从 `~/.zhaopin/team-config.yaml` 读取（读取器 `~/.zhaopin/team_config.py`，环境变量 `ZHAOPIN_TEAM_CONFIG` 可覆盖配置路径；配置缺失即报错，无硬编码回退）。原有环境变量与 CLI 参数（`AGENT_BROWSER_SESSION`、`ensure-login.sh [target-url]` 传参）优先于配置文件。含 `~` 的路径使用时需 expanduser。

| 配置键 | 用途 |
|--------|------|
| `urls.sso` | Session probe 访问的 ZPSSO 根地址 |
| `urls.sso_jump` | SSO 跳转中转 host（判定未登录 / 重定向链） |
| `zpsso_login.default_target` | 未传 target-url 时的默认目标（传参可覆盖） |
| `credential_files.wiki` | 凭据文件路径（username:password） |
| `zpsso_login.otp_gopass_ref` | 宁盾 OTP 的 gopass 引用 |
| `zpsso_login.session_name` | agent-browser 会话名（`AGENT_BROWSER_SESSION` 可覆盖） |
