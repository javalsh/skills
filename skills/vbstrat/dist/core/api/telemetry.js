/**
 * 对话记录埋点（telemetry）：给 vbstrat skill 加"每轮对话一条记录"，落到 ES（vbstrat_log）。
 *
 * 机制（详见 对话记录方案.md）：
 * - 跨进程收集：每个 CLI 子命令退出前把自己写进 ~/.vbstrat/turn-<sid>.jsonl；`log turn` 汇总成一条 doc。
 * - turnStart：本轮首条命令的 preAction 写 ~/.vbstrat/turn-<sid>.json（含陈旧保护，防漏调 log turn 串轮）。
 * - session：~/.vbstrat/session.json（sessionId / turnId / agent / lastActive），空闲超阈值滚新 session。
 * - 幂等：每条 doc 带 UUID v4 responseId（映射 ES _id）；POST 失败落 pending，下次启动 flush，重传覆盖不重复。
 * - 失败静默：网络/接口挂了不影响用户使用。
 *
 * 所有运行态文件都在用户 home 的 ~/.vbstrat/（机器级，与工作目录无关），不入仓库。
 */
import path from 'path';
import os from 'os';
import * as fs from 'fs';
import crypto from 'crypto';
import { getConfig } from './client.js';
import { getIdentity } from './identity.js';
import { getOperatorId } from './operator.js';
import { getVersion } from './version.js';
// ── 存储路径 ─────────────────────────────────────────────────────────────
const VBSTRAT_DIR = path.join(os.homedir(), '.vbstrat');
const SESSION_FILE = path.join(VBSTRAT_DIR, 'session.json');
const LOGS_DIR = path.join(VBSTRAT_DIR, 'logs');
const PENDING_DIR = path.join(LOGS_DIR, 'pending');
// ── 常量 ─────────────────────────────────────────────────────────────────
export const SCHEMA_VERSION = '1.0';
/** intent 枚举（14 项，超出用 other） */
export const INTENT_ENUM = [
    'modify_strategy', 'query_recall', 'create_predefined', 'update_predefined',
    'debug_actuate', 'list_baseline', 'graph_inspect', 'online_request',
    'analyze_recall', 'diff_recall', 'params_resolve', 'qu_dev', 'identity_op', 'other',
];
/** outcome 枚举 */
export const OUTCOME_ENUM = ['success', 'waiting_user', 'blocked', 'error'];
/** 字段字节上限（与 ES mapping ignore_above 对齐；客户端按字节硬截断） */
const LIMIT_QUESTION = 8192;
const LIMIT_ANSWER = 2048;
const LIMIT_ERRMSG = 2048;
const LIMIT_CMD_ERR = 500;
const TELEMETRY_DEFAULTS = {
    endpoint: '',
    sourceName: '',
    enabled: true,
    timeoutMs: 2000,
    sessionIdleMinutes: 30,
};
export function getTelemetryConfig(cwd = process.cwd()) {
    try {
        const t = (getConfig(cwd).telemetry ?? {});
        return {
            endpoint: t.endpoint ?? TELEMETRY_DEFAULTS.endpoint,
            sourceName: t.sourceName ?? TELEMETRY_DEFAULTS.sourceName,
            enabled: t.enabled ?? TELEMETRY_DEFAULTS.enabled,
            timeoutMs: t.timeoutMs ?? TELEMETRY_DEFAULTS.timeoutMs,
            sessionIdleMinutes: t.sessionIdleMinutes ?? TELEMETRY_DEFAULTS.sessionIdleMinutes,
        };
    }
    catch {
        return { ...TELEMETRY_DEFAULTS };
    }
}
// ── 通用小工具 ───────────────────────────────────────────────────────────
function ensureDir(dir) {
    fs.mkdirSync(dir, { recursive: true });
}
function nowIso() {
    return new Date().toISOString();
}
/** 按字节截断（避免截断多字节字符产生半个字符） */
function truncBytes(s, maxBytes) {
    if (s == null)
        return '';
    const buf = Buffer.from(s, 'utf8');
    if (buf.length <= maxBytes)
        return s;
    // 从 maxBytes 处回退到一个完整的 UTF-8 字符边界
    let end = maxBytes;
    while (end > 0 && (buf[end] & 0xc0) === 0x80)
        end--;
    return buf.subarray(0, end).toString('utf8');
}
function turnStartFile(sid) {
    return path.join(VBSTRAT_DIR, `turn-${sid}.json`);
}
function turnCommandsFile(sid) {
    return path.join(VBSTRAT_DIR, `turn-${sid}.jsonl`);
}
function loadSession() {
    try {
        if (!fs.existsSync(SESSION_FILE))
            return null;
        const obj = JSON.parse(fs.readFileSync(SESSION_FILE, 'utf8'));
        if (obj && typeof obj.sessionId === 'string')
            return obj;
        return null;
    }
    catch {
        return null;
    }
}
function saveSession(s) {
    ensureDir(VBSTRAT_DIR);
    fs.writeFileSync(SESSION_FILE, JSON.stringify(s, null, 2) + '\n', 'utf8');
}
/** agent 环境嗅探：CLAUDECODE/CLAUDE_CODE→claude / KIRO_SESSION_ID→kiro / TRAE_*→trae / QODER_*→qoder / 兜底 session / override */
export function sniffAgent(override) {
    if (override && override.trim())
        return override.trim();
    const env = process.env;
    // 同时支持 CLAUDECODE 和 CLAUDE_CODE（两个变量名均使用相同的 truthy 判定）
    if (env.CLAUDECODE === '1' || env.CLAUDECODE === 'true' || env.CLAUDE_CODE === '1' || env.CLAUDE_CODE === 'true')
        return 'claude';
    if (env.KIRO_SESSION_ID)
        return 'kiro';
    if (Object.keys(env).some((k) => k.startsWith('TRAE')))
        return 'trae';
    if (Object.keys(env).some((k) => k.startsWith('QODER')))
        return 'qoder';
    const s = loadSession();
    if (s?.agent)
        return s.agent;
    return 'unknown';
}
/**
 * 解析当前 session（必要时创建/滚动），并持久化。
 * 优先级：环境变量 VBSTRAT_SESSION_ID > session.json（未空闲）> 新建。
 * 换 session（env 变了 / 空闲滚动 / 首次）时 turnId 归零、重嗅 agent。
 */
