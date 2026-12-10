/**
 * 统一登录（SSO 回调模式，唯一主路）。
 *
 * 流程（全自动）：
 *   起本地回调 HTTP 服务（监听 127.0.0.1:<callbackPort>）→ 打开浏览器到
 *   `${ssoLoginUrl}?service=http://<callbackHost>:<port>/callback` → 用户在浏览器完成 SSO 登录 →
 *   平台在 `.zhaopin.com` 域种 INNER_AUTHENTICATION cookie 并 302 回调到本地 →
 *   浏览器带着同域 cookie 请求本地 /callback → 服务端从 req.headers.cookie 取出 token →
 *   调 getUserByToken 解析 empId/loginName → 写登录身份（~/.vbstrat/state，加密）→ 回调页显示成功。
 *
 * 为什么用 *.zhaopin.com 回调域而非 localhost：
 *   ① SSO service 白名单只收 *.zhaopin.com，localhost 会被拒；
 *   ② INNER_AUTHENTICATION cookie 种在 .zhaopin.com 域，只有同域回调主机才会被浏览器带上。
 *   解决：callbackHost 用形如 vbstrat-local.zhaopin.com 的名字，用户一次性在 /etc/hosts 加
 *        `127.0.0.1  vbstrat-local.zhaopin.com`。服务仍绑 127.0.0.1，回调 URL 用该域名。
 *
 * 兜底（隐藏）：若回调请求里没带到 cookie（cookie 非 .zhaopin.com 域 / 未配 hosts），
 *   回调页降级为「粘 token」表单；loginWithToken(token) 亦可被 `login --token` 直接调用。
 */
import * as http from 'http';
import * as fs from 'fs';
import { spawn, execFile } from 'child_process';
import { promisify } from 'util';
import { getConfig } from './client.js';
import { getIdentity, setIdentity, hasRealCreds, clearVibeSkillCache } from './identity.js';
import { aesEncrypt } from './crypto.js';
const execFileAsync = promisify(execFile);
/** 默认回调主机/端口（可被 config.loginEndpoints.callbackHost/callbackPort 覆盖）。 */
const DEFAULT_CALLBACK_HOST = 'vbstrat-local.zhaopin.com';
const DEFAULT_CALLBACK_PORT = 8765;
/** SSO 登录后种在 .zhaopin.com 域、值即 token 的 cookie 名。 */
const TOKEN_COOKIE = 'INNER_AUTHENTICATION';
/**
 * 把明文 loginName 加密成网关 username 头所需密文。
 * AES-128-CBC/PKCS7 + Base64，与服务端 AESUtil.encrypt 严格对齐（见 crypto.ts）。
 */
export function encodeUsername(loginName) {
    return aesEncrypt(loginName);
}
/**
 * 把 INNER_AUTHENTICATION 的各种形态归一成 getUserByToken 接口要的 token。
 *
 * cookie 原值是 base64("Bearer <JWT>")；接口要的是解码后的 `Bearer <JWT>`（或纯 JWT）。
 * 兼容三种输入：① cookie 原值(base64) ② 已解码的 `Bearer <JWT>` ③ 纯 JWT。
 * 策略：是 JWT 形态(含两个点)就直接用；否则尝试 base64 解码，解出含 JWT 的串就用解码值。
 */
