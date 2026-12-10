/**
 * 对话记录 CLI 层：`vbstrat log turn/status/enable/disable/flush/show` 的编排 + telemetry hook 安装器。
 *
 * 分工：telemetry.ts 是纯机制（session/命令收集/组装/上报），本文件负责：
 * - runLogTurn：校验 AI 填的 5 个语义字段（question/intent/ruleIds/answer/outcome），未知 intent coerce 为 other，调 emitTurn
 * - setTelemetryEnabled：patch 生效 config.json 的 telemetry.enabled（log enable/disable）
 * - installTelemetryHooks：给 commander program 挂 preAction（写 turnStart + 捕获起点）
 *   与 process.on('exit')（append 命令记录 + 刷 lastActive；log 家族跳过自身），跨进程收集本轮命令
 */
import path from 'path';
import * as fs from 'fs';
import { getWorkspaceRoot, getPackageConfigPath } from '../artifact-graph/paths.js';
import { INTENT_ENUM, OUTCOME_ENUM, emitTurn, beginTurn, resolveSession, writeTurnStart, appendTurnCommand, updateLastActive, getTelemetryConfig, } from './telemetry.js';
/** 逗号分隔 → 去空白去空项 */
function parseRuleIds(raw) {
    if (!raw)
        return [];
    return raw
        .split(',')
        .map((s) => s.trim())
        .filter((s) => s.length > 0);
}
/**
 * 开启新一轮。sessionId 由 CLI 全自动管理（AI 无需传 --session）：
 * 显式 --session / 环境变量 VBSTRAT_SESSION_ID > 未空闲的已有 session（续用）> 自动生成标准 id。
 * 清空上一轮残留命令并重置 turnStart，从结构上杜绝跨轮命令串入。埋点关闭时跳过。
 */
export function runLogBegin(opts, cwd = process.cwd()) {
    if (!getTelemetryConfig(cwd).enabled) {
        return { sessionId: '', turnId: 0, agent: '', isNewSession: false, skipped: true, reason: 'disabled' };
    }
    const session = opts.session && opts.session.trim() ? opts.session.trim() : undefined;
    const agent = opts.agent && opts.agent.trim() ? opts.agent.trim() : undefined;
    return beginTurn(session, cwd, agent);
}
/**
 * 校验语义字段并上报本轮记录。
 * question 必填、outcome 须在枚举、ruleIds 至少 1 个；intent 不在枚举则 coerce 为 'other'。
 * 校验失败 throw Error（调用方 fail()），上报失败静默（emitTurn 内部落 pending）。
 */
