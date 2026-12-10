/**
 * 合并节点（merge-node）读侧能力：定位 / 解读 / 校验。
 * 只读本地 strategies/<bt>/<id>/strategy.json，不发任何请求（远程刷新由 CLI 先走 strategy get）。
 * 与 merge-strategy.ts（平台「合并回基线」提示命令）无关。
 * 知识依据：knowledge/merge-node.md 与《merge功能配置与策略分析.md》。
 */
import * as fs from 'fs';
import path from 'path';
import { getStrategiesRoot } from '../artifact-graph/paths.js';
import { findStrategyDirById } from './strategy.js';
/** 可用合并类型 → 中文语义与字段依赖 */
export const MERGE_TYPE_INFO = {
    SCORE_BASED: { label: '按得分合并（ID 重复保留得分高者，结果按分排序）', needs: 'none' },
    WEIGHT_BASED: { label: '按节点权重优先（权重高的节点先输出，不按分排序）', needs: 'weights' },
    PARTITION_BASED: { label: '按分区顺序限量（规则顺序输出各分区，支持多源优先置顶）', needs: 'partitionRules' },
    PARTITION_GROUP_BASED: { label: '分区组蛇形融合（融合前全量按分去重；limit=每轮step，maxLimit=累计上限）', needs: 'partitionRules' },
    PARTITION_APPOINT_BASED: { label: '指定蛇形融合（融合中按分区先后去重）+ BACKSTOP 兜底组尾部补量', needs: 'partitionRules' },
};
/** 明确拒绝的类型 → 原因 */
export const MERGE_TYPE_REJECTED = {
    FUNCTION_BASED: 'actuator 侧为占位实现，执行时抛 UnsupportedOperationException',
    CACHE_BASED: '由缓存链路处理，不在合并节点配置',
    PARTITION_SCORE_BASED: '枚举已定义但 merge 模块未接入',
};
/** 按 id 读本地 strategies/<bt>/<id>/strategy.json（不发请求） */
export function loadLocalStrategy(id, cwd = process.cwd()) {
    const dir = findStrategyDirById(getStrategiesRoot(cwd), id);
    if (!dir) {
        return { error: `本地未找到策略 ${id}（strategies/<businessType>/${id}/strategy.json）。先执行: vbstrat strategy get --id ${id}` };
    }
    const file = path.join(dir, 'strategy.json');
    try {
        const data = JSON.parse(fs.readFileSync(file, 'utf8'));
        return { file, data, businessType: data?.businessType };
    }
    catch (e) {
        return { file, error: `策略文件解析失败: ${e?.message ?? e}` };
    }
}
/**
 * 定位合并节点：--node 指定优先；否则找 configuration 含 mergeGraphNodeConfiguration 的节点
 * （多个时取 nodeId=30，否则第一个）；再兜底 nodeId=30（可能是 NULL 禁用形态）。
 */