export function normalizeToken(raw) {
    const t = (raw ?? '').trim();
    if (!t)
        return t;
    // 已是 `Bearer xxx.yyy.zzz` 或纯 `xxx.yyy.zzz`：直接用。
    if (/^(Bearer\s+)?[\w-]+\.[\w-]+\.[\w-]+$/.test(t))
        return t;
    // 否则当 base64 解一层（cookie 原值），解出 JWT 形态则用解码值。
    try {
        const decoded = Buffer.from(t, 'base64').toString('utf8');
        if (/[\w-]+\.[\w-]+\.[\w-]+/.test(decoded))
            return decoded.trim();
    }
    catch {
        /* 解不动就退回原值 */
    }
    return t;
}
/** 用 token 调 getUserByToken，解析并写登录身份（加密存储）。 */
export async function loginWithToken(token, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const base = cfg.loginServer?.replace(/\/+$/, '');
    const ep = cfg.loginEndpoints?.userByToken;
    if (!base || !ep) {
        return { available: false, error: 'config.loginServer / loginEndpoints.userByToken 未配置。' };
    }
    // cookie 原值是 base64("Bearer <JWT>")，接口要解码后的形态——先归一化。
    const normToken = normalizeToken(token);
    const url = `${base}${ep}?token=${encodeURIComponent(normToken)}`;
    let res;
    try {
        // 登录接口本身不需要鉴权头（token 即凭据），直接 fetch。
        res = await fetch(url, { method: 'GET' });
    }
    catch (e) {
        return { available: true, url, error: `请求失败: ${e?.message ?? 'connection failed'}` };
    }
    const text = await res.text();
    let body;
    try {
        body = JSON.parse(text);
    }
    catch {
        return { available: true, url, status: res.status, error: `返回非 JSON（token 可能失效）: ${text.slice(0, 200)}` };
    }
    // 网关包装：{code/errorCode, data, ...}
    const code = body?.code ?? body?.errorCode;
    if (code != null && Number(code) !== 200) {
        return { available: true, url, status: res.status, error: `登录态校验失败 code=${code}${body?.message ? ` ${body.message}` : ''}（token 可能失效，请重新登录）` };
    }
    const data = body?.data ?? body;
    const empId = data?.empId;
    const loginName = data?.loginName;
    if (empId == null || !loginName) {
        return { available: true, url, status: res.status, error: `返回缺 empId/loginName，无法解析身份。原文: ${text.slice(0, 200)}` };
    }
    const patch = {
        operatorId: String(empId),
        username: encodeUsername(String(loginName)),
        erp: String(loginName),
    };
    // 新登录覆盖旧凭据时，清除权限缓存——下次操作会重新校验 hasVibeSkill
    clearVibeSkillCache(cwd);
    const identity = setIdentity(patch, cwd);
    return {
        available: true,
        url,
        status: res.status,
        user: { empId: Number(empId), loginName: String(loginName), cnName: data?.cnName },
        identity,
    };
}
/** 跨平台打开浏览器（macOS open / Linux xdg-open / Windows start）。 */
export function openBrowser(targetUrl) {
    const platform = process.platform;
    const cmd = platform === 'darwin' ? 'open' : platform === 'win32' ? 'cmd' : 'xdg-open';
    const args = platform === 'win32' ? ['/c', 'start', '', targetUrl] : [targetUrl];
    try {
        spawn(cmd, args, { stdio: 'ignore', detached: true }).unref();
    }
    catch {
        /* 打不开就靠下面打印的 URL 让用户手动点 */
    }
}
/** hosts 文件路径（Windows 在 system32，其它在 /etc/hosts）。 */
function hostsPath() {
    return process.platform === 'win32'
        ? 'C:\\Windows\\System32\\drivers\\etc\\hosts'
        : '/etc/hosts';
}
/** vbstrat 写入 hosts 的行尾标记，便于识别/回滚。 */
const HOSTS_MARKER = '# added by vbstrat for SSO callback';
/** 该 host 是否已解析到 127.0.0.1（读 hosts 文件文本判断，不做真实 DNS）。 */
function hostMappedToLoopback(hostsText, host) {
    const re = new RegExp(`^\\s*127\\.0\\.0\\.1\\s+(?:\\S+\\s+)*${host.replace(/\./g, '\\.')}(?:\\s|$)`, 'm');
    return re.test(hostsText);
}
/**
 * 提权把一行追加进 hosts。失败抛错，由调用方兜底为手动提示。
 * needsLeadingNewline：原文件末尾没换行时必须先补一个，否则新行会粘到末行后面——
 * 而 hosts 末行很常见是 `# xxx` 注释，粘上去就整行被注释掉，映射静默失效。
 */