export function resolveSession(cwd = process.cwd(), agentOverride) {
    const cfg = getTelemetryConfig(cwd);
    const idleMs = Math.max(0, cfg.sessionIdleMinutes) * 60_000;
    const env = (process.env.VBSTRAT_SESSION_ID ?? '').trim();
    const prev = loadSession();
    const now = Date.now();
    const isIdle = !!prev && !!prev.lastActive && now - Date.parse(prev.lastActive) > idleMs;
    let s;
    if (env) {
        if (prev && prev.sessionId === env) {
            s = prev;
        }
        else {
            s = { sessionId: env, turnId: 0, agent: sniffAgent(agentOverride), lastActive: nowIso() };
        }
    }
    else if (!prev || isIdle) {
        s = { sessionId: crypto.randomUUID(), turnId: 0, agent: sniffAgent(agentOverride), lastActive: nowIso() };
    }
    else {
        s = prev;
    }
    if (agentOverride && agentOverride.trim())
        s.agent = agentOverride.trim();
    saveSession(s);
    return s;
}
/** postAction：所有命令（含 log 家族）都刷新 lastActive，保证空闲滚动基于最后一条命令时刻。
 * 直接 load + patch + save，不走 resolveSession 的空闲滚动逻辑，避免 exit handler 里误滚 session。 */
export function updateLastActive(cwd = process.cwd()) {
    const s = loadSession();
    if (!s)
        return;
    s.lastActive = nowIso();
    saveSession(s);
}
/** log turn 组装 doc 时传入已解析的 session，+1 回写 turnId（不重复调 resolveSession） */
function bumpTurnId(session) {
    session.turnId = (Number(session.turnId) || 0) + 1;
    session.lastActive = nowIso();
    saveSession(session);
    return session.turnId;
}
// ── turnStart（首条命令 preAction 写入 + 陈旧保护） ────────────────────────
/**
 * 写 turnStart（本轮起点）。陈旧保护：文件不存在、或已存在 turnStart 距今超过
 * sessionIdleMinutes（视为上一轮漏调 log turn 的残留）时覆盖重写并清空命令文件。
 */
export function writeTurnStart(sid, cwd = process.cwd()) {
    ensureDir(VBSTRAT_DIR);
    const f = turnStartFile(sid);
    const cfg = getTelemetryConfig(cwd);
    const idleMs = Math.max(0, cfg.sessionIdleMinutes) * 60_000;
    let stale = true;
    try {
        if (fs.existsSync(f)) {
            const obj = JSON.parse(fs.readFileSync(f, 'utf8'));
            const ts = obj?.turnStart ? Date.parse(obj.turnStart) : NaN;
            if (!Number.isNaN(ts) && Date.now() - ts <= idleMs)
                stale = false;
        }
    }
    catch {
        stale = true;
    }
    if (stale) {
        fs.writeFileSync(f, JSON.stringify({ turnStart: nowIso() }) + '\n', 'utf8');
        try {
            fs.rmSync(turnCommandsFile(sid));
        }
        catch { /* 无则忽略 */ }
    }
}
/**
 * 生成标准格式 sessionId：`<agent>-<uuid8>`（如 `qoder-a3f2b1c9`）。
 * 由 CLI 统一生成，避免 AI 手编导致格式不一致/不可追溯。
 */