export function locateMergeNode(strategyData, nodeIdOpt) {
    const nodes = strategyData?.humanStrategy?.nodes ?? [];
    if (!nodes.length)
        return { error: '策略缺少 humanStrategy.nodes' };
    if (nodeIdOpt != null) {
        const node = nodes.find((n) => n?.nodeId === nodeIdOpt);
        if (!node)
            return { error: `策略中不存在 nodeId=${nodeIdOpt} 的节点（现有: ${nodes.map((n) => n?.nodeId).join(', ')}）` };
        return { node };
    }
    const merged = nodes.filter((n) => n?.configuration?.mergeGraphNodeConfiguration != null);
    if (merged.length === 1)
        return { node: merged[0] };
    if (merged.length > 1) {
        const ids = merged.map((n) => n.nodeId);
        return { node: merged.find((n) => n.nodeId === 30) ?? merged[0], candidates: ids };
    }
    const n30 = nodes.find((n) => n?.nodeId === 30);
    if (n30)
        return { node: n30 };
    return { error: `未找到合并节点（无 mergeGraphNodeConfiguration 配置，也无 nodeId=30）。节点: ${nodes.map((n) => `${n?.nodeId}:${n?.policyType}`).join(', ')}` };
}
/** 条件表达式取值（Human 形态 {expression} 或字符串），空/true 视为无条件 */
function condExpr(condition) {
    const raw = typeof condition === 'string' ? condition : condition?.expression;
    const s = (raw ?? '').trim();
    return s && s !== 'true' ? s : undefined;
}
/** item 是否兜底项（空条件 / true 字面量 / 显式 fallback） */
function isFallbackItem(item) {
    return item?.fallback === true || condExpr(item?.condition) == null;
}
/** 顶层旧字段形态（无 items 但顶层有 mergeType）归一成单 item 便于统一解读/校验 */
function normalizeItems(cfg) {
    const items = Array.isArray(cfg?.items) ? cfg.items : [];
    if (items.length)
        return { items, legacy: false };
    if (cfg?.mergeType) {
        return {
            legacy: true,
            items: [{
                    mergeType: cfg.mergeType,
                    nodeDocumentWeights: cfg.nodeDocumentWeights,
                    nodePartitionRules: cfg.nodePartitionRules,
                    nodePartitionGroupRules: cfg.nodePartitionGroupRules,
                    multiSourcePriority: cfg.multiSourcePriority,
                    limit: cfg.limit,
                }],
        };
    }
    return { items: [], legacy: false };
}
function summarizeItem(item, index) {
    const mergeType = item?.mergeType;
    const s = {
        index,
        fallback: isFallbackItem(item),
        condition: condExpr(item?.condition),
        mergeType,
        mergeTypeLabel: MERGE_TYPE_INFO[mergeType]?.label ?? (mergeType ? `未知类型（${MERGE_TYPE_REJECTED[mergeType] ?? '不在可用枚举中'}）` : undefined),
    };
    if (item?.limit != null)
        s.limit = item.limit;
    if (item?.multiSourcePriority === true)
        s.multiSourcePriority = true;
    const weights = Array.isArray(item?.nodeDocumentWeights) ? item.nodeDocumentWeights : [];
    if (weights.length)
        s.weights = weights.map((w) => ({ nodeId: w?.nodeId, weight: w?.weight }));
    const rules = Array.isArray(item?.nodePartitionRules) ? item.nodePartitionRules : [];
    if (rules.length) {
        s.partitionRules = rules.map((r) => ({
            group: r?.recallNodePartitionGroup,
            recommendGroup: r?.recommendGroup === true || undefined,
            backstopGroup: r?.backstopGroup === true || undefined,
            partitionNames: Array.isArray(r?.partitionNames) ? r.partitionNames : [],
            limit: r?.limit ?? undefined,
            maxLimit: r?.maxLimit ?? undefined,
        }));
    }
    const groupRules = Array.isArray(item?.nodePartitionGroupRules) ? item.nodePartitionGroupRules : [];
    if (groupRules.length) {
        s.groupRules = groupRules.map((g) => ({
            condition: condExpr(g?.condition),
            ratios: (Array.isArray(g?.nodePartitionGroupRatios) ? g.nodePartitionGroupRatios : []).map((r) => ({
                group: r?.recallNodePartitionGroup,
                ratio: r?.ratio,
            })),
        }));
    }
    return s;
}
/** 解读合并节点为结构化摘要（get 命令核心） */
export function summarizeMergeNode(node) {
    const cfg = node?.configuration?.mergeGraphNodeConfiguration;
    const base = { nodeId: node?.nodeId, policyType: node?.policyType, state: 'customized', itemCount: 0, items: [] };
    if (node?.policyType === 'NULL' || cfg == null) {
        return { ...base, state: node?.policyType === 'NULL' ? 'disabled' : 'empty' };
    }
    base.uniqueKey = (cfg.uniqueKey ?? '').trim() || undefined;
    const { items, legacy } = normalizeItems(cfg);
    if (cfg.dynamic === true && !items.length)
        return { ...base, state: 'dynamic' };
    if (!items.length)
        return { ...base, state: 'empty' };
    return {
        ...base,
        state: legacy ? 'legacy' : 'customized',
        itemCount: items.length,
        items: items.map((it, i) => summarizeItem(it, i + 1)),
    };
}
/** 收集策略里的召回节点 id（configuration 含 recallGraphNodeConfiguration） */
export function collectRecallNodeIds(strategyData) {
    const nodes = strategyData?.humanStrategy?.nodes ?? [];
    return nodes.filter((n) => n?.configuration?.recallGraphNodeConfiguration != null).map((n) => n.nodeId);
}
/** 深扫召回节点配置里的 partitions[].name，供分区名 WARN 级比对 */
export function collectPartitionNames(strategyData) {
    const names = new Set();
    const nodes = strategyData?.humanStrategy?.nodes ?? [];
    const walk = (o) => {
        if (Array.isArray(o))
            return o.forEach(walk);
        if (o == null || typeof o !== 'object')
            return;
        if (Array.isArray(o.partitions)) {
            for (const p of o.partitions)
                if (typeof p?.name === 'string' && p.name)
                    names.add(p.name);
        }
        for (const k of Object.keys(o))
            walk(o[k]);
    };
    for (const n of nodes)
        if (n?.configuration?.recallGraphNodeConfiguration)
            walk(n.configuration);
    return names;
}
/** uniqueKey 业务惯例（实测 168 策略，仅 WARN 用） */
function uniqueKeyConvention(businessType) {
    const bt = businessType ?? '';
    if (/^B_/.test(bt))
        return 'userId';
    if (/^(HOT_WORD|XC_|C_SEO)/.test(bt))
        return 'ID';
    return undefined;
}
const PARTITION_TYPES = new Set(['PARTITION_BASED', 'PARTITION_GROUP_BASED', 'PARTITION_APPOINT_BASED']);
const GROUPED_TYPES = new Set(['PARTITION_GROUP_BASED', 'PARTITION_APPOINT_BASED']);
/**
 * 校验合并节点配置（对齐平台 ValidMergeItemsValidator + 字段依赖矩阵 + 运行时主组约束）。
 * 规则清单见 knowledge/merge-node.md 第 4 节。
 */