async function appendHostsLineElevated(line, needsLeadingNewline) {
    const file = hostsPath();
    const fmt = needsLeadingNewline ? `'\\n%s\\n'` : `'%s\\n'`;
    if (process.platform === 'darwin') {
        // osascript 弹一次图形授权框，比终端 sudo 顺滑。用 printf >> 追加，避免引号转义坑。
        const sh = `printf ${fmt} ${shQuote(line)} >> ${shQuote(file)}`;
        const osa = `do shell script ${osaQuote(sh)} with administrator privileges`;
        await execFileAsync('osascript', ['-e', osa]);
        return;
    }
    if (process.platform === 'win32') {
        // PowerShell 以管理员身份追加（UAC 弹框）。`n 是 PowerShell 的换行转义。
        const value = needsLeadingNewline ? '`n' + line : line;
        const ps = `Start-Process -Verb RunAs -Wait powershell -ArgumentList ` +
            `'-NoProfile','-Command','Add-Content -Path "${file}" -Value "${value}"'`;
        await execFileAsync('powershell', ['-NoProfile', '-Command', ps]);
        return;
    }
    // Linux：优先 pkexec（图形授权），退化到 sudo（终端密码）。
    const sh = `printf ${fmt} ${shQuote(line)} >> ${shQuote(file)}`;
    try {
        await execFileAsync('pkexec', ['sh', '-c', sh]);
    }
    catch {
        await execFileAsync('sudo', ['sh', '-c', sh]);
    }
}
/** 单引号包裹并转义，供 POSIX sh 用。 */
function shQuote(s) {
    return `'${s.replace(/'/g, `'\\''`)}'`;
}
/** 双引号包裹并转义，供 AppleScript 字符串用。 */
function osaQuote(s) {
    return `"${s.replace(/\\/g, '\\\\').replace(/"/g, '\\"')}"`;
}
/**
 * 确保 host 映射到 127.0.0.1：已存在则跳过；缺失则提权写入 hosts。
 * localhost / 127.* / 空 host 无需映射，直接 ok。失败返回手动指引，不抛错。
 */
export async function ensureHostMapped(host) {
    const file = hostsPath();
    if (!host || host === 'localhost' || /^127\./.test(host)) {
        return { ok: true, host, skipped: true, file };
    }
    let text = '';
    try {
        text = fs.readFileSync(file, 'utf8');
    }
    catch (e) {
        return { ok: false, host, file, error: `读取 hosts 失败: ${e?.message}`, manualHint: manualHostsHint(host) };
    }
    if (hostMappedToLoopback(text, host)) {
        return { ok: true, host, alreadyMapped: true, file };
    }
    const line = `127.0.0.1\t${host}\t${HOSTS_MARKER}`;
    // 末尾没换行就先补一个：直接追到末行后面的话，末行是注释时整行会被注释掉。
    const needsLeadingNewline = text.length > 0 && !text.endsWith('\n');
    try {
        // 先试不提权直接写（CI/root 环境可能可写），失败再提权。
        fs.appendFileSync(file, (needsLeadingNewline ? '\n' : '') + line + '\n', 'utf8');
    }
    catch {
        try {
            await appendHostsLineElevated(line, needsLeadingNewline);
        }
        catch (e) {
            return { ok: false, host, file, error: `写入 hosts 失败: ${e?.message}`, manualHint: manualHostsHint(host) };
        }
    }
    return { ok: true, host, added: true, file };
}
function manualHostsHint(host) {
    return `请手动在 ${hostsPath()} 加一行：\n  127.0.0.1\t${host}\n（需管理员权限；macOS/Linux: sudo 编辑，Windows: 以管理员打开记事本）\n注意：**先确认文件末尾已换行再加**，直接接在末行后面的话，末行是 \`# xxx\` 注释时这条映射会被一并注释掉、静默不生效。`;
}
/** 从 Cookie 头里取某个 cookie 的值（未找到返回 undefined）。 */
function readCookie(cookieHeader, name) {
    if (!cookieHeader)
        return undefined;
    for (const part of cookieHeader.split(';')) {
        const eq = part.indexOf('=');
        if (eq < 0)
            continue;
        if (part.slice(0, eq).trim() === name)
            return part.slice(eq + 1).trim();
    }
    return undefined;
}
/** 读取请求体（用于兜底表单 POST 的 token）。 */
function readBody(req) {
    return new Promise((resolve) => {
        let buf = '';
        req.on('data', (c) => (buf += c));
        req.on('end', () => resolve(buf));
        req.on('error', () => resolve(buf));
    });
}
function htmlPage(title, bodyHtml) {
    return `<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>${title}</title>
<style>body{font:15px/1.6 -apple-system,Segoe UI,sans-serif;max-width:560px;margin:64px auto;padding:0 20px;color:#222}
h2{margin:0 0 12px}code{background:#f3f3f3;padding:2px 6px;border-radius:4px}
input{width:100%;box-sizing:border-box;padding:10px;font:13px monospace;border:1px solid #ccc;border-radius:6px;margin:8px 0}
button{padding:10px 18px;border:0;border-radius:6px;background:#2a6df4;color:#fff;font-size:14px;cursor:pointer}
.ok{color:#1a7f37}.warn{color:#b35900}</style>
<body>${bodyHtml}</body></html>`;
}
/**
 * 起本地 SSO 回调服务并打开浏览器登录。
 *
 * 回调页面为**前端驱动调试页**：
 * - GET /callback：返回 HTML（内嵌 JS）。页面 JS：① 读 `document.cookie` 并展示
 *   ② 解析出 INNER_AUTHENTICATION token 展示 ③ 前端 fetch loginServer 的 getUserByToken
 *   展示用户信息（验证接口/CORS）④ 把 token POST 回本地 /complete 由服务端权威写登录身份。
 *   服务端读到的 cookie（req.headers.cookie，含 HttpOnly）也注入页面，覆盖前端 document.cookie 读不到的情况。
 * - POST /complete：前端回传 {token} → loginWithToken → 写 identity → resolveComplete → 返回 JSON。
 * - POST /callback：粘 token 兜底表单。
 *
 * complete 在登录成功时 resolve；调用方拿到后应 close()。
 */
