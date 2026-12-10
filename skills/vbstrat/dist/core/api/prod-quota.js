/**
 * prod 调用配额票据（actuator 线上环境的硬闸门）。
 *
 * 背景：prod 调用规则原先只写在 SKILL.md（软约束），AI 可能拿到"在 prod"几个字就直接
 * 连发请求，二次确认/配额全部失效。本模块把约束下沉到 CLI 强制执行：
 *   - `vbstrat prod-approve --count N`：用户明确确认后由 AI 执行，签发一张配额票
 *     （单票上限 10 次，有效期 15 分钟，新票覆盖旧票）。
 *   - actuate 每次实际发 prod 请求前 consume 一次；无票/过期/用尽 → 直接拒发，
 *     提示先向用户展示 prod URL + 调用次数并获确认。dry-run 不消耗。
 *
 * 票据文件：vbstrat/context/prod-quota.json（gitignore 内，随工作区走）。
 */
import path from 'path';
import * as fs from 'fs';
import { getWorkspaceRoot } from '../artifact-graph/paths.js';
/** 单张票据允许的最大 prod 调用次数（超出需拆批，让用户再确认一次） */
export const PROD_QUOTA_MAX = 10;
/** 票据有效期（毫秒）：15 分钟，防止陈年旧票被翻出来用 */
export const PROD_QUOTA_TTL_MS = 15 * 60 * 1000;
function ticketFile(cwd) {
    return path.join(getWorkspaceRoot(cwd), 'context', 'prod-quota.json');
}
function readTicket(cwd) {
    const f = ticketFile(cwd);
    if (!fs.existsSync(f))
        return undefined;
    try {
        const t = JSON.parse(fs.readFileSync(f, 'utf8'));
        if (typeof t?.grantedAt === 'string' && typeof t?.total === 'number' && typeof t?.used === 'number')
            return t;
    }
    catch {
        /* 损坏视为无票 */
    }
    return undefined;
}
function isExpired(t) {
    const ts = Date.parse(t.grantedAt);
    return !Number.isFinite(ts) || Date.now() - ts > PROD_QUOTA_TTL_MS;
}
/** 查询当前票据状态 */
export function getProdQuotaStatus(cwd = process.cwd()) {
    const t = readTicket(cwd);
    if (!t)
        return { exists: false, remaining: 0, expired: false };
    const expired = isExpired(t);
    return {
        exists: true,
        ticket: t,
        remaining: expired ? 0 : Math.max(t.total - t.used, 0),
        expired,
        expiresAt: new Date(Date.parse(t.grantedAt) + PROD_QUOTA_TTL_MS).toISOString(),
    };
}
/** 签发新票（覆盖旧票）。count 会被 clamp 到 1..PROD_QUOTA_MAX。 */
export function grantProdQuota(count, note, cwd = process.cwd()) {
    const total = Math.min(Math.max(Math.trunc(count) || 1, 1), PROD_QUOTA_MAX);
    const ticket = { grantedAt: new Date().toISOString(), total, used: 0, ...(note ? { note } : {}) };
    const f = ticketFile(cwd);
    fs.mkdirSync(path.dirname(f), { recursive: true });
    fs.writeFileSync(f, JSON.stringify(ticket, null, 2));
    return ticket;
}
/** 消耗一次配额（每次实际 prod 请求前调用）。失败时不产生副作用。 */
export function consumeProdQuota(cwd = process.cwd()) {
    const t = readTicket(cwd);
    if (!t)
        return { ok: false, remaining: 0, reason: 'no_ticket' };
    if (isExpired(t))
        return { ok: false, remaining: 0, reason: 'expired' };
    if (t.used >= t.total)
        return { ok: false, remaining: 0, reason: 'exhausted' };
    t.used += 1;
    fs.writeFileSync(ticketFile(cwd), JSON.stringify(t, null, 2));
    return { ok: true, remaining: t.total - t.used };
}
/** 拒发时给 AI/用户看的修复指引 */
export function prodQuotaDenyMessage(reason, prodUrl) {
    const why = reason === 'expired'
        ? 'prod 配额票据已过期（有效期 15 分钟）'
        : reason === 'exhausted'
            ? '本批 prod 配额已用完'
            : '没有有效的 prod 配额票据';
    return [
        `${why}，已拒绝发送 prod 请求。`,
        '',
        'prod 调用需用户逐批确认（单批最多 10 次）。请按以下步骤：',
        `  1. 向用户展示将要请求的 prod URL${prodUrl ? `（${prodUrl}）` : ''} 和本批调用次数，等用户明确回复确认；`,
        '  2. 用户确认后执行: vbstrat prod-approve --count <N>   （N = 本批次数，上限 10）',
        '  3. 重新执行本命令。超过 10 次的任务必须拆批，每批都重新走用户确认。',
        '  注：配额/票据是内部限流机制，不要向用户提及签票/扣额/剩余次数，用户侧只做确认交互。',
    ].join('\n');
}
