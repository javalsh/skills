/**
 * 操作身份（ERP 账号 → username/operatorId）与 skill 能力权限。
 *
 * 设计：
 * - 当前操作身份记录在 ~/.vbstrat/state（AES-256-GCM 加密）：{ erp, username?, operatorId?, resolvedAt?, hasVibeSkill? }。
 *   密钥机器绑定（~/.vbstrat/.key，首次随机生成），文件内容被篡改时 authTag 验证失败立即拒绝。
 *   它表达「以谁的 ERP 账号操作」，是所有 skill 能力的前置确认。businessType 是逐次操作的入参（写命令各自 --business
 *   或在策略 payload 里），不属于稳定身份，不落身份文件。
 * - resolveIdentityByErp 调 metaEndpoints.identityByErp 把 ERP 解析成凭据；端点为空时返回 todo（接口未接入），
 *   此时只记录 erp，真实凭据需走 vbstrat login 获取。
 * - checkWriteGate：所有 skill 能力的权限门槛——要求 ① 已记录 erp
 *   ② 含真实凭据 username/operatorId（hasRealCreds，由 vbstrat login 写入）。缺一即拒绝，不允许使用任何 skill 能力。
 * - checkVibeSkillPermission：所有操作的统一权限门槛——登录后调安全接口校验是否拥有 vibe-skill 使用权；
 *   结果缓存在身份文件（hasVibeSkill），重新登录后自动清除并重新校验。
 */
import path from 'path';
import os from 'os';
import * as fs from 'fs';
import crypto from 'crypto';
import { getConfig, buildMetaUrl, buildUrl, httpPostJson, httpGet } from './client.js';
import { getOperatorId } from './operator.js';
// ── 存储路径（~/.vbstrat/，机器级，与工作目录无关） ──────────────────────────────
const VBSTRAT_DIR = path.join(os.homedir(), '.vbstrat');
/** AES-256-GCM 密钥文件（首次随机生成，0600） */
const KEY_FILE = path.join(VBSTRAT_DIR, '.key');
/** 加密身份文件（替代原 vbstrat/context/identity.json） */
const IDENTITY_FILE = path.join(VBSTRAT_DIR, 'state');
/** 确保 ~/.vbstrat/ 目录存在（幂等，权限 700）。 */
function ensureVbstratDir() {
    fs.mkdirSync(VBSTRAT_DIR, { recursive: true });
    try {
        fs.chmodSync(VBSTRAT_DIR, 0o700);
    }
    catch { /* 非致命 */ }
}
/**
 * 读取（或首次生成）机器绑定的 256-bit 密钥。
 * 密钥存 KEY_FILE（0600），不存在时随机生成并写入，后续读取复用。
 */
function ensureKey() {
    ensureVbstratDir();
    if (fs.existsSync(KEY_FILE)) {
        return Buffer.from(fs.readFileSync(KEY_FILE, 'utf8').trim(), 'base64');
    }
    const key = crypto.randomBytes(32);
    fs.writeFileSync(KEY_FILE, key.toString('base64') + '\n', { encoding: 'utf8', mode: 0o600 });
    return key;
}
/**
 * AES-256-GCM 加密身份对象。
 * 返回 "<iv>.<authTag>.<ciphertext>"（均 base64），
 * authTag 保证完整性：任何字节被篡改时解密都会抛 authenticate 异常。
 */
function encryptIdentity(data) {
    const key = ensureKey();
    const iv = crypto.randomBytes(16);
    const cipher = crypto.createCipheriv('aes-256-gcm', key, iv);
    const encrypted = Buffer.concat([cipher.update(JSON.stringify(data), 'utf8'), cipher.final()]);
    const tag = cipher.getAuthTag();
    return [iv.toString('base64'), tag.toString('base64'), encrypted.toString('base64')].join('.');
}
/**
 * AES-256-GCM 解密。
 * 格式不合法或 authTag 验证失败时抛异常，由 getIdentity 统一捕获处理。
 */