export function startSsoLogin(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const callbackHost = cfg.loginEndpoints?.callbackHost || DEFAULT_CALLBACK_HOST;
    const port = Number(cfg.loginEndpoints?.callbackPort) || DEFAULT_CALLBACK_PORT;
    const callbackUrl = `http://${callbackHost}:${port}/callback`;
    const ssoBase = cfg.loginEndpoints?.ssoLoginUrl ?? 'https://zpsso.zhaopin.com/login';
    const ssoUrl = `${ssoBase}?service=${encodeURIComponent(callbackUrl)}`;
    // 前端 fetch 用的 getUserByToken 基址（不含 token）。
    const loginBase = cfg.loginServer?.replace(/\/+$/, '') ?? '';
    const userByTokenEp = cfg.loginEndpoints?.userByToken ?? '';
    const userByTokenBase = loginBase && userByTokenEp ? `${loginBase}${userByTokenEp}?token=` : '';
    let resolveComplete;
    const complete = new Promise((r) => (resolveComplete = r));
    const fallbackForm = (note) => htmlPage('vbstrat 登录', `<h2 class="warn">未能自动取到登录凭据</h2>
       <p>${note}</p>
       <p>请在已登录的浏览器里打开 devtools → Application → Cookies →
          <code>zpsearch.zhaopin.com</code> → 复制 <code>${TOKEN_COOKIE}</code> 的值，粘到下面：</p>
       <form method="POST" action="/callback">
         <input name="token" placeholder="粘贴 ${TOKEN_COOKIE} 的值" autofocus>
         <button type="submit">完成登录</button>
       </form>`);
    /**
     * 前端驱动 callback 页面。默认只显示结果（成功/失败）；右上角「调试」按钮展开技术细节。
     * 流程：① 读 cookie → ② 归一化 token → ③ POST /complete 让服务端写 identity → ④ 渲染结果。
     * 前端调 getUserByToken 仅用于调试展示；权威结果以服务端 /complete 为准。
     */
    const debugPage = (serverCookie) => {
        const js = `(function(){` +
            `var TOKEN=${JSON.stringify(TOKEN_COOKIE)};` +
            `var API=${JSON.stringify(userByTokenBase)};` +
            `var SRV=${JSON.stringify(serverCookie || '')};` +
            `function $(id){return document.getElementById(id);}` +
            `function pick(s,n){var a=(s||'').split(';');for(var i=0;i<a.length;i++){var x=a[i].trim();if(x.indexOf(n+'=')===0)return x.slice(n.length+1);}return '';}` +
            // cookie 原值是 base64("Bearer <JWT>")；JWT 形态直接用，否则 atob 一层
            `function normToken(t){if(!t)return '';t=t.trim();if(/^(Bearer\\s+)?[\\w-]+\\.[\\w-]+\\.[\\w-]+$/.test(t))return t;try{var d=atob(t);if(/[\\w-]+\\.[\\w-]+\\.[\\w-]+/.test(d))return d.trim();}catch(e){}return t;}` +
            // 状态切换：成功页/失败页/加载中
            `function showOk(u){$('loading').style.display='none';$('result').style.display='block';$('rIcon').textContent='✓';$('rIcon').className='icon ok';$('rTitle').textContent='登录成功';$('rDesc').textContent=(u&&u.cnName?u.cnName+'（':'')+(u&&u.loginName?u.loginName:'')+(u&&u.empId?', empId='+u.empId+'）':(u&&u.cnName?'）':''));$('rHint').textContent='请关闭此页面，回到终端继续。';}` +
            `function showFail(msg){$('loading').style.display='none';$('result').style.display='block';$('rIcon').textContent='✗';$('rIcon').className='icon err';$('rTitle').textContent='登录失败';$('rDesc').textContent=msg||'未知错误';$('rHint').textContent='可点右上角"调试"查看详情，或在调试面板用粘贴 token 兜底。';}` +
            // 调试面板填充
            `var rawToken=pick(document.cookie,TOKEN)||pick(SRV,TOKEN);` +
            `var token=normToken(rawToken);` +
            `$('dFront').textContent=document.cookie||'(document.cookie 为空 / 多半 HttpOnly)';` +
            `$('dServer').textContent=SRV||'(服务端未收到 cookie)';` +
            `$('dToken').textContent=rawToken?(rawToken+'\\n\\n→ 归一化后:\\n'+token):'(两处都没解析到 '+TOKEN+')';` +
            // 前端 fetch（调试面板里展示，不影响主流程）
            `if(token&&API){$('dApiStatus').textContent='请求中…';fetch(API+encodeURIComponent(token),{credentials:'include'}).then(function(r){return r.text();}).then(function(t){$('dApi').textContent=t;$('dApiStatus').textContent='✓ 成功';}).catch(function(e){$('dApiStatus').textContent='✗ 失败: '+e.message;});}else{$('dApiStatus').textContent=token?'(未配 loginServer)':'(无 token)';}` +
            // 主流程：服务端权威写 identity → 决定显示成功还是失败
            `if(token){fetch('/complete',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:token})}).then(function(r){return r.json();}).then(function(d){$('dSrv').textContent=JSON.stringify(d,null,2);$('dSrvStatus').textContent=d.ok?'✓ 已写入登录身份':'✗ '+ (d.error||'失败');if(d.ok){showOk(d.user);}else{showFail(d.error||'服务端写入失败');}}).catch(function(e){$('dSrvStatus').textContent='请求失败: '+e.message;showFail('回传服务端失败: '+e.message);});}` +
            `else{showFail('未在 cookie 中拿到 '+TOKEN+'，请用调试面板的兜底表单粘贴 token。');}` +
            // 调试切换 + 兜底表单提交
            `$('dToggle').onclick=function(){var d=$('debug');var open=d.classList.toggle('open');$('dToggle').textContent=open?'关闭调试':'调试';};` +
            `})();`;
        return `<!doctype html><html lang="zh"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>vbstrat 登录</title>
<style>
*{box-sizing:border-box}
body{font:15px/1.6 -apple-system,"Helvetica Neue","PingFang SC","Microsoft YaHei",sans-serif;margin:0;color:#1f2328;background:#f6f8fa;min-height:100vh;display:flex;align-items:center;justify-content:center;padding:24px}
.toggle{position:fixed;top:16px;right:16px;padding:8px 14px;border:1px solid #d0d7de;border-radius:6px;background:#fff;color:#57606a;cursor:pointer;font-size:13px;z-index:10}
.toggle:hover{background:#f3f4f6;color:#1f2328}
.card{background:#fff;border:1px solid #d0d7de;border-radius:12px;padding:48px 40px;max-width:480px;width:100%;box-shadow:0 1px 3px rgba(0,0,0,0.04);text-align:center}
.icon{font-size:48px;line-height:1;margin-bottom:16px;display:inline-flex;align-items:center;justify-content:center;width:72px;height:72px;border-radius:50%;font-weight:600}
.icon.ok{color:#1a7f37;background:#dafbe1}
.icon.err{color:#cf222e;background:#ffebe9}
.icon.loading{color:#9a6700;background:#fff8c5;font-size:28px}
h2{margin:0 0 8px;font-size:22px;font-weight:600}
.desc{color:#57606a;font-size:15px;margin:0 0 12px;word-break:break-all}
.hint{color:#8c959f;font-size:13px;margin:0}
@keyframes spin{to{transform:rotate(360deg)}}
.spin{display:inline-block;animation:spin 1s linear infinite}
.debug{position:fixed;top:0;right:-560px;width:540px;max-width:100vw;height:100vh;background:#fff;border-left:1px solid #d0d7de;box-shadow:-4px 0 16px rgba(0,0,0,0.06);transition:right .25s ease;overflow-y:auto;padding:64px 24px 24px}
.debug.open{right:0}
.debug h3{font-size:13px;font-weight:600;color:#57606a;text-transform:uppercase;letter-spacing:.5px;margin:24px 0 8px;padding-bottom:6px;border-bottom:1px solid #eaeef2}
.debug h3:first-child{margin-top:0}
.debug pre{background:#f6f8fa;border:1px solid #eaeef2;border-radius:6px;padding:10px 12px;font:12px/1.5 ui-monospace,Menlo,Consolas,monospace;white-space:pre-wrap;word-break:break-all;max-height:200px;overflow:auto;margin:0;color:#1f2328}
.debug .status{color:#1a7f37;font-weight:500;font-size:12px;margin-left:8px}
.debug form{display:flex;gap:8px;margin-top:8px}
.debug input{flex:1;padding:8px 10px;font:12px ui-monospace,Menlo,monospace;border:1px solid #d0d7de;border-radius:6px;min-width:0}
.debug button[type=submit]{padding:8px 14px;border:0;border-radius:6px;background:#1f6feb;color:#fff;cursor:pointer;font-size:13px;white-space:nowrap}
</style>
<body>
<button class="toggle" id="dToggle">调试</button>
<div class="card" id="loading">
  <div class="icon loading"><span class="spin">⟳</span></div>
  <h2>正在完成登录…</h2>
  <p class="desc">读取登录凭据并写入身份</p>
</div>
<div class="card" id="result" style="display:none">
  <div class="icon" id="rIcon"></div>
  <h2 id="rTitle"></h2>
  <p class="desc" id="rDesc"></p>
  <p class="hint" id="rHint"></p>
</div>
<aside class="debug" id="debug">
  <h3>① document.cookie（前端读取）</h3><pre id="dFront"></pre>
  <h3>② 服务端收到的 Cookie 头</h3><pre id="dServer"></pre>
  <h3>③ 解析出的 ${TOKEN_COOKIE}（含归一化）</h3><pre id="dToken"></pre>
  <h3>④ 前端调 getUserByToken<span class="status" id="dApiStatus"></span></h3><pre id="dApi"></pre>
  <h3>⑤ 服务端写入 identity<span class="status" id="dSrvStatus"></span></h3><pre id="dSrv"></pre>
  <h3>兜底：粘 token 完成登录</h3>
  <form method="POST" action="/callback">
    <input name="token" placeholder="粘贴 ${TOKEN_COOKIE} 值（cookie 原值或解码后均可）">
    <button type="submit">完成登录</button>
  </form>
</aside>
<script>${js}</script>
</body></html>`;
    };
    /** 用 token 完成登录并 resolve；返回 LoginResult。 */
    const completeLogin = async (token) => {
        const result = await loginWithToken(token, { cwd, cfg });
        if (!result.error && result.identity)
            resolveComplete(result);
        return result;
    };
    const server = http.createServer(async (req, res) => {
        const u = new URL(req.url ?? '/', `http://${callbackHost}:${port}`);
        // 前端回传 token，服务端权威写 identity，返回 JSON。
        if (req.method === 'POST' && u.pathname === '/complete') {
            const body = await readBody(req);
            let token = '';
            try {
                token = String(JSON.parse(body)?.token ?? '').trim();
            }
            catch {
                /* 非 JSON，token 留空 */
            }
            const result = token ? await completeLogin(token) : { available: true, error: '缺 token' };
            res.writeHead(200, { 'Content-Type': 'application/json; charset=utf-8' });
            res.end(JSON.stringify({
                ok: !result.error && !!result.identity,
                user: result.user,
                identity: result.identity,
                error: result.error,
            }));
            return;
        }
        if (u.pathname !== '/callback') {
            res.writeHead(404, { 'Content-Type': 'text/plain; charset=utf-8' });
            res.end('not found');
            return;
        }
        // 粘 token 兜底表单（POST /callback）。
        if (req.method === 'POST') {
            const body = await readBody(req);
            const token = new URLSearchParams(body).get('token')?.trim();
            if (!token) {
                res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
                res.end(fallbackForm('没收到 token，请重新粘贴。'));
                return;
            }
            const result = await completeLogin(token);
            if (result.error || !result.identity) {
                res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
                res.end(fallbackForm(`换取用户信息失败：${result.error ?? '未知错误'}。token 可能失效，请重试。`));
                return;
            }
            const us = result.user ?? {};
            res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
            res.end(htmlPage('vbstrat 登录成功', `<h2 class="ok">✓ 登录成功</h2><p>${us.cnName ?? ''}（loginName=${us.loginName}，empId=${us.empId}）</p>
           <p>身份已加密写入本地，可关闭此页回终端。</p>`));
            return;
        }
        // GET /callback：返回前端驱动调试页，注入服务端读到的 cookie 头。
        res.writeHead(200, { 'Content-Type': 'text/html; charset=utf-8' });
        res.end(debugPage(req.headers.cookie ?? ''));
    });
    // listen 出错（最常见：端口被上次未退出的登录进程占着）不让进程崩，转成 complete 的 reject。
    server.on('error', (e) => {
        const msg = e?.code === 'EADDRINUSE'
            ? `端口 ${port} 已被占用（多半是上次 login 未退出）。请关掉旧的 login 进程，或改 config.loginEndpoints.callbackPort。`
            : `回调服务启动失败: ${e?.message ?? e}`;
        resolveComplete({ available: true, error: msg });
    });
    // 绑 127.0.0.1：callbackHost 经 hosts 解析到本机即命中。
    server.listen(port, '127.0.0.1');
    if (opts.openBrowserUrl !== false)
        openBrowser(ssoUrl);
    return { port, callbackHost, callbackUrl, ssoUrl, complete, close: () => server.close() };
}
/**
 * 从 config 读 callbackHost 并确保其映射到 127.0.0.1。
 * SSO 流程启动前调用，把"用户手动改 hosts"这步也自动化掉。
 */
