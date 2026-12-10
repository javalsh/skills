#!/usr/bin/env bash
# ensure-login.sh [target-url]
#
# Ensures the agent-browser session is authenticated via ZPSSO, then
# navigates to <target-url>.
#
# Session probe: visiting the ZPSSO root (urls.sso) stays on the root and
# shows "Welcome, <user>" when logged in; redirects to /login when not.
#
# Uses the session named by $AGENT_BROWSER_SESSION (default: zpsso_login.session_name).
# Credentials:  credential_files.wiki from team-config.yaml (format: username:password)
# OTP:          gopass otp -o <zpsso_login.otp_gopass_ref>
# URLs/defaults come from ~/.zhaopin/team-config.yaml via ~/.zhaopin/team_config.py.

set -euo pipefail

CFG_PY="$HOME/.zhaopin/team_config.py"
SSO_URL=$(python3 "$CFG_PY" get urls.sso)
SSO_JUMP_HOST=$(python3 "$CFG_PY" get urls.sso_jump | sed -E 's#^[a-z]+://##; s#[/?#].*$##')
CREDENTIAL_FILE=$(python3 "$CFG_PY" get credential_files.wiki)
CREDENTIAL_FILE="${CREDENTIAL_FILE/#\~/$HOME}"
OTP_GOPASS_REF=$(python3 "$CFG_PY" get zpsso_login.otp_gopass_ref)

export AGENT_BROWSER_SESSION="${AGENT_BROWSER_SESSION:-$(python3 "$CFG_PY" get zpsso_login.session_name)}"
TARGET="${1:-$(python3 "$CFG_PY" get zpsso_login.default_target)}"

# url_host <url> — prints just the host part of a URL.
url_host() { printf '%s' "$1" | sed -E 's#^[a-z]+://##; s#[/?#].*$##'; }

# fill_secret <label> <agent-browser args...>
# Fills a field with a secret value, discarding all agent-browser output so the
# value can never surface in the caller's log/context; reports only pass/fail.
fill_secret() {
    local label="$1"; shift
    if ! agent-browser "$@" >/dev/null 2>&1; then
        echo "❌ failed to fill the $label field (agent-browser output suppressed to protect the credential)" >&2
        exit 1
    fi
}

# ── Session probe ──────────────────────────────────────────────────────────────
agent-browser open "$SSO_URL" || true
sleep 1

url=$(agent-browser get url 2>/dev/null || echo "")

# Logged in: URL stays at the ZPSSO root (shows "Welcome, <user>")
# Not logged in: redirects to the SSO login page or the jump host (urls.sso_jump)
if [[ "$url" == *"/login"* ]] || [[ "$url" == *"$SSO_JUMP_HOST"* ]]; then

    # ── ZPSSO login ────────────────────────────────────────────────────────────
    # The credential never leaves this script: it is read here and fed straight
    # into the form. Output of the credential-bearing commands is discarded so
    # the values can never surface in the caller's log/context.
    IFS=: read -r username password <<< "$(cat "$CREDENTIAL_FILE")"
    agent-browser find text "帐号登录" click
    sleep 1
    fill_secret username find placeholder "用户名..." fill "$username"
    fill_secret password find placeholder "密码..."  fill "$password"
    unset username password
    agent-browser find role button click --name "登 录"
    agent-browser wait --load networkidle || sleep 3

    # ── MFA challenge (宁盾OTP) ────────────────────────────────────────────────
    url=$(agent-browser get url 2>/dev/null || echo "")
    if [[ "$url" == *"second/login.html"* ]]; then
        if ! command -v gopass &>/dev/null; then
            echo "⚠️  宁盾OTP challenge hit, but gopass is not installed — cannot get the 令牌码 automatically." >&2
            echo "    Ask the user for the current 6-digit code, then finish the login with:" >&2
            echo "    agent-browser find placeholder \"请输入令牌码\" fill \"<code>\" && agent-browser find role button click --name \"登 录\"" >&2
            exit 2
        fi
        fill_secret 令牌码 find placeholder "请输入令牌码" fill "$(gopass otp -o "$OTP_GOPASS_REF")"
        agent-browser find role button click --name "登 录"
        agent-browser wait --load networkidle || sleep 2
    fi

fi

# ── Navigate to the actual target ─────────────────────────────────────────────
agent-browser open "$TARGET" || true

# The SSO hand-back walks through one or more redirect hops (e.g.
# zsg.zhaopin.com/changeUrl.html), and `open` can return mid-chain. Wait until
# the target host is actually reached before handing control to the caller.
# Compare hosts exactly: the redirect URL carries the target in its ?goto=
# parameter, so a substring match would report success too early.
target_host=$(url_host "$TARGET")
for _ in $(seq 1 20); do
    url=$(agent-browser get url 2>/dev/null || echo "")
    [[ "$(url_host "$url")" == "$target_host" ]] && break
    sleep 1
done

if [[ "$(url_host "$url")" == "$target_host" ]]; then
    echo "✅ session ready: $url"
else
    echo "⚠️  did not reach $target_host — stuck at: ${url:-<unknown>}" >&2
    exit 1
fi