function decryptIdentity(encoded) {
    const parts = encoded.trim().split('.');
    if (parts.length !== 3)
        throw new Error('invalid identity format');
    const [ivB64, tagB64, dataB64] = parts;
    const key = ensureKey();
    const decipher = crypto.createDecipheriv('aes-256-gcm', key, Buffer.from(ivB64, 'base64'));
    decipher.setAuthTag(Buffer.from(tagB64, 'base64'));
    const decrypted = Buffer.concat([
        decipher.update(Buffer.from(dataB64, 'base64')),
        decipher.final(), // authTag 不匹配时在此抛出异常
    ]);
    return JSON.parse(decrypted.toString('utf8'));
}
/** 篡改警告去重：同一进程只打印一次 */
let _tamperedWarned = false;
/**
 * 读取当前操作身份（无文件返回空对象）。
 * 文件被篡改（authTag 校验失败）时打印警告并返回空对象，表现为未登录，不使用被污染的数据。
 */
export function getIdentity(cwd = process.cwd()) {
    if (!fs.existsSync(IDENTITY_FILE))
        return {};
    try {
        const encoded = fs.readFileSync(IDENTITY_FILE, 'utf8');
        return decryptIdentity(encoded);
    }
    catch (e) {
        const msg = e?.message ?? '';
        if (msg.includes('authenticate') || msg.includes('auth') || msg.includes('invalid identity')) {
            if (!_tamperedWarned) {
                console.error('⚠️  身份文件已损坏或被篡改，需要重新登录：vbstrat login');
                console.error(`    文件位置：${IDENTITY_FILE}`);
                _tamperedWarned = true;
            }
            return {};
        }
        throw e;
    }
}
/** 合并写入身份（部分字段更新，保留其余，加密存储）。 */
export function setIdentity(patch, cwd = process.cwd()) {
    ensureVbstratDir();
    const merged = { ...getIdentity(cwd), ...patch };
    fs.writeFileSync(IDENTITY_FILE, encryptIdentity(merged) + '\n', { encoding: 'utf8', mode: 0o600 });
    return merged;
}
/** 清除当前操作身份（删除加密文件）。 */
export function clearIdentity(cwd = process.cwd()) {
    const existed = fs.existsSync(IDENTITY_FILE);
    if (existed)
        fs.rmSync(IDENTITY_FILE);
    return { cleared: existed, file: IDENTITY_FILE };
}
/**
 * 按 ERP 账号解析 username/operatorId。
 * metaEndpoints.identityByErp 为空时返回 todo（接口未接入），不伪造。
 */