export async function ensureCallbackHostMapped(opts = {}) {
    const cfg = opts.cfg ?? getConfig(opts.cwd ?? process.cwd());
    const host = cfg.loginEndpoints?.callbackHost || DEFAULT_CALLBACK_HOST;
    return ensureHostMapped(host);
}
/**
 * 确保已登录：有真实凭据则直接返回；否则
 *   ① 自动把 callbackHost 写进 hosts（已有则跳过；提权失败给手动指引）
 *   ② 起本地回调 + 打开浏览器走 SSO
 *   ③ 阻塞等待回调拿到凭据
 *
 * 写操作前置调用——「检测到需要 operatorId 即直接走 SSO」。
 *
 * @param opts.onPrompt     登录开始时回调，接收引导文案与 hosts 结果。
 * @param opts.skipHosts    跳过 hosts 自动映射（用户已自己改好/CI 环境）。
 * @param opts.timeoutMs    等待回调超时（默认不超时，靠 Ctrl+C 中断）。
 */
export async function ensureLoggedIn(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    if (hasRealCreds(cwd)) {
        return { ok: true, alreadyLoggedIn: true, identity: getIdentity(cwd) };
    }
    // 先自动把 callbackHost 写进 hosts；失败不阻断（onPrompt 会带出 manualHint，让用户兜底）。
    const hosts = opts.skipHosts ? undefined : await ensureCallbackHostMapped({ cwd, cfg: opts.cfg });
    const handle = startSsoLogin({ cwd, cfg: opts.cfg, openBrowserUrl: opts.openBrowserUrl });
    if (opts.onPrompt) {
        opts.onPrompt({
            ssoUrl: handle.ssoUrl,
            callbackUrl: handle.callbackUrl,
            callbackHost: handle.callbackHost,
            hosts,
        });
    }
    try {
        const result = opts.timeoutMs
            ? await Promise.race([
                handle.complete,
                new Promise((_, rej) => setTimeout(() => rej(new Error(`等待登录回调超时（${opts.timeoutMs}ms）`)), opts.timeoutMs)),
            ])
            : await handle.complete;
        if (result.error || !result.identity) {
            return { ok: false, result, hosts, error: result.error ?? '登录未完成' };
        }
        return { ok: true, result, hosts, identity: getIdentity(cwd) };
    }
    catch (e) {
        return { ok: false, hosts, error: e?.message ?? '登录失败' };
    }
    finally {
        handle.close();
    }
}
