/**
 * 通用 HTTP 客户端：读取 config.json，封装鉴权头与 GET/POST。
 * 使用 Node 18+ 内置 fetch。
 */
import { loadConfig } from '../artifact-graph/paths.js';
import { getIdentity } from './identity.js';
export function getConfig(cwd = process.cwd()) {
    return loadConfig(cwd);
}
/**
 * 鉴权头【唯一决策点】。`username`（AES 密文，由 vbstrat login 写入加密身份）**只在 gatewayServerPre 域**的请求上加——
 * meta / actuator / login 等其它域不需要、也不应带它。靠 URL 前缀判断域，各调用点一律不感知鉴权。
 * 网关侧（manager-server AuthorizationInterceptor）对限流名单接口（/api/elastic/query、/api/solr/dsl 等）
 * 按 username 计数限流：头缺失会 NPE 500、明文会 base64 解码 500，所以密文头的取舍只能收在这里。
 */
function authHeaders(cfg, url, cwd = process.cwd()) {
    if (!isGatewayServerPre(cfg, url))
        return {};
    const id = readIdentityCreds(cwd);
    return id.username ? { username: id.username } : {};
}
/** url 是否落在 gatewayServerPre 域（前缀匹配，归一化尾斜杠）。 */
function isGatewayServerPre(cfg, url) {
    const base = (cfg.gatewayServerPre ?? '').replace(/\/+$/, '');
    if (!base)
        return false;
    return url === base || url.startsWith(base + '/') || url.startsWith(base + '?');
}
/** 读登录凭据（username AES 密文）。唯一来源：~/.vbstrat/state（vbstrat login 写入的加密身份）。
 *  无凭据返回空对象，不抛错。 */
function readIdentityCreds(cwd) {
    try {
        const username = getIdentity(cwd).username;
        if (typeof username === 'string' && username)
            return { username };
    }
    catch {
        /* 身份文件异常视为未登录 */
    }
    return {};
}
/** 拼接 baseURL + path + query */
export function buildUrl(cfg, endpointPath, query) {
    const base = cfg.gatewayServerPre.replace(/\/+$/, '');
    const url = new URL(base + endpointPath);
    if (query) {
        for (const [k, v] of Object.entries(query)) {
            if (v !== undefined && v !== '')
                url.searchParams.set(k, v);
        }
    }
    return url.toString();
}
/** 拼接 metaServer 基址 + path + query（meta 后台接口专用） */
export function buildMetaUrl(cfg, endpointPath, query) {
    if (!cfg.metaServer)
        throw new Error('config.metaServer 未配置');
    const base = cfg.metaServer.replace(/\/+$/, '');
    const url = new URL(base + endpointPath);
    if (query) {
        for (const [k, v] of Object.entries(query)) {
            if (v !== undefined && v !== '')
                url.searchParams.set(k, v);
        }
    }
    return url.toString();
}
/** 非 2xx 时统一生成可诊断的 error：带响应体摘要；gateway 域未登录再补登录指引。 */
function describeHttpFailure(cfg, url, status, text, json, cwd = process.cwd()) {
    const bodySnippet = (json ? JSON.stringify(json) : text ?? '').slice(0, 300);
    let msg = `HTTP ${status}`;
    if (bodySnippet)
        msg += `: ${bodySnippet}`;
    if (isGatewayServerPre(cfg, url) && !readIdentityCreds(cwd).username) {
        msg += '（gateway-server-pre 域接口需要登录后的 username 鉴权头，当前未登录——请先 vbstrat login）';
    }
    return msg;
}
export async function httpGet(url, cfg) {
    try {
        const res = await fetch(url, { headers: authHeaders(cfg, url) });
        const text = await res.text();
        let json;
        try {
            json = JSON.parse(text);
        }
        catch {
            /* keep text */
        }
        const error = res.ok ? undefined : describeHttpFailure(cfg, url, res.status, text, json);
        return { ok: res.ok, status: res.status, json, text: json ? undefined : text, url, error };
    }
    catch (e) {
        return { ok: false, status: 0, url, error: e?.message ?? 'connection failed' };
    }
}
export async function httpPostJson(url, body, cfg) {
    try {
        const res = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json', ...authHeaders(cfg, url) },
            body: typeof body === 'string' ? body : JSON.stringify(body),
        });
        const text = await res.text();
        let json;
        try {
            json = JSON.parse(text);
        }
        catch {
            /* keep text */
        }
        const error = res.ok ? undefined : describeHttpFailure(cfg, url, res.status, text, json);
        return { ok: res.ok, status: res.status, json, text: json ? undefined : text, url, error };
    }
    catch (e) {
        return { ok: false, status: 0, url, error: e?.message ?? 'connection failed' };
    }
}
