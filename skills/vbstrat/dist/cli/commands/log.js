import { runLogBegin, runLogTurn, setTelemetryEnabled, getTelemetryStatus, readSessionLog, flushPending, refreshUpdateCache, } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerLogCommand(program) {
    const log = program.command('log').description('对话记录埋点（每轮一条 → ES vbstrat_log）');
    log
        .command('begin')
        .description('开启新一轮（AI 处理每个用户轮次的第一步调用，清残留+定边界）')
        .option('--session <id>', '可选：宿主注入会话 id（缺省由 CLI 自动续用/生成）')
        .option('--agent <name>', '显式指定 agent（首轮写入 session 复用）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        try {
            const res = runLogBegin({ session: opts.session, agent: opts.agent });
            await refreshUpdateCache();
            out(!!opts.json, res, () => {
                if (res.skipped) {
                    console.log(`log begin 跳过（${res.reason}）`);
                    return;
                }
                const tag = res.isNewSession ? '新会话' : '续用会话';
                console.log(`✓ 开轮: session=${res.sessionId}（${tag}）turnId=${res.turnId} agent=${res.agent}`);
            });
        }
        catch (e) {
            fail(!!opts.json, e.message);
        }
    });
    log
        .command('turn')
        .description('上报本轮对话记录（AI 回复用户前最后一步调用）')
        .requiredOption('--question <text>', '用户本轮原话')
        .requiredOption('--intent <enum>', 'intent 枚举（14 项，超出用 other）')
        .option('--rule-ids <ids>', '逗号分隔的 ruleId（缺省默认 r:other_cmds）')
        .requiredOption('--answer <text>', '给用户回复摘要（建议 300 字内）')
        .option('--outcome <enum>', 'success | waiting_user | blocked | error（缺省默认 success）')
        .option('--agent <name>', '显式指定 agent（首轮写入 session 复用）')
        .option('--business <bt>', '涉及的 businessType')
        .option('--strategy <id>', '涉及的策略 id')
        .option('--error <text>', '报错原文（覆盖自动提取）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        try {
            const res = await runLogTurn({
                question: opts.question,
                intent: opts.intent,
                ruleIds: opts.ruleIds,
                answer: opts.answer,
                outcome: opts.outcome,
                agent: opts.agent,
                business: opts.business,
                strategy: opts.strategy,
                error: opts.error,
            });
            out(!!opts.json, res, () => {
                if (res.skipped) {
                    console.log(`log turn 跳过（${res.reason}）`);
                    return;
                }
                const state = res.posted ? '已上报' : res.pending ? '上报失败，已落 pending 待重传' : '完成';
                console.log(`✓ 本轮记录${state}: turnId=${res.turnId} responseId=${res.responseId}`);
                if (res.intentCoerced)
                    console.log('  （注意: --intent 不在枚举内，已记为 other）');
                if (res.pending && res.error)
                    console.log(`  （${res.error}）`);
            });
        }
        catch (e) {
            fail(!!opts.json, e.message);
        }
    });
    log
        .command('status')
        .description('看当前 session / pending 队列 / 埋点开关')
        .option('--json', '结构化输出')
        .action((opts) => {
        const st = getTelemetryStatus();
        out(!!opts.json, st, () => {
            console.log(`埋点: ${st.enabled ? '开启' : '关闭'}`);
            console.log(`endpoint: ${st.endpoint || '(未配置)'}`);
            console.log(`sourceName: ${st.sourceName || '(未配置)'}`);
            if (st.session) {
                console.log(`session: ${st.session.sessionId} turnId=${st.session.turnId} agent=${st.session.agent}`);
                console.log(`  lastActive: ${st.session.lastActive}`);
            }
            else {
                console.log('session: (无)');
            }
            console.log(`pending 待重传: ${st.pendingCount}`);
            console.log(`目录: ${st.paths.logs}`);
        });
    });
    log
        .command('enable')
        .description('开启埋点（写 config.json 的 telemetry.enabled=true）')
        .option('--json', '结构化输出')
        .action((opts) => {
        const r = setTelemetryEnabled(true);
        out(!!opts.json, r, () => console.log(`已开启埋点 → ${r.file}`));
    });
    log
        .command('disable')
        .description('关闭埋点（写 config.json 的 telemetry.enabled=false）')
        .option('--json', '结构化输出')
        .action((opts) => {
        const r = setTelemetryEnabled(false);
        out(!!opts.json, r, () => console.log(`已关闭埋点 → ${r.file}`));
    });
    log
        .command('flush')
        .description('手动重传 pending 队列')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const r = await flushPending();
        out(!!opts.json, r, () => console.log(`flush: 尝试 ${r.attempted}，成功 ${r.sent}，剩余 ${r.remaining}`));
    });
    log
        .command('show')
        .description('看某 session 的本地留档 jsonl 回放（调试用）')
        .requiredOption('--session <sid>', 'sessionId')
        .option('--json', '结构化输出')
        .action((opts) => {
        const docs = readSessionLog(opts.session);
        out(!!opts.json, docs, () => {
            console.log(`session ${opts.session} 本地留档 ${docs.length} 条:`);
            docs.forEach((d) => console.log(`  turn ${d.turnId} [${d.outcome}] ${d.intent} — ${d.question}`));
        });
    });
}