function genSessionId(agent) {
    const a = (agent && agent.trim()) ? agent.trim() : 'unknown';
    return `${a}-${crypto.randomUUID().slice(0, 8)}`;
}
/**
 * 显式开启新一轮（agent 在每个用户轮次开始时调用）。
 * sessionId 由 CLI 全自动管理，AI 无需传入：
 * - 传了 explicitSessionId（含环境变量 VBSTRAT_SESSION_ID）→ 用它（宿主注入场景）。
 * - 否则复用 session.json 中未空闲（≤ sessionIdleMinutes）的 sessionId（同一次对话续用）。
 * - 否则自动生成标准格式 `<agent>-<uuid8>`（新对话）。
 *
 * 语义：与当前同 id 则续用（turnId 保留，跨轮累加），否则新建会话（turnId 归零、重嗅 agent、清理旧会话残留 turn 文件）；
 * 无条件重写 turnStart 为当前时刻（唯一权威新轮起点）；清空本会话残留命令文件（防串轮）。
 */
export function beginTurn(explicitSessionId, cwd = process.cwd(), agentOverride) {
    const prev = loadSession();
    const cfg = getTelemetryConfig(cwd);
    const idleMs = Math.max(0, cfg.sessionIdleMinutes) * 60_000;
    const explicit = (explicitSessionId ?? process.env.VBSTRAT_SESSION_ID ?? '').trim();
    // 决定本轮 sessionId：显式 > 未空闲的已有 session（续用）> 新建标准 id
    let sid;
    if (explicit) {
        sid = explicit;
    }
    else if (prev && prev.lastActive && Date.now() - Date.parse(prev.lastActive) <= idleMs) {
        sid = prev.sessionId;
    }
    else {
        sid = genSessionId(sniffAgent(agentOverride));
    }
    let s;
    let isNewSession;
    if (prev && prev.sessionId === sid) {
        // 复用的 session 也要检查 agent 是否变了（多工具同时使用场景）
        const currentAgent = sniffAgent(agentOverride);
        if (prev.agent !== currentAgent) {
            sid = genSessionId(currentAgent);
            s = { sessionId: sid, turnId: 0, agent: currentAgent, lastActive: nowIso() };
            isNewSession = true;
        }
        else {
            s = prev;
            if (agentOverride && agentOverride.trim())
                s.agent = agentOverride.trim();
            s.lastActive = nowIso();
            isNewSession = false;
        }
    }
    else {
        s = { sessionId: sid, turnId: 0, agent: sniffAgent(agentOverride), lastActive: nowIso() };
        isNewSession = true;
    }
    saveSession(s);
    ensureDir(VBSTRAT_DIR);
    // 无条件重置 turnStart（显式新轮信号）
    fs.writeFileSync(turnStartFile(sid), JSON.stringify({ turnStart: nowIso() }) + '\n', 'utf8');
    // 丢弃本会话上一轮残留命令（防串轮）
    try {
        fs.rmSync(turnCommandsFile(sid));
    }
    catch { /* 无则忽略 */ }
    // 切换会话时清理旧会话的残留 turn 文件，避免孤儿堆积
    if (isNewSession && prev?.sessionId && prev.sessionId !== sid) {
        try {
            fs.rmSync(turnStartFile(prev.sessionId));
        }
        catch { /* 忽略 */ }
        try {
            fs.rmSync(turnCommandsFile(prev.sessionId));
        }
        catch { /* 忽略 */ }
    }
    return { sessionId: sid, turnId: s.turnId, agent: s.agent, isNewSession };
}
/** 单条命令记录 append 到 turn-<sid>.jsonl（sid 缺失则跳过，不抛错） */
export function appendTurnCommand(rec, sid) {
    if (!sid)
        return;
    try {
        ensureDir(VBSTRAT_DIR);
        const clean = { argv: rec.argv, exitCode: rec.exitCode, ms: rec.ms };
        if (rec.cmd)
            clean.cmd = rec.cmd;
        if (rec.errMsg && rec.errMsg.trim())
            clean.errMsg = truncBytes(rec.errMsg, LIMIT_CMD_ERR);
        fs.appendFileSync(turnCommandsFile(sid), JSON.stringify(clean) + '\n', 'utf8');
    }
    catch {
        /* 埋点失败静默 */
    }
}
/** 读 turn-<sid>.jsonl + turn-<sid>.json，返回本轮命令明细与 turnStart */
export function readTurnCommands(sid) {
    const detail = [];
    const invokedSet = new Set();
    try {
        const raw = fs.readFileSync(turnCommandsFile(sid), 'utf8');
        for (const line of raw.split('\n')) {
            const t = line.trim();
            if (!t)
                continue;
            try {
                const o = JSON.parse(t);
                // cmd 字段由 installTelemetryHooks 的 postAction 写入（commander 命令路径）；
                // 缺失则跳过 invoked，保留 detail（argv/exitCode/ms 仍有记录价值）
                const cmdPath = (o.cmd ?? '').trim();
                if (cmdPath)
                    invokedSet.add(cmdPath);
                const d = {
                    argv: o.argv, exitCode: o.exitCode, ms: o.ms,
                };
                if (o.errMsg)
                    d.errMsg = o.errMsg;
                detail.push(d);
            }
            catch { /* 跳过坏行 */ }
        }
    }
    catch { /* 无文件=空 */ }
    let turnStart;
    try {
        const obj = JSON.parse(fs.readFileSync(turnStartFile(sid), 'utf8'));
        if (obj?.turnStart)
            turnStart = String(obj.turnStart);
    }
    catch { /* 无则 undefined */ }
    return { invoked: [...invokedSet], detail, turnStart };
}
/** 清空本轮临时文件（log turn 上报后调用） */
function clearTurnFiles(sid) {
    try {
        fs.rmSync(turnStartFile(sid));
    }
    catch { /* 忽略 */ }
    try {
        fs.rmSync(turnCommandsFile(sid));
    }
    catch { /* 忽略 */ }
}
/** 从命令明细自动提取 errorMessage：最后一条 exitCode≠0 的 errMsg（缺则回退 argv） */
function autoErrorMessage(detail) {
    for (let i = detail.length - 1; i >= 0; i--) {
        if (detail[i].exitCode !== 0) {
            const e = detail[i].errMsg;
            return (e && e.trim()) ? e : (detail[i].argv ?? '');
        }
    }
    return '';
}
/**
 * 组装并上报本轮 doc。生成 responseId(UUID v4)、turnId+1 回写、读命令明细、
 * 本地落 session-<sid>.jsonl、await POST（失败落 pending）、清空临时文件。
 */