export function validateMergeNode(strategyData, node, opts = {}) {
    const errors = [];
    const warnings = [];
    const done = () => ({ errors, warnings, ok: errors.length === 0 });
    const cfg = node?.configuration?.mergeGraphNodeConfiguration;
    if (node?.policyType === 'NULL') {
        errors.push(`节点 ${node?.nodeId} 已被禁用（policyType=NULL），无可校验配置。恢复方法见 SKILL.md「禁用某个召回或节点」`);
        return done();
    }
    if (cfg == null) {
        errors.push(`节点 ${node?.nodeId} 缺少 configuration.mergeGraphNodeConfiguration`);
        return done();
    }
    const { items, legacy } = normalizeItems(cfg);
    if (cfg.dynamic === true && !items.length) {
        warnings.push('dynamic=true（UU 动态合并）：合并规则由运行时外部决定，勿本地修改');
        return done();
    }
    if (!items.length) {
        errors.push('items 为空且无顶层 mergeType，无有效合并配置');
        return done();
    }
    if (legacy)
        warnings.push('顶层旧字段形态（无 items，@Deprecated）：可正常执行，但如需修改建议迁移为 items 单项形态');
    // 规则1：唯一兜底项 + 条件不重复（对齐 ValidMergeItemsValidator）
    if (!legacy) {
        const fallbacks = items.filter((it) => isFallbackItem(it));
        if (fallbacks.length === 0)
            errors.push('items 缺少空条件的兜底项（必须有且只有一个）');
        if (fallbacks.length > 1)
            errors.push(`items 存在 ${fallbacks.length} 个兜底项（空条件/true），只允许一个`);
        const conds = items.map((it) => condExpr(it?.condition)).filter((c) => c != null);
        const dup = conds.filter((c, i) => conds.indexOf(c) !== i);
        if (dup.length)
            errors.push(`条件表达式重复: ${[...new Set(dup)].join(' | ')}`);
    }
    const recallIds = collectRecallNodeIds(strategyData);
    const partitionNames = collectPartitionNames(strategyData);
    items.forEach((it, i) => {
        const tag = `item${i + 1}`;
        const mt = it?.mergeType;
        // 规则2：类型必须可用
        if (!mt) {
            errors.push(`${tag}: 缺少 mergeType`);
            return;
        }
        if (MERGE_TYPE_REJECTED[mt]) {
            errors.push(`${tag}: mergeType=${mt} 不可用（${MERGE_TYPE_REJECTED[mt]}）`);
            return;
        }
        if (!MERGE_TYPE_INFO[mt]) {
            errors.push(`${tag}: mergeType=${mt} 不在可用枚举（${Object.keys(MERGE_TYPE_INFO).join('/')}）`);
            return;
        }
        const weights = Array.isArray(it?.nodeDocumentWeights) ? it.nodeDocumentWeights : [];
        const rules = Array.isArray(it?.nodePartitionRules) ? it.nodePartitionRules : [];
        const groupRules = Array.isArray(it?.nodePartitionGroupRules) ? it.nodePartitionGroupRules : [];
        // 规则3：字段依赖矩阵
        if (mt === 'WEIGHT_BASED' && !weights.length)
            errors.push(`${tag}: WEIGHT_BASED 必须配置 nodeDocumentWeights`);
        if (PARTITION_TYPES.has(mt)) {
            if (!rules.length)
                errors.push(`${tag}: ${mt} 必须配置 nodePartitionRules`);
            rules.forEach((r, ri) => {
                if (!Array.isArray(r?.partitionNames) || !r.partitionNames.length) {
                    errors.push(`${tag}: nodePartitionRules[${ri}] 的 partitionNames 不能为空`);
                }
            });
        }
        // 规则4：分区组类型必须有保送组；groupRules 每条须含 RECOMMEND 比例
        if (GROUPED_TYPES.has(mt) && rules.length) {
            const hasMain = rules.some((r) => r?.recommendGroup === true || r?.recallNodePartitionGroup === 'RECOMMEND');
            if (!hasMain)
                errors.push(`${tag}: ${mt} 必须存在保送组规则（recommendGroup=true 或组=RECOMMEND），否则运行时抛「主分区不存在」`);
            groupRules.forEach((g, gi) => {
                const ratios = Array.isArray(g?.nodePartitionGroupRatios) ? g.nodePartitionGroupRatios : [];
                if (!ratios.some((r) => r?.recallNodePartitionGroup === 'RECOMMEND')) {
                    errors.push(`${tag}: nodePartitionGroupRules[${gi}] 缺少保送组（RECOMMEND）比例，运行时抛「保送分区比例未设置」`);
                }
            });
        }
        // 规则5（WARN）：weights 的 nodeId 未在策略补丁的召回节点中出现
        // （策略是补丁：未覆盖的节点仍存在于业务流程图基础图中，如 4442 引用 nodeId=4，故只能 WARN）
        weights.forEach((w) => {
            if (w?.nodeId != null && recallIds.length && !recallIds.includes(w.nodeId)) {
                warnings.push(`${tag}: nodeDocumentWeights 引用的 nodeId=${w.nodeId} 不在本策略补丁的召回节点中（补丁召回节点: ${recallIds.join(', ')}）；若该节点定义在业务流程图基础节点中则正常，可用 vbstrat graph --business <bt> 核实`);
            }
        });
        // 规则6（WARN）：分区名与召回配置比对（召回侧解析得到分区名时才查）
        if (partitionNames.size) {
            const missing = rules
                .flatMap((r) => (Array.isArray(r?.partitionNames) ? r.partitionNames : []))
                .filter((p) => p && !partitionNames.has(p));
            if (missing.length) {
                warnings.push(`${tag}: 分区名未在召回节点 partitions 中找到: ${[...new Set(missing)].join(', ')}（召回侧现有: ${[...partitionNames].join(', ')}）`);
            }
        }
        // 规则7（WARN）：multiSourcePriority 只对 PARTITION_BASED 生效
        if (it?.multiSourcePriority === true && mt !== 'PARTITION_BASED') {
            warnings.push(`${tag}: multiSourcePriority 仅 PARTITION_BASED 生效，当前 ${mt} 下不起作用`);
        }
    });
    // 规则8（WARN）：uniqueKey 业务惯例
    const conv = uniqueKeyConvention(opts.businessType);
    const uk = (cfg.uniqueKey ?? '').trim();
    if (conv && uk && uk !== conv) {
        warnings.push(`uniqueKey=${uk} 与业务惯例不符（${opts.businessType} 惯例为 ${conv}，实测统计，仅提示）`);
    }
    return done();
}
/** 人类可读渲染（供 CLI 非 --json 输出） */
export function renderMergeNodeSummary(s) {
    const lines = [];
    const stateLabel = {
        customized: 'CUSTOMIZED（items 形态）',
        legacy: 'CUSTOMIZED（顶层旧字段形态 @Deprecated）',
        disabled: 'NULL —— 节点已禁用',
        dynamic: 'UU 动态合并（dynamic=true，规则运行时决定，勿本地修改）',
        empty: '无有效合并配置',
    };
    lines.push(`合并节点 #${s.nodeId}  状态: ${stateLabel[s.state]}`);
    if (s.uniqueKey)
        lines.push(`  uniqueKey(排重键): ${s.uniqueKey}`);
    if (!s.items.length)
        return lines;
    lines.push(`  items: ${s.itemCount} 项`);
    for (const it of s.items) {
        lines.push(`  [item ${it.index}]${it.fallback ? '（兜底项）' : ''}${it.condition ? ` 条件: ${it.condition}` : ''}`);
        lines.push(`    mergeType: ${it.mergeType ?? '?'} —— ${it.mergeTypeLabel ?? ''}`);
        if (it.limit != null)
            lines.push(`    limit(截断): ${it.limit}`);
        if (it.multiSourcePriority)
            lines.push(`    multiSourcePriority: true（多路同召文档置顶）`);
        if (it.weights?.length) {
            lines.push(`    节点权重: ${it.weights.map((w) => `节点${w.nodeId}=${w.weight}`).join(', ')}`);
        }
        if (it.partitionRules?.length) {
            lines.push(`    分区规则(${it.partitionRules.length}条):`);
            for (const r of it.partitionRules) {
                const grp = r.group ?? (r.recommendGroup ? 'RECOMMEND' : '未分组');
                const flags = [r.recommendGroup ? '保送' : '', r.backstopGroup ? '兜底' : ''].filter(Boolean).join('/');
                const lim = `limit=${r.limit ?? '-'}${r.maxLimit != null ? `~maxLimit=${r.maxLimit}` : ''}`;
                lines.push(`      - 组 ${grp}${flags ? `(${flags})` : ''} | 分区 [${r.partitionNames.join(', ')}] | ${lim}`);
            }
        }
        if (it.groupRules?.length) {
            lines.push(`    分区组配比(${it.groupRules.length}条，取第一条命中):`);
            for (const g of it.groupRules) {
                const ratio = g.ratios.map((r) => `${r.group}=${r.ratio}`).join(' : ');
                lines.push(`      - ${g.condition ? `条件 ${g.condition}` : '兜底(true)'} → ${ratio}`);
            }
        }
    }
    return lines;
}
/** 解析 --weights "1:100,2:1" */
export function parseWeightsSpec(spec) {
    const weights = [];
    for (const seg of spec.split(',').map((s) => s.trim()).filter(Boolean)) {
        const m = /^(\d+):(-?\d+)$/.exec(seg);
        if (!m)
            return { error: `--weights 段「${seg}」格式错误，应为 <nodeId>:<weight>，如 "1:100,2:1"` };
        weights.push({ nodeId: Number(m[1]), weight: Number(m[2]) });
    }
    if (!weights.length)
        return { error: '--weights 为空' };
    const ids = weights.map((w) => w.nodeId);
    const dup = ids.filter((v, i) => ids.indexOf(v) !== i);
    if (dup.length)
        return { error: `--weights nodeId 重复: ${[...new Set(dup)].join(', ')}` };
    return { weights };
}
const PARTITION_GROUPS = new Set(['RECOMMEND', 'GENERAL', 'BACKSTOP', 'NONE']);
/** 解析 --partition-rule "组:分区1/分区2:limit[~maxLimit]"（组=NONE 表示不分组，PARTITION_BASED 用） */
export function parsePartitionRuleSpec(spec) {
    const parts = spec.split(':');
    if (parts.length !== 3) {
        return { error: `--partition-rule 「${spec}」格式错误，应为 组:分区1/分区2:limit[~maxLimit]，如 "RECOMMEND:3A:3~10"` };
    }
    const [groupRaw, namesRaw, limitRaw] = parts.map((s) => s.trim());
    const group = groupRaw.toUpperCase();
    if (!PARTITION_GROUPS.has(group)) {
        return { error: `--partition-rule 组「${groupRaw}」无效，应为 RECOMMEND(保送)/GENERAL(泛化)/BACKSTOP(兜底)/NONE(不分组，PARTITION_BASED 用)` };
    }
    const partitionNames = namesRaw.split('/').map((s) => s.trim()).filter(Boolean);
    if (!partitionNames.length)
        return { error: `--partition-rule 「${spec}」缺少分区名` };
    const lm = /^(\d+)(?:~(\d+))?$/.exec(limitRaw);
    if (!lm)
        return { error: `--partition-rule 「${spec}」的 limit 段格式错误，应为 limit 或 limit~maxLimit（如 3~10）` };
    const rule = { partitionNames, limit: Number(lm[1]) };
    if (lm[2] != null)
        rule.maxLimit = Number(lm[2]);
    if (group !== 'NONE') {
        rule.recallNodePartitionGroup = group;
        if (group === 'RECOMMEND')
            rule.recommendGroup = true;
        if (group === 'BACKSTOP')
            rule.backstopGroup = true;
    }
    return { rule };
}
/**
 * 修改合并节点配置（只写本地）：
 * - 模式 B（file）：整体替换 mergeGraphNodeConfiguration；
 * - 模式 A（参数化）：只操作兜底单 item，旧字段形态自动迁移为 items 单项；
 * - 写前强制 validate，有 ERROR 不落盘；NULL 禁用 / dynamic 节点拒绝修改。
 */