export async function runLogTurn(opts, cwd = process.cwd()) {
    const question = (opts.question ?? '').trim();
    if (!question)
        throw new Error('--question 必填（用户本轮原话）');
    const outcome = (opts.outcome ?? '').trim() || 'success';
    if (!OUTCOME_ENUM.includes(outcome)) {
        throw new Error(`--outcome 非法: "${outcome}"，须为 ${OUTCOME_ENUM.join(' / ')}`);
    }
    const ruleIds = parseRuleIds(opts.ruleIds);
    if (ruleIds.length === 0)
        ruleIds.push('r:other_cmds');
    const rawIntent = (opts.intent ?? '').trim();
    const intent = INTENT_ENUM.includes(rawIntent) ? rawIntent : 'other';
    const input = {
        question,
        intent,
        ruleIds,
        answer: opts.answer ?? '',
        outcome,
    };
    if (opts.agent && opts.agent.trim())
        input.agent = opts.agent.trim();
    if (opts.business && opts.business.trim())
        input.businessType = opts.business.trim();
    if (opts.strategy && opts.strategy.trim())
        input.strategyId = opts.strategy.trim();
    if (opts.error && opts.error.trim())
        input.error = opts.error.trim();
    const res = await emitTurn(input, cwd);
    return { ...res, intentCoerced: rawIntent !== '' && intent !== rawIntent };
}
// ── 开关（log enable / disable） ────────────────────────────────────────────
/** 定位当前生效的 config.json（优先用户工作区 vbstrat/config.json，回退包内 config.json） */
export function resolveActiveConfigPath(cwd = process.cwd()) {
    const candidates = [path.join(getWorkspaceRoot(cwd), 'config.json'), getPackageConfigPath()];
    for (const p of candidates) {
        if (fs.existsSync(p))
            return p;
    }
    return getPackageConfigPath();
}
/** patch 生效 config.json 的 telemetry.enabled（保留其它字段与 2 空格缩进） */
export function setTelemetryEnabled(enabled, cwd = process.cwd()) {
    const file = resolveActiveConfigPath(cwd);
    const obj = JSON.parse(fs.readFileSync(file, 'utf8'));
    if (!obj.telemetry || typeof obj.telemetry !== 'object')
        obj.telemetry = {};
    obj.telemetry.enabled = enabled;
    fs.writeFileSync(file, JSON.stringify(obj, null, 2) + '\n', 'utf8');
    return { file, enabled };
}
/** commander 命令路径链（不含 root program 名与参数），如 "strategy get" / "fields" */
function commandPathOf(cmd) {
    const names = [];
    let c = cmd;
    while (c && c.parent) {
        names.unshift(c.name());
        c = c.parent;
    }
    return names.join(' ');
}
/** 完整命令行串：含空格的参数用引号包起来，贴近 SKILL.md Demo 的 argv 形态 */
function buildArgvString() {
    return process.argv
        .slice(2)
        .map((a) => (/\s/.test(a) ? JSON.stringify(a) : a))
        .join(' ');
}
/**
 * 给 program 挂 telemetry 跨进程收集 hook。须在 auth preAction hook **之前**调用，
 * 这样即使 auth 失败 process.exit(1)，本条命令仍被记录进本轮明细。
 *
 * - preAction：telemetry 开启时 resolveSession + writeTurnStart + 捕获本命令起点
 * - process.on('exit')：刷 lastActive；非 log 家族则 append {cmd, argv, exitCode, ms, errMsg?}
 * - 包装 console.error 捕获最后一条报错原文，供 exitCode≠0 时填 errMsg
 */
export function installTelemetryHooks(program, cwd = process.cwd()) {
    let state = null;
    let capturedError = '';
    // 包装 console.error 捕获最后一条报错文本（fail()/ensureAuth 等都走 console.error）
    const origError = console.error.bind(console);
    console.error = ((...args) => {
        try {
            capturedError = args.map((a) => (typeof a === 'string' ? a : String(a))).join(' ');
        }
        catch {
            /* 忽略 */
        }
        origError(...args);
    });
    program.hook('preAction', async (_thisCommand, actionCommand) => {
        try {
            if (!getTelemetryConfig(cwd).enabled)
                return;
            const cmdPath = commandPathOf(actionCommand);
            const top = cmdPath.split(' ')[0] || '';
            // log 家族（begin/turn/status…）自行管理 turnStart/session，begin 才是权威的新轮起点。
            // 关键：此处不能为 log 家族 resolveSession——否则会抢先用 UUID 创建/续用 session，
            // 导致 begin 的标准 id（<agent>-<uuid8>）生成失效；其 sid 也不会被 exit handler 使用。
            let sid = '';
            if (top !== 'log') {
                sid = resolveSession(cwd).sessionId;
                writeTurnStart(sid, cwd);
            }
            state = {
                sid,
                start: Date.now(),
                cmdPath,
                top,
                argv: buildArgvString(),
            };
        }
        catch {
            /* 埋点失败静默，不影响命令执行 */
        }
    });
    process.on('exit', (code) => {
        if (!state)
            return;
        try {
            updateLastActive(cwd);
        }
        catch {
            /* 忽略 */
        }
        // log 家族：log turn 已在主逻辑清空文件，绝不把自己写回污染下一轮
        if (state.top === 'log')
            return;
        try {
            const rec = {
                cmd: state.cmdPath,
                argv: state.argv,
                exitCode: code,
                ms: Date.now() - state.start,
            };
            if (code !== 0 && capturedError.trim())
                rec.errMsg = capturedError;
            appendTurnCommand(rec, state.sid);
        }
        catch {
            /* 忽略 */
        }
    });
}