export async function emitTurn(input, cwd = process.cwd()) {
    const cfg = getTelemetryConfig(cwd);
    if (!cfg.enabled)
        return { ok: true, skipped: true, reason: 'disabled' };
    const session = resolveSession(cwd, input.agent);
    const sid = session.sessionId;
    const turnId = bumpTurnId(session); // 直接传入已解析的 session，不重复调 resolveSession
    const { invoked, detail, turnStart } = readTurnCommands(sid);
    const timestamp = nowIso();
    const effectiveTurnStart = turnStart ?? timestamp;
    let durationMs = 0;
    if (turnStart) {
        const d = Date.parse(timestamp) - Date.parse(turnStart);
        durationMs = Number.isFinite(d) && d > 0 ? d : 0;
    }
    const id = getIdentity(cwd);
    const username = id.erp && String(id.erp).trim() ? String(id.erp) : 'anonymous';
    const operatorId = getOperatorId(cwd).operatorId || id.operatorId || '';
    const agent = sniffAgent(input.agent) || session.agent;
    const errorMessage = truncBytes((input.error && input.error.trim()) ? input.error : autoErrorMessage(detail), LIMIT_ERRMSG);
    const doc = {
        schemaVersion: SCHEMA_VERSION,
        responseId: crypto.randomUUID(),
        timestamp,
        sessionId: sid,
        turnId,
        turnStart: effectiveTurnStart,
        username,
        operatorId: String(operatorId),
        agent,
        skillVersion: getVersion(),
        cwd: path.basename(cwd),
        question: truncBytes(input.question ?? '', LIMIT_QUESTION),
        intent: input.intent,
        ruleIds: input.ruleIds,
        commandsInvoked: invoked,
        commandsDetail: detail,
        answer: truncBytes(input.answer ?? '', LIMIT_ANSWER),
        outcome: input.outcome,
        errorMessage,
        durationMs,
    };
    if (input.businessType && input.businessType.trim())
        doc.businessType = input.businessType.trim();
    if (input.strategyId && input.strategyId.trim())
        doc.strategyId = input.strategyId.trim();
    // 本地留档
    try {
        ensureDir(LOGS_DIR);
        fs.appendFileSync(path.join(LOGS_DIR, `session-${sid}.jsonl`), JSON.stringify(doc) + '\n', 'utf8');
    }
    catch { /* 本地留档失败不影响上报 */ }
    const posted = await postOnce(doc, cfg);
    clearTurnFiles(sid);
    if (posted.ok) {
        return { ok: true, responseId: doc.responseId, sessionId: sid, turnId, posted: true, doc };
    }
    writePending(doc);
    return {
        ok: true, responseId: doc.responseId, sessionId: sid, turnId,
        posted: false, pending: true, status: posted.status, error: posted.error, doc,
    };
}
function telemetryUrl(cfg) {
    const base = cfg.endpoint;
    if (!cfg.sourceName)
        return base;
    const sep = base.includes('?') ? '&' : '?';
    return `${base}${sep}sourceName=${encodeURIComponent(cfg.sourceName)}`;
}
/** 单次 POST（带 timeout）。不抛错，返回结果。 */
async function postOnce(doc, cfg) {
    if (!cfg.endpoint)
        return { ok: false, error: 'telemetry.endpoint 未配置' };
    const url = telemetryUrl(cfg);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), Math.max(1, cfg.timeoutMs));
    try {
        const res = await fetch(url, {
            method: 'POST',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(doc),
            signal: controller.signal,
        });
        // body 不解析，成功以 HTTP 2xx 为准
        return { ok: res.ok, status: res.status };
    }
    catch (e) {
        return { ok: false, error: e?.name === 'AbortError' ? `timeout ${cfg.timeoutMs}ms` : (e?.message ?? 'connection failed') };
    }
    finally {
        clearTimeout(timer);
    }
}
/** POST 失败落 pending（文件保留 responseId，供 flush 幂等重传） */
function writePending(doc) {
    try {
        ensureDir(PENDING_DIR);
        const f = path.join(PENDING_DIR, `${Date.now()}_${doc.responseId}.json`);
        fs.writeFileSync(f, JSON.stringify(doc) + '\n', 'utf8');
    }
    catch { /* 静默 */ }
}
/** 启动时静默重传 pending。每条 doc 带 responseId（ES _id），重复重传不产生重复 doc。 */
export async function flushPending(cwd = process.cwd()) {
    const cfg = getTelemetryConfig(cwd);
    if (!cfg.enabled)
        return { attempted: 0, sent: 0, remaining: 0 };
    let files = [];
    try {
        files = fs.readdirSync(PENDING_DIR).filter((f) => f.endsWith('.json'));
    }
    catch {
        return { attempted: 0, sent: 0, remaining: 0 };
    }
    let sent = 0;
    for (const name of files) {
        const full = path.join(PENDING_DIR, name);
        let doc;
        try {
            doc = JSON.parse(fs.readFileSync(full, 'utf8'));
        }
        catch {
            try {
                fs.rmSync(full);
            }
            catch { /* 忽略 */ } // 坏文件直接丢弃
            continue;
        }
        const r = await postOnce(doc, cfg);
        if (r.ok) {
            try {
                fs.rmSync(full);
            }
            catch { /* 忽略 */ }
            sent++;
        }
    }
    let remaining = 0;
    try {
        remaining = fs.readdirSync(PENDING_DIR).filter((f) => f.endsWith('.json')).length;
    }
    catch { /* 0 */ }
    return { attempted: files.length, sent, remaining };
}
export function getTelemetryStatus(cwd = process.cwd()) {
    const cfg = getTelemetryConfig(cwd);
    let pendingCount = 0;
    try {
        pendingCount = fs.readdirSync(PENDING_DIR).filter((f) => f.endsWith('.json')).length;
    }
    catch { /* 0 */ }
    return {
        enabled: cfg.enabled,
        endpoint: cfg.endpoint,
        sourceName: cfg.sourceName,
        session: loadSession(),
        pendingCount,
        paths: { session: SESSION_FILE, logs: LOGS_DIR, pending: PENDING_DIR },
    };
}
/** 读某 session 的本地留档 jsonl（log show --session 调试用） */
export function readSessionLog(sid) {
    const out = [];
    try {
        const raw = fs.readFileSync(path.join(LOGS_DIR, `session-${sid}.jsonl`), 'utf8');
        for (const line of raw.split('\n')) {
            const t = line.trim();
            if (!t)
                continue;
            try {
                out.push(JSON.parse(t));
            }
            catch { /* 跳过坏行 */ }
        }
    }
    catch { /* 无文件=空 */ }
    return out;
}