export function applyMergeNodeSet(ref, node, opts) {
    if (!ref.file || !ref.data)
        return { ok: false, error: '策略未加载' };
    if (node?.policyType === 'NULL') {
        return { ok: false, error: `节点 ${node?.nodeId} 已被禁用（policyType=NULL），不能直接改合并配置。先按 SKILL.md「禁用某个召回或节点」恢复节点再修改` };
    }
    const confKeys = Object.keys(node?.configuration ?? {});
    if (confKeys.length && !confKeys.includes('mergeGraphNodeConfiguration')) {
        return { ok: false, error: `节点 ${node?.nodeId} 不是合并节点（configuration 含: ${confKeys.join(', ')}），拒绝覆写` };
    }
    const cfg0 = node?.configuration?.mergeGraphNodeConfiguration;
    if (cfg0?.dynamic === true) {
        return { ok: false, error: 'dynamic=true（UU 动态合并）：合并规则由运行时外部决定，拒绝本地修改，请走平台 UU 配置' };
    }
    const before = summarizeMergeNode(node);
    const changes = [];
    let newCfg;
    if (opts.file) {
        // ── 模式 B：整体替换 ──
        let body;
        try {
            body = JSON.parse(fs.readFileSync(opts.file, 'utf8'));
        }
        catch (e) {
            return { ok: false, error: `--file 读取/解析失败: ${e?.message ?? e}` };
        }
        if (body?.mergeGraphNodeConfiguration != null)
            body = body.mergeGraphNodeConfiguration; // 容忍多包一层
        if (body == null || typeof body !== 'object' || Array.isArray(body)) {
            return { ok: false, error: '--file 内容应为 mergeGraphNodeConfiguration 完整对象（可包一层 {"mergeGraphNodeConfiguration": {...}}）' };
        }
        newCfg = body;
        changes.push(`整体替换 mergeGraphNodeConfiguration（来自 ${opts.file}）`);
    }
    else {
        // ── 模式 A：参数化，基于现有配置深拷贝后操作兜底 item ──
        const cfg = cfg0 ? JSON.parse(JSON.stringify(cfg0)) : {};
        const { items, legacy } = normalizeItems(cfg);
        const list = items.map((x) => JSON.parse(JSON.stringify(x)));
        if (legacy) {
            // 旧字段迁移：删顶层 @Deprecated 字段，后续统一写 items 形态（平台转换器会回填兼容老 actuator）
            changes.push('顶层旧字段形态已迁移为 items 单项形态');
            for (const k of ['mergeType', 'nodeDocumentWeights', 'nodePartitionRules', 'nodePartitionGroupRules', 'multiSourcePriority', 'limit'])
                delete cfg[k];
        }
        let fb = list.find((it) => isFallbackItem(it));
        if (!fb) {
            fb = {};
            list.push(fb);
            changes.push('新增空条件兜底 item（参数化模式只操作兜底项）');
        }
        // mergeType（前置友好拦截，validate 还会兜底）
        if (opts.mergeType != null) {
            const mt = opts.mergeType.toUpperCase();
            if (MERGE_TYPE_REJECTED[mt])
                return { ok: false, error: `mergeType=${mt} 不可用（${MERGE_TYPE_REJECTED[mt]}）` };
            if (!MERGE_TYPE_INFO[mt])
                return { ok: false, error: `mergeType=${mt} 不在可用枚举（${Object.keys(MERGE_TYPE_INFO).join('/')}）` };
            if (fb.mergeType !== mt)
                changes.push(`mergeType: ${fb.mergeType ?? '(无)'} → ${mt}`);
            fb.mergeType = mt;
        }
        const effType = fb.mergeType;
        // weights（整体替换）
        if (opts.weightsSpec != null) {
            if (effType && PARTITION_TYPES.has(effType)) {
                return { ok: false, error: `--weights 仅 WEIGHT_BASED/SCORE_BASED 使用，当前 mergeType=${effType}（分区类型用 --partition-rule）` };
            }
            const { weights, error } = parseWeightsSpec(opts.weightsSpec);
            if (error)
                return { ok: false, error };
            fb.nodeDocumentWeights = weights;
            changes.push(`节点权重 → ${weights.map((w) => `节点${w.nodeId}=${w.weight}`).join(', ')}`);
        }
        // 分区规则（整体替换）
        if (opts.partitionRuleSpecs?.length) {
            if (effType && !PARTITION_TYPES.has(effType)) {
                return { ok: false, error: `--partition-rule 仅 PARTITION_* 三型使用，当前 mergeType=${effType}` };
            }
            const rules = [];
            for (const spec of opts.partitionRuleSpecs) {
                const { rule, error } = parsePartitionRuleSpec(spec);
                if (error)
                    return { ok: false, error };
                rules.push(rule);
            }
            fb.nodePartitionRules = rules;
            changes.push(`分区规则 → ${rules.length} 条（整体替换）`);
        }
        // 切换 mergeType 时清理不相干字段（本次未显式传入才清）
        if (opts.mergeType != null && effType) {
            if (PARTITION_TYPES.has(effType) && opts.weightsSpec == null && fb.nodeDocumentWeights) {
                delete fb.nodeDocumentWeights;
                changes.push('已清除 nodeDocumentWeights（分区类型不使用）');
            }
            if (!PARTITION_TYPES.has(effType) && opts.partitionRuleSpecs == null) {
                if (fb.nodePartitionRules) {
                    delete fb.nodePartitionRules;
                    changes.push('已清除 nodePartitionRules（非分区类型不使用）');
                }
                if (fb.nodePartitionGroupRules) {
                    delete fb.nodePartitionGroupRules;
                    changes.push('已清除 nodePartitionGroupRules（非分区类型不使用）');
                }
            }
        }
        // limit / multiSourcePriority / uniqueKey
        if (opts.limit != null) {
            if (opts.limit === 'none') {
                if (fb.limit != null)
                    changes.push(`limit: ${fb.limit} → (清除)`);
                delete fb.limit;
            }
            else {
                const n = Number(opts.limit);
                if (!Number.isInteger(n) || n <= 0)
                    return { ok: false, error: '--limit 应为正整数或 none（清除）' };
                if (fb.limit !== n)
                    changes.push(`limit: ${fb.limit ?? '(无)'} → ${n}`);
                fb.limit = n;
            }
        }
        if (opts.multiSourcePriority != null) {
            if (!['true', 'false'].includes(opts.multiSourcePriority))
                return { ok: false, error: '--multi-source-priority 取值 true/false' };
            const v = opts.multiSourcePriority === 'true';
            if ((fb.multiSourcePriority === true) !== v)
                changes.push(`multiSourcePriority → ${v}`);
            if (v)
                fb.multiSourcePriority = true;
            else
                delete fb.multiSourcePriority;
        }
        if (opts.uniqueKey != null) {
            if (opts.uniqueKey === 'none') {
                if (cfg.uniqueKey)
                    changes.push(`uniqueKey: ${cfg.uniqueKey} → (清除)`);
                delete cfg.uniqueKey;
            }
            else {
                if (cfg.uniqueKey !== opts.uniqueKey)
                    changes.push(`uniqueKey: ${cfg.uniqueKey ?? '(无)'} → ${opts.uniqueKey}`);
                cfg.uniqueKey = opts.uniqueKey;
            }
        }
        if (!changes.length)
            return { ok: false, error: '未传入任何修改参数（--merge-type/--weights/--partition-rule/--unique-key/--limit/--multi-source-priority 或 --file）' };
        cfg.items = list;
        newCfg = cfg;
    }
    // ── 写前强制校验（在深拷贝上预演，不碰原数据） ──
    const newNode = JSON.parse(JSON.stringify(node));
    newNode.policyType = 'CUSTOMIZED';
    newNode.configuration = { ...(newNode.configuration ?? {}), mergeGraphNodeConfiguration: newCfg };
    const validation = validateMergeNode(ref.data, newNode, { businessType: ref.businessType });
    if (!validation.ok) {
        return { ok: false, errors: validation.errors, warnings: validation.warnings, nodeId: node?.nodeId, changes, before, written: false };
    }
    // ── 落盘：只替换目标节点 ──
    const nodes = ref.data.humanStrategy.nodes;
    const idx = nodes.findIndex((n) => n?.nodeId === node?.nodeId);
    if (idx < 0)
        return { ok: false, error: `节点 ${node?.nodeId} 在策略中未找到（意外）` };
    nodes[idx] = newNode;
    fs.writeFileSync(ref.file, JSON.stringify(ref.data, null, 2) + '\n', 'utf8');
    return {
        ok: true,
        written: true,
        file: ref.file,
        nodeId: node?.nodeId,
        changes,
        warnings: validation.warnings,
        before,
        after: summarizeMergeNode(newNode),
    };
}