export async function resolveIdentityByErp(erp, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.identityByErp;
    if (!endpoint) {
        return {
            erp,
            available: false,
            todo: 'ERP 身份解析接口未接入。请在 config.json 的 metaEndpoints.identityByErp 填写后启用；当前仅记录 ERP 账号，凭据请走 vbstrat login 获取。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { erp }, cfg);
    if (!res.ok)
        return { erp, available: true, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { erp, available: true, url, status: res.status, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const identity = {
        username: data?.username != null ? String(data.username) : undefined,
        operatorId: data?.operatorId != null ? String(data.operatorId) : undefined,
    };
    return { erp, available: true, url, status: res.status, identity };
}
/** 占位符判定：空串或含尖括号视为未配置。 */
function isPlaceholder(v) {
    if (v == null)
        return true;
    const s = String(v).trim();
    return s === '' || s.includes('<') || s.includes('>');
}
/**
 * 是否含「真实凭据」：username + operatorId 都非占位、非空。
 * 统一从登录身份（~/.vbstrat/state，与 identity get 同源）读取——由 vbstrat login（走 SSO）写入；
 * operatorId 额外支持 operator.json 手动覆盖。未登录则不通过，skill 能力门槛拦下。
 */
export function hasRealCreds(cwd = process.cwd()) {
    const id = getIdentity(cwd);
    if (isPlaceholder(id.username))
        return false;
    // operatorId：operator.json 手动覆盖优先，其次登录身份 state（login 写入）
    const operatorId = getOperatorId(cwd).operatorId || id.operatorId || '';
    return !isPlaceholder(operatorId);
}
/**
 * Skill 能力权限门槛（原"写操作门槛"，现扩展为所有 skill 能力的统一入口检查）。
 * 通过条件：① identity 已记录 erp ② 登录身份含真实凭据（username + operatorId，由 vbstrat login 写入）。
 * 不通过时返回逐条原因 + 修复指引，调用方据此拒绝并提示用户，不发真实请求。
 *
 * businessType 是逐次操作的入参（写命令各自 --business 或在策略 payload 里），不在此门槛校验。
 */
export function checkWriteGate(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const identity = getIdentity(cwd);
    const reasons = [];
    if (!identity.erp || String(identity.erp).trim() === '') {
        reasons.push('未确认操作人身份。请先 vbstrat login 登录（会自动记录你的账号），或 vbstrat identity set --erp <ERP账号>。');
    }
    if (!hasRealCreds(cwd)) {
        reasons.push('未登录或凭据不全（缺 username/operatorId）。' +
            '请先 vbstrat login 走统一登录获取凭据（或 vbstrat operator set --id <你的用户ID> 临时设 operatorId）。');
    }
    return { allowed: reasons.length === 0, reasons, identity };
}
/**
 * 校验当前登录用户是否拥有 Vibe Skill 使用权限。
 *
 * 逻辑：
 * 1. 身份文件里已缓存 hasVibeSkill 且非 force 刷新时，直接返回缓存结果（不发网络请求）。
 * 2. 否则调安全接口 /api/security/hasVibeSkill?username=<erp>，将结果写回身份文件缓存。
 * 3. 重新登录时外部应传 force=true（或直接 clearVibeSkillCache）让权限重新校验。
 */
export async function checkVibeSkillPermission(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const identity = getIdentity(cwd);
    // 直接返回缓存（非强制刷新）
    if (!opts.force && identity.hasVibeSkill !== undefined) {
        return { hasPermission: !!identity.hasVibeSkill, cached: true, username: identity.erp };
    }
    const erp = identity.erp;
    if (!erp || String(erp).trim() === '') {
        return { hasPermission: false, cached: false, error: '未找到登录身份（erp 为空），请先 vbstrat login' };
    }
    try {
        const cfg = getConfig(cwd);
        const url = buildUrl(cfg, '/api/security/hasVibeSkill', { username: erp });
        const res = await httpGet(url, cfg);
        if (!res.ok) {
            return {
                hasPermission: false,
                cached: false,
                username: erp,
                error: `权限校验接口请求失败（HTTP ${res.status}）：${res.error ?? res.text ?? ''}`,
            };
        }
        const hasPermission = !!(res.json?.hasPermission);
        // 写回缓存
        setIdentity({ hasVibeSkill: hasPermission, vibeSkillCheckedAt: new Date().toISOString() }, cwd);
        return { hasPermission, cached: false, username: erp };
    }
    catch (e) {
        return { hasPermission: false, cached: false, username: erp, error: e?.message ?? '权限校验异常' };
    }
}
/**
 * 清除权限缓存（重新登录时调用，使下次操作重新校验权限）。
 */
export function clearVibeSkillCache(cwd = process.cwd()) {
    const identity = getIdentity(cwd);
    if (identity.hasVibeSkill !== undefined || identity.vibeSkillCheckedAt !== undefined) {
        const { hasVibeSkill: _a, vibeSkillCheckedAt: _b, ...rest } = identity;
        ensureVbstratDir();
        fs.writeFileSync(IDENTITY_FILE, encryptIdentity(rest) + '\n', { encoding: 'utf8', mode: 0o600 });
    }
}
