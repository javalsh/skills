import * as fs from 'fs';
import path from 'path';
import { getHumanStrategyDefinition, loadLocalStrategy, locateMergeNode, summarizeMergeNode, validateMergeNode, renderMergeNodeSummary, applyMergeNodeSet, downloadPredefinedById, auditPredefinedVersions, uploadHumanStrategyDefinition, createEmptyHumanStrategy, createPatchFromBaseline, queryStrategyClause, normalizePart, parseStrategyById, compositeHumanStrategy, strategyIdLink, getConfig, } from '../../core/api/index.js';
import { getStrategiesRoot } from '../../core/artifact-graph/paths.js';
import { autoLogin } from '../shared/auth.js';
import { findStrategyDirById } from '../../core/api/strategy.js';
import { out, fail, formatPredefinedSummary, printIndented } from '../shared/utils.js';
/** 加载本地策略并定位合并节点（get/validate 共用） */
function resolveMergeNode(json, idRaw, nodeRaw) {
    const id = Number(idRaw);
    if (!Number.isInteger(id) || id <= 0)
        return fail(json, '--id 必须是正整数');
    const nodeId = nodeRaw != null ? Number(nodeRaw) : undefined;
    if (nodeRaw != null && (!Number.isInteger(nodeId) || nodeId < 0))
        return fail(json, '--node 必须是非负整数');
    const ref = loadLocalStrategy(id);
    if (ref.error || !ref.data)
        return fail(json, ref.error ?? '策略读取失败');
    const loc = locateMergeNode(ref.data, nodeId);
    if (loc.error || !loc.node)
        return fail(json, loc.error ?? '未找到合并节点');
    return { id, ref, node: loc.node, candidates: loc.candidates };
}
const collectRepeat = (v, prev) => [...prev, v];
export function registerStrategyCommand(program) {
    const strategy = program.command('strategy').description('meta 后台策略补丁操作');
    strategy
        .command('create')
        .description('创建补丁策略：--empty 建空策略(nodeId=100/NULL)；--from-baseline <源策略id> 基于某基线创建。均下到本地 strategies/<bt>/<id>/')
        .option('--business <bt>', 'businessType，如 HOT_WORD（--empty 时必填；--from-baseline 时从源策略自动读）')
        .option('--title <title>', '策略标题（--empty 时必填，须与用户澄清；--from-baseline 时自动生成）')
        .option('--description <desc>', '策略描述（--empty 时必填，须与用户澄清；--from-baseline 时自动生成）')
        .option('--reason <reason>', '创建原因（--empty 时必填；--from-baseline 时可选，缺省用默认）')
        .option('--from-baseline <strategyId>', '基于某基线创建：源策略 id（自动取其最新 version + title 拼补丁名）')
        .option('--empty', '创建空补丁（不基于任何基线）')
        .option('--dry-run', '只回显将发送的请求体，不实际创建')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const hasBaseline = opts.fromBaseline != null && String(opts.fromBaseline).trim() !== '';
        if (hasBaseline && opts.empty) {
            return fail(!!opts.json, '--from-baseline 与 --empty 互斥，只能选一个');
        }
        if (!hasBaseline && !opts.empty) {
            return fail(!!opts.json, '必须明确来源：--empty（空补丁）或 --from-baseline <源策略id>（基于基线创建，须提供源策略 id）');
        }
        if (hasBaseline) {
            if (!/^\d+$/.test(String(opts.fromBaseline))) {
                return fail(!!opts.json, '--from-baseline 必须是数字源策略 id。不知道基于哪个基线就先 vbstrat baseline list --business <bt> 查。');
            }
            if (!opts.dryRun && !(await autoLogin(!!opts.json)))
                return;
            const res = await createPatchFromBaseline({
                sourceId: Number(opts.fromBaseline),
                title: opts.title,
                description: opts.description,
                reason: opts.reason,
                dryRun: !!opts.dryRun,
            });
            return out(!!opts.json, res, () => {
                const opLabel = { context: 'operator.json', arg: '本次传入', identity: '登录身份', unset: '未设置' }[res.operatorSource ?? 'unset'];
                if (res.dryRun) {
                    console.log(`【dry-run】将基于源策略 ${res.sourceId}（version=${res.sourceVersion}「${res.sourceTitle}」）创建补丁，operatorId=${res.operatorId}（来源:${opLabel}）`);
                    console.log('请求体（未实际创建）:');
                    console.log(printIndented(res.requestBody, 2));
                    return;
                }
                if (res.todo)
                    return console.log(`TODO: ${res.todo}`);
                if (res.gateBlocked) {
                    console.error('写操作被拦截（未通过登录门槛）:');
                    (res.gateReasons ?? []).forEach((r) => console.error(`  - ${r}`));
                    return;
                }
                if (res.error) {
                    console.error(`创建失败: ${res.error}`);
                    if (res.response) {
                        console.error('接口返回:');
                        console.error(printIndented(res.response, 2));
                    }
                    return;
                }
                const idCell = res.id != null ? strategyIdLink(getConfig(), res.id) : '?';
                console.log(`创建成功: 补丁策略 ${idCell}（基于源策略 ${res.sourceId} v${res.sourceVersion}「${res.sourceTitle}」，business=${res.businessType}，operatorId=${res.operatorId} 来源:${opLabel}）`);
                if (res.savedTo) {
                    console.log(`已下载到本地: ${res.savedTo}`);
                    console.log(`下一步：编辑该 strategy.json 改召回/排序节点，再 vbstrat strategy upload --id ${res.id} 上传`);
                }
            });
        }
        // 空补丁
        const missing = [];
        if (!opts.business || String(opts.business).trim() === '')
            missing.push('--business');
        if (!opts.title || String(opts.title).trim() === '')
            missing.push('--title');
        if (!opts.description || String(opts.description).trim() === '')
            missing.push('--description');
        if (!opts.reason || String(opts.reason).trim() === '')
            missing.push('--reason');
        if (missing.length) {
            return fail(!!opts.json, `创建空补丁需先澄清：${missing.join('、')}。这些值须与用户确认，不能臆造。`);
        }
        if (!opts.dryRun && !(await autoLogin(!!opts.json)))
            return;
        const res = await createEmptyHumanStrategy({
            businessType: opts.business,
            title: opts.title,
            description: opts.description,
            reason: opts.reason,
            dryRun: !!opts.dryRun,
        });
        out(!!opts.json, res, () => {
            const opLabel = { context: 'operator.json', arg: '本次传入', identity: '登录身份', unset: '未设置' }[res.operatorSource ?? 'unset'];
            if (res.dryRun) {
                console.log(`【dry-run】将创建空补丁策略（business=${opts.business}），operatorId=${res.operatorId}（来源:${opLabel}）`);
                console.log('请求体（未实际创建）:');
                console.log(printIndented(res.requestBody, 2));
                return;
            }
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.gateBlocked) {
                console.error('写操作被拦截（未通过登录门槛）:');
                (res.gateReasons ?? []).forEach((r) => console.error(`  - ${r}`));
                return;
            }
            if (res.error) {
                console.error(`创建失败: ${res.error}`);
                if (res.response) {
                    console.error('接口返回:');
                    console.error(printIndented(res.response, 2));
                }
                return;
            }
            const idCell = res.id != null ? strategyIdLink(getConfig(), res.id) : '?';
            console.log(`创建成功: 空补丁策略 ${idCell}（business=${res.businessType}，operatorId=${res.operatorId} 来源:${opLabel}）`);
            if (res.savedTo) {
                console.log(`已下载到本地: ${res.savedTo}`);
                console.log(`下一步：编辑该 strategy.json 加召回/排序节点，再 vbstrat strategy upload --id ${res.id} 上传`);
            }
        });
    });
    strategy
        .command('get')
        .description('查询补丁策略详情并保存到 vbstrat/strategies/<businessType>/<id>/，默认联动下载引用的预定义')
        .requiredOption('--id <id>', '显示策略 ID')
        .option('--out <path>', '自定义策略目录')
        .option('--no-predefined', '不下载引用的预定义')
        .option('--no-ranking', '不下载 ranking 配置')
        .option('--concurrency <n>', '预定义下载并发数', '8')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        const res = await getHumanStrategyDefinition(id, {
            out: opts.out,
            predefined: opts.predefined !== false,
            ranking: opts.ranking !== false,
            concurrency: Number(opts.concurrency) || 8,
        });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`查询失败: HTTP ${res.status} ${res.error}`);
            console.log(`查询策略 ${strategyIdLink(getConfig(), res.id)}: HTTP ${res.status}`);
            console.log(`策略目录: ${res.dir}`);
            console.log(`  策略本体: ${res.savedTo}`);
            if (res.predefined) {
                const p = res.predefined;
                console.log(`  ${formatPredefinedSummary(p)}`);
                p.results.filter((r) => !r.ok).forEach((r) => console.log(`    x [${r.categoryId}] ${r.name}: ${r.error}`));
            }
            if (res.ranking) {
                const r = res.ranking;
                if (r.todo) {
                    console.log(`  ranking: TODO ${r.todo}`);
                }
                else if (r.total > 0) {
                    console.log(`  ranking: 共 ${r.total} 个, 成功 ${r.ok}, 失败 ${r.failed} -> ranking/<nodeId>/`);
                    if (r.extractorTotal > 0) {
                        console.log(`  extractor: 共 ${r.extractorTotal} 个, 成功 ${r.extractorOk}, 失败 ${r.extractorFailed} -> ranking/<nodeId>/extractors/`);
                    }
                    if (r.estimatorTotal > 0) {
                        console.log(`  estimator: 共 ${r.estimatorTotal} 个, 成功 ${r.estimatorOk}, 失败 ${r.estimatorFailed} -> ranking/<nodeId>/estimators/`);
                    }
                    if (r.rankerTotal > 0) {
                        console.log(`  ranker: 共 ${r.rankerTotal} 个, 成功 ${r.rankerOk}, 失败 ${r.rankerFailed} -> ranking/<nodeId>/rankers/`);
                    }
                    r.results.filter((x) => !x.ok).forEach((x) => console.log(`    x [node ${x.nodeId}] ${x.rankingName}: ${x.error}`));
                    r.results.forEach((x) => {
                        (x.extractors ?? []).filter((e) => !e.ok).forEach((e) => console.log(`    x [node ${x.nodeId}] extractor ${e.exp}: ${e.error}`));
                        (x.estimators ?? []).filter((e) => !e.ok).forEach((e) => console.log(`    x [node ${x.nodeId}] estimator ${e.exp}: ${e.error}`));
                        (x.rankers ?? []).filter((r) => !r.ok).forEach((r) => console.log(`    x [node ${x.nodeId}] ranker ${r.name}: ${r.error}`));
                    });
                }
            }
            if (res.consoleUrl)
                console.log(`  策略平台: ${res.consoleUrl}`);
        });
    });
    strategy
        .command('machine-id')
        .description('获取显示策略的机器策略id（machineStrategyId）：本地优先读 strategy.json，无则远程拉取。策略补丁（patch）会先经 debug/compositeHumanStrategy 融合基线再编译。只读，不调 actuator')
        .requiredOption('--id <id>', '显示策略 ID（数字）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        const ps = await parseStrategyById(id);
        out(!!opts.json, ps, () => {
            if (ps.todo)
                return console.log(`TODO: ${ps.todo}`);
            if (!ps.ok || !ps.machineStrategyId) {
                console.error(`编译失败或未拿到机器策略 id: ${ps.error ?? `HTTP ${ps.status}`}`);
                if (ps.fieldErrors?.length) {
                    console.error('字段校验错误:');
                    ps.fieldErrors.forEach((fe) => console.error(`  ${fe.path}: ${fe.message}`));
                }
                return;
            }
            console.log(`显示策略 ${strategyIdLink(getConfig(), id)}（businessType=${ps.businessType ?? '?'}）`);
            if (ps.composited) {
                console.log('类型: 策略补丁（已 composite 融合基线后编译）');
                if (ps.compositeStrategyFile)
                    console.log(`融合结果: ${ps.compositeStrategyFile}`);
            }
            else {
                console.log('类型: 基线策略（单步编译）');
            }
            console.log(`机器策略id: ${ps.machineStrategyId}`);
        });
    });
    strategy
        .command('composite')
        .description('策略补丁融合：将补丁策略与来源基线合并，生成完整策略并落盘 compositeStrategy.json（只读，不修改线上）')
        .requiredOption('--id <id>', '补丁策略 ID')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        const ref = loadLocalStrategy(id);
        if (ref.error)
            return fail(!!opts.json, ref.error);
        const strategyData = ref.data;
        const isPatch = strategyData?.patch === true ||
            (strategyData?.sourceHumanStrategyId != null && strategyData.sourceHumanStrategyId > 0);
        if (!isPatch) {
            return fail(!!opts.json, `策略 ${id} 不是补丁策略（无 patch:true 也无 sourceHumanStrategyId），无需融合。基线策略本身就是完整策略，可直接分析 strategy.json。`);
        }
        // versionIds 优先用接口返回的；缺失则从 sourceHumanStrategyId/Version + id/version 拼接
        let layers = strategyData?.versionIds;
        if (!Array.isArray(layers) || layers.length === 0) {
            if (strategyData?.sourceHumanStrategyId != null &&
                strategyData.sourceHumanStrategyId > 0) {
                layers = [
                    { id: strategyData.sourceHumanStrategyId, version: strategyData.sourceHumanStrategyVersion },
                    { id: strategyData.id, version: strategyData.version },
                ];
            }
        }
        if (!Array.isArray(layers) || layers.length === 0) {
            return fail(!!opts.json, '策略缺少 versionIds 字段，且 sourceHumanStrategyId 无效，无法融合。请检查 strategy.json 是否完整。');
        }
        const res = await compositeHumanStrategy(ref.businessType, layers);
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (!res.ok || !res.humanStrategy) {
                console.error(`融合失败: ${res.error ?? `HTTP ${res.status}`}`);
                if (res.response)
                    console.error('接口返回:', JSON.stringify(res.response).slice(0, 500));
                return;
            }
            const dir = path.dirname(ref.file);
            const compositeFile = path.join(dir, 'compositeStrategy.json');
            const compositeData = {
                businessType: ref.businessType,
                humanStrategy: res.humanStrategy,
                versionIds: layers,
            };
            fs.writeFileSync(compositeFile, JSON.stringify(compositeData, null, 2), 'utf8');
            const baselineId = layers[0]?.id ?? '?';
            const baselineVer = layers[0]?.version ?? '?';
            const patchVer = layers[1]?.version ?? '?';
            const nodeCount = res.humanStrategy?.nodes?.length ?? 0;
            console.log(`策略 ${strategyIdLink(getConfig(), id)} 融合成功`);
            console.log(`基线: ${baselineId} (v${baselineVer})`);
            console.log(`补丁: ${id} (v${patchVer})`);
            console.log(`融合结果: ${compositeFile}（${nodeCount} 个节点）`);
            console.log(`下一步：基于 compositeStrategy.json 分析策略，或 vbstrat strategy machine-id --id ${id} 编译机器策略`);
        });
    });
    strategy
        .command('patch-copy-dsl')
        .description('从基线策略拷贝指定节点中指定分区的 DSL 到补丁策略。只改本地 strategy.json，不上传。\n若 --dsl-name / --partition 都不传，则列出该节点所有 DSL 供选择（不会全部拷贝）。')
        .requiredOption('--id <id>', '补丁策略 ID')
        .requiredOption('--node <nodeId>', '要拷贝的召回节点 ID')
        .option('--dsl-name <name>', '指定要拷贝的 DSL name（如 A、B、C），不传则按 --partition 匹配')
        .option('--partition <name>', '按分区名筛选 DSL（如 3A），精准定位到含该分区的 DSL；不传则列出所有 DSL 让用户选')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const json = !!opts.json;
        const patchId = Number(opts.id);
        if (!Number.isInteger(patchId) || patchId <= 0)
            return fail(json, '--id 必须是正整数');
        const nodeId = Number(opts.node);
        if (!Number.isInteger(nodeId) || nodeId <= 0)
            return fail(json, '--node 必须是正整数');
        // 1. 加载补丁
        const patchRef = loadLocalStrategy(patchId);
        if (patchRef.error)
            return fail(json, `补丁策略加载失败: ${patchRef.error}`);
        const patchData = patchRef.data;
        const baselineId = patchData?.sourceHumanStrategyId;
        if (baselineId == null || baselineId <= 0) {
            return fail(json, `策略 ${patchId} 不是补丁（缺少 sourceHumanStrategyId）。只有补丁策略才需要从基线拷贝 DSL。`);
        }
        // 2. 获取基线策略（本地优先，无则远程下载）
        const root = getStrategiesRoot();
        const baselineDir = findStrategyDirById(root, baselineId);
        let baselineData;
        let baselineSource = '';
        if (baselineDir) {
            try {
                baselineData = JSON.parse(fs.readFileSync(path.join(baselineDir, 'strategy.json'), 'utf8'));
                baselineSource = `本地 ${baselineDir}`;
            }
            catch {
                baselineData = undefined;
            }
        }
        if (!baselineData) {
            const fetched = await getHumanStrategyDefinition(baselineId, { cwd: process.cwd(), predefined: false, ranking: false });
            if (fetched.todo)
                return fail(json, `下载基线策略失败: ${fetched.todo}`);
            if (fetched.error || !fetched.data)
                return fail(json, `下载基线策略 ${baselineId} 失败: ${fetched.error ?? '无数据'}`);
            baselineData = fetched.data;
            baselineSource = `远程下载 (id=${baselineId})`;
        }
        // 3. 在基线中定位目标节点
        const baselineNodes = baselineData?.humanStrategy?.nodes ?? [];
        const baselineNode = baselineNodes.find((n) => n?.nodeId === nodeId);
        if (!baselineNode) {
            return fail(json, `基线策略 ${baselineId} 中不存在 nodeId=${nodeId} 的节点。现有节点: ${baselineNodes.map((n) => n?.nodeId).join(', ')}`);
        }
        const baselineDslList = baselineNode?.configuration?.recallGraphNodeConfiguration?.dslList ?? [];
        if (!baselineDslList.length) {
            return fail(json, `基线 nodeId=${nodeId} 的 dslList 为空，无可拷贝的 DSL。`);
        }
        // 4. 按 --dsl-name 或 --partition 匹配 DSL
        const dslName = opts.dslName != null ? String(opts.dslName).trim() : undefined;
        const partitionName = opts.partition != null ? String(opts.partition).trim() : undefined;
        let matchedDsls;
        let matchReason;
        if (dslName) {
            matchedDsls = baselineDslList.filter((dsl) => dsl?.name === dslName);
            if (matchedDsls.length === 0) {
                return fail(json, `基线 nodeId=${nodeId} 中无 name="${dslName}" 的 DSL。现有 DSL: ${baselineDslList.map((d) => `${d?.name}「${d?.description ?? ''}」`).join(', ')}`);
            }
            if (matchedDsls.length > 1) {
                return fail(json, `基线 nodeId=${nodeId} 中存在多个 name="${dslName}" 的 DSL（共 ${matchedDsls.length} 条），请进一步用 --partition 区分。`);
            }
            matchReason = `--dsl-name "${dslName}"`;
        }
        else if (partitionName) {
            matchedDsls = baselineDslList.filter((dsl) => {
                const parts = dsl?.partitions ?? [];
                return parts.some((p) => p?.name === partitionName);
            });
            if (matchedDsls.length === 0) {
                const allParts = baselineDslList.flatMap((d) => (d?.partitions ?? []).map((p) => p?.name).filter(Boolean));
                return fail(json, `基线 nodeId=${nodeId} 中无分区名为 "${partitionName}" 的 DSL。现有分区: ${[...new Set(allParts)].join(', ')}`);
            }
            if (matchedDsls.length > 1) {
                const list = matchedDsls.map((d, i) => `  ${i + 1}. name="${d?.name}"「${d?.description ?? ''}」分区=[${(d?.partitions ?? []).map((p) => p?.name).join(', ')}]`).join('\n');
                return fail(json, `分区 "${partitionName}" 在 nodeId=${nodeId} 中匹配到 ${matchedDsls.length} 条 DSL，请用 --dsl-name 指定其中一条：\n${list}`);
            }
            matchReason = `--partition "${partitionName}"`;
        }
        else {
            // 都没指定 → 列出所有 DSL，不拷贝
            if (json) {
                const list = baselineDslList.map((d) => ({
                    name: d?.name,
                    description: d?.description ?? '',
                    partitions: (d?.partitions ?? []).map((p) => p?.name).filter(Boolean),
                }));
                console.log(JSON.stringify({ nodeId, baselineId, dsls: list }));
            }
            else {
                const bs = baselineSource || '远程下载';
                console.log(`基线策略 ${baselineId}，节点 nodeId=${nodeId} 的 DSL 列表（来源: ${bs}）：`);
                console.log('');
                baselineDslList.forEach((dsl) => {
                    const parts = (dsl?.partitions ?? []).map((p) => p?.name).filter(Boolean).join(', ');
                    console.log(`  name="${dsl?.name}"  分区=[${parts || '无'}]  「${dsl?.description ?? ''}」`);
                });
                console.log('');
                console.log('请指定要拷贝的 DSL：vbstrat strategy patch-copy-dsl --id <补丁id> --node <nodeId> --dsl-name <A|B|C>');
                console.log('或者用分区名定位：vbstrat strategy patch-copy-dsl --id <补丁id> --node <nodeId> --partition <分区名>');
            }
            return;
        }
        // 5. 拷贝 DSL 到补丁
        const dslToCopy = JSON.parse(JSON.stringify(matchedDsls[0]));
        const patchNodes = patchData?.humanStrategy?.nodes ?? [];
        let patchNode = patchNodes.find((n) => n?.nodeId === nodeId);
        if (!patchNode) {
            patchNode = {
                nodeId,
                policyType: 'CUSTOMIZED',
                configuration: {
                    recallGraphNodeConfiguration: {
                        dslList: [],
                    },
                },
            };
            patchData.humanStrategy.nodes.push(patchNode);
        }
        if (!patchNode.configuration)
            patchNode.configuration = {};
        if (!patchNode.configuration.recallGraphNodeConfiguration) {
            patchNode.configuration.recallGraphNodeConfiguration = {};
        }
        if (!Array.isArray(patchNode.configuration.recallGraphNodeConfiguration.dslList)) {
            patchNode.configuration.recallGraphNodeConfiguration.dslList = [];
        }
        const patchDslList = patchNode.configuration.recallGraphNodeConfiguration.dslList;
        const existingIdx = patchDslList.findIndex((d) => d?.name === dslToCopy.name);
        if (existingIdx >= 0) {
            patchDslList[existingIdx] = dslToCopy;
        }
        else {
            patchDslList.push(dslToCopy);
        }
        // 6. 落盘
        fs.writeFileSync(patchRef.file, JSON.stringify(patchData, null, 2) + '\n', 'utf8');
        const parts = (dslToCopy.partitions ?? []).map((p) => p?.name).filter(Boolean).join(', ');
        const action = existingIdx >= 0 ? '覆盖' : '追加';
        out(json, {
            patchId,
            nodeId,
            dslName: dslToCopy.name,
            description: dslToCopy.description ?? '',
            partitions: (dslToCopy.partitions ?? []).map((p) => p?.name).filter(Boolean),
            matchReason,
            baselineId,
            action,
            file: patchRef.file,
        }, () => {
            console.log(`${action}成功: 从基线 ${baselineId}（${baselineSource}）拷贝 nodeId=${nodeId} 的 DSL name="${dslToCopy.name}"`);
            console.log(`  描述: ${dslToCopy.description ?? '(无)'}`);
            console.log(`  分区: [${parts || '无'}]`);
            console.log(`  匹配方式: ${matchReason}`);
            console.log(`  写入: ${patchRef.file}`);
            console.log('');
            console.log(`下一步: 编辑 ${patchRef.file} 修改该 DSL，然后:`);
            console.log(`  1. vbstrat strategy upload --id ${patchId} --reason "<改动说明>"`);
            console.log(`  2. vbstrat strategy composite --id ${patchId}`);
            console.log(`  3. vbstrat actuate --strategy ${patchId} [--request <请求文件>]`);
        });
    });
    strategy
        .command('predefined')
        .description('单独下载某策略引用的所有预定义到 vbstrat/strategies/<businessType>/<id>/predefined/')
        .requiredOption('--id <id>', '显示策略 ID')
        .option('--out <path>', '自定义策略目录')
        .option('--refresh', '强制远程重新拉取策略（默认优先读本地 strategy.json）')
        .option('--concurrency <n>', '下载并发数', '8')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        const res = await downloadPredefinedById(id, {
            out: opts.out,
            refresh: !!opts.refresh,
            concurrency: Number(opts.concurrency) || 8,
        });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`失败: ${res.error}`);
            console.log(`策略 ${res.id} 预定义下载（策略来源: ${res.source === 'local' ? '本地' : '远程'}，businessType: ${res.businessType}）`);
            console.log(`目录: ${res.dir}/predefined/`);
            if (res.predefined) {
                const p = res.predefined;
                console.log(formatPredefinedSummary(p));
                p.results.filter((r) => !r.ok).forEach((r) => console.log(`  ✗ [${r.categoryId}] ${r.name}: ${r.error}`));
            }
        });
    });
    strategy
        .command('predefined-diff')
        .description('审计策略引用的所有预定义与某一版本的差异（二选一）：--vs prev 对比前一版(落 predefined_old/)，--vs latest 对比最新版(落 predefined_new/)；引用版总是落 predefined/')
        .requiredOption('--id <id>', '显示策略 ID')
        .requiredOption('--vs <target>', '对比对象（必填，二选一）：prev=前一版(V-1) / latest=最新版(L)')
        .option('--out <path>', '自定义策略目录')
        .option('--refresh', '强制远程重新拉取策略（默认优先读本地 strategy.json）')
        .option('--concurrency <n>', '并发数', '8')
        .option('--changed-only', '只列有差异项')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        const vs = String(opts.vs);
        if (vs !== 'prev' && vs !== 'latest') {
            return fail(!!opts.json, "--vs 取值无效，必须二选一：prev（对比前一版）或 latest（对比最新版）");
        }
        const res = await auditPredefinedVersions(id, {
            out: opts.out,
            refresh: !!opts.refresh,
            concurrency: Number(opts.concurrency) || 8,
            vs,
        });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`失败: ${res.error}`);
            const vsLabel = res.vs === 'prev' ? '前一版(V-1)' : '最新版(L)';
            console.log(`策略 ${res.id} 预定义版本差异审计 [对比${vsLabel}]（策略来源: ${res.source === 'local' ? '本地' : '远程'}，businessType: ${res.businessType}）`);
            const s = res.stats;
            if (s) {
                if (res.vs === 'prev') {
                    console.log(`共 ${s.total} 个预定义；可比上一版 ${s.comparablePrev ?? 0}；vs上一版有差异 ${s.changedVsPrev ?? 0}；取版失败 ${s.failed}`);
                }
                else {
                    console.log(`共 ${s.total} 个预定义；vs最新版有差异 ${s.changedVsLatest ?? 0}（其中陈旧 ${s.stale ?? 0}）；取版失败 ${s.failed}`);
                }
            }
            if (res.predefinedDir)
                console.log(`引用版本目录: ${res.predefinedDir}/`);
            if (res.oldDir)
                console.log(`上一版本目录: ${res.oldDir}/`);
            if (res.newDir)
                console.log(`最新版本目录: ${res.newDir}/`);
            if (res.reportFile)
                console.log(`完整报告: ${res.reportFile}`);
            const items = res.items ?? [];
            const shown = opts.changedOnly
                ? items.filter((i) => (res.vs === 'prev' ? i.changedVsPrev : i.changedVsLatest))
                : items;
            if (shown.length === 0)
                return console.log(opts.changedOnly ? '\n（无差异项）' : '\n（无引用）');
            const countDiff = (t) => {
                if (!t)
                    return '';
                const ls = t.split('\n');
                const add = ls.filter((l) => l.startsWith('  + ')).length;
                const del = ls.filter((l) => l.startsWith('  - ')).length;
                return ` +${add}/-${del}行`;
            };
            if (res.vs === 'prev') {
                console.log('\n汇总【策略版本 | 前一版 | 标题 | 差异内容描述】：');
                for (const i of shown) {
                    const prev = i.prevVersion === undefined ? '无' : `v${i.prevVersion}`;
                    const desc = i.prevVersion === undefined
                        ? '无上一版可比'
                        : i.changedVsPrev
                            ? `改动${countDiff(i.vsPrevDiff)}`
                            : i.prevSavedTo
                                ? '无变动'
                                : '不可比';
                    console.log(`${i.changedVsPrev ? '⚠ ' : '  '}v${i.referencedVersion} | ${prev} | ${i.name} | ${desc}`);
                    if (i.note)
                        console.log(`      注: ${i.note}`);
                }
            }
            else {
                console.log('\n汇总【策略版本 | 最新版 | 标题 | 差异内容描述】：');
                for (const i of shown) {
                    const latest = i.latestVersion === undefined ? '?' : `v${i.latestVersion}`;
                    const desc = i.latestVersion === undefined
                        ? '最新版未知'
                        : i.latestVersion === i.referencedVersion
                            ? '已是最新'
                            : i.changedVsLatest
                                ? `${i.stale ? '陈旧' : '差异'}${countDiff(i.vsLatestDiff)}`
                                : '无实质差异';
                    console.log(`${i.stale ? '⚠ ' : '  '}v${i.referencedVersion} | ${latest} | ${i.name} | ${desc}`);
                    if (i.note)
                        console.log(`      注: ${i.note}`);
                }
            }
        });
    });
    strategy
        .command('query')
        .description('查询策略某部位（fq/q/rerank）某关键词的条款写法，自动展开 predefined 引用（默认先远程下载更新再查，--local 只读本地）')
        .requiredOption('--id <id>', '显示策略 ID')
        .requiredOption('--part <part>', '部位：fq=filter，q=query，rerank=二排')
        .requiredOption('--keyword <kw>', '关键词（匹配 predefined 名称/字段名/描述/表达式）')
        .option('--out <path>', '策略目录；默认 vbstrat/strategies/<businessType>/<id>/')
        .option('--refresh', '强制远程重新拉取策略')
        .option('--local', '只读本地缓存、不下载更新（默认会先远程拉取最新）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        const part = normalizePart(opts.part);
        if (!part)
            return fail(!!opts.json, `--part 取值无效，应为 fq/q/rerank（或 filter/query/二排）`);
        const res = await queryStrategyClause(id, part, opts.keyword, {
            out: opts.out,
            refresh: !!opts.refresh,
            local: !!opts.local,
        });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`失败: ${res.error}`);
            const partLabel = { filter: 'fq(filter)', query: 'q(query)', rerank: '二排(rerank)' }[res.part];
            console.log(`策略 ${res.id}（${res.businessType}，来源:${res.source === 'local' ? '本地' : '远程'}）` +
                ` 部位 ${partLabel} 关键词「${res.keyword}」`);
            console.log(`扫描 ${res.scannedNodes} 个召回节点 / ${res.scannedDsls} 条 DSL，命中 ${res.hits.length} 处\n`);
            if (res.hits.length === 0)
                return console.log('（无命中）');
            res.hits.forEach((h, i) => {
                console.log(`#${i + 1} 节点 nodeId=${h.nodeId} · DSL[${h.dslIndex}] ${h.dslName ?? ''}「${h.dslDescription ?? ''}」`);
                console.log(`   路径: ${h.path}`);
                console.log(`   命中: ${h.matchedOn}`);
                if (h.expansion) {
                    const e = h.expansion;
                    const src = { local: '本地', remote: '远程', circular: '循环引用', missing: '未找到' }[e.source];
                    console.log(`   predefined: ${e.name} (categoryId=${e.categoryId}, v${e.version ?? '?'}, 来源:${src})`);
                    if (e.error)
                        console.log(`     ⚠ ${e.error}`);
                    else if (e.query !== undefined) {
                        console.log(`     query 写法:`);
                        console.log(printIndented(e.query, 7));
                    }
                }
                else {
                    console.log(`   条款:`);
                    console.log(printIndented(h.clause, 7));
                }
                console.log('');
            });
        });
    });
    // ── strategy merge-node ──
    const mergeNode = strategy
        .command('merge-node')
        .description('合并节点（mergeGraphNodeConfiguration）配置查看与校验，知识见 knowledge/merge-node.md');
    mergeNode
        .command('get')
        .description('查看合并节点配置解读（默认先远程刷新策略，--local 只读本地）')
        .requiredOption('--id <id>', '显示策略 ID')
        .option('--node <nodeId>', '指定节点 id（缺省自动定位含 mergeGraphNodeConfiguration 的节点）')
        .option('--local', '只读本地缓存、不刷新（默认会先远程拉取最新）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const json = !!opts.json;
        if (!opts.local) {
            const r = await getHumanStrategyDefinition(Number(opts.id), { predefined: false, ranking: false });
            if (r.todo || r.error) {
                if (!json)
                    console.error(`⚠ 远程刷新失败（${r.todo ?? r.error}），退化为只读本地缓存`);
            }
        }
        const { ref, node, candidates } = resolveMergeNode(json, opts.id, opts.node);
        const summary = summarizeMergeNode(node);
        const validation = validateMergeNode(ref.data, node, { businessType: ref.businessType });
        out(json, { id: Number(opts.id), businessType: ref.businessType, file: ref.file, candidates, summary, validation }, () => {
            console.log(`策略 ${opts.id}（${ref.businessType}）  文件: ${ref.file}`);
            if (candidates?.length)
                console.log(`⚠ 存在多个合并节点候选: [${candidates.join(', ')}]，当前展示 nodeId=${summary.nodeId}（可用 --node 指定）`);
            renderMergeNodeSummary(summary).forEach((l) => console.log(l));
            validation.errors.forEach((e) => console.log(`  ✗ ERROR: ${e}`));
            validation.warnings.forEach((w) => console.log(`  ⚠ WARN: ${w}`));
            if (validation.ok && !validation.warnings.length && summary.state !== 'disabled')
                console.log('  ✓ 校验通过');
        });
    });
    mergeNode
        .command('validate')
        .description('校验本地合并节点配置（上传前自查；有 ERROR 时退出码非 0）。只读本地，不发请求')
        .requiredOption('--id <id>', '显示策略 ID')
        .option('--node <nodeId>', '指定节点 id（缺省自动定位）')
        .option('--file <path>', '校验待写入的 mergeGraphNodeConfiguration 文件（set --file 前预检，不改策略）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const json = !!opts.json;
        const { ref, node } = resolveMergeNode(json, opts.id, opts.node);
        let target = node;
        if (opts.file) {
            let body;
            try {
                body = JSON.parse(fs.readFileSync(opts.file, 'utf8'));
            }
            catch (e) {
                return fail(json, `--file 读取/解析失败: ${e?.message ?? e}`);
            }
            if (body?.mergeGraphNodeConfiguration != null)
                body = body.mergeGraphNodeConfiguration;
            target = JSON.parse(JSON.stringify(node));
            target.policyType = 'CUSTOMIZED';
            target.configuration = { ...(target.configuration ?? {}), mergeGraphNodeConfiguration: body };
        }
        const summary = summarizeMergeNode(target);
        const validation = validateMergeNode(ref.data, target, { businessType: ref.businessType });
        out(json, { id: Number(opts.id), businessType: ref.businessType, nodeId: summary.nodeId, state: summary.state, file: opts.file, validation }, () => {
            console.log(`策略 ${opts.id}（${ref.businessType}）合并节点 #${summary.nodeId} 校验（状态: ${summary.state}${opts.file ? `，预检文件: ${opts.file}` : ''}）`);
            validation.errors.forEach((e) => console.log(`  ✗ ERROR: ${e}`));
            validation.warnings.forEach((w) => console.log(`  ⚠ WARN: ${w}`));
            if (validation.ok)
                console.log(validation.warnings.length ? '  ✓ 无 ERROR（有 WARN，请人工确认）' : '  ✓ 校验通过');
        });
        if (!validation.ok)
            process.exit(1);
    });
    mergeNode
        .command('set')
        .description('修改合并节点配置（只写本地 strategy.json，写前强制校验；上传须用户明确确认后另走 strategy upload）')
        .requiredOption('--id <id>', '显示策略 ID')
        .option('--node <nodeId>', '指定节点 id（缺省自动定位）')
        .option('--merge-type <type>', '合并类型：SCORE_BASED/WEIGHT_BASED/PARTITION_BASED/PARTITION_GROUP_BASED/PARTITION_APPOINT_BASED')
        .option('--weights <spec>', '节点权重，如 "1:100,2:1"（整体替换；仅 WEIGHT_BASED/SCORE_BASED）')
        .option('--partition-rule <spec>', '分区规则，语法 组:分区1/分区2:limit[~maxLimit]，如 "RECOMMEND:3A:3~10"；可重复传（整体替换）；组=NONE 表示不分组', collectRepeat, [])
        .option('--unique-key <key>', '顶层排重键（如 userId/ID）；传 none 清除')
        .option('--limit <n>', 'item 级合并后截断条数；传 none 清除')
        .option('--multi-source-priority <bool>', 'true/false，多路同召置顶（仅 PARTITION_BASED 生效）')
        .option('--file <path>', '模式 B：mergeGraphNodeConfiguration 完整对象文件，整体替换（与参数化选项互斥；多条件 items 用这个）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const json = !!opts.json;
        const hasParam = opts.mergeType != null || opts.weights != null || (opts.partitionRule?.length ?? 0) > 0
            || opts.uniqueKey != null || opts.limit != null || opts.multiSourcePriority != null;
        if (opts.file && hasParam)
            return fail(json, '--file（整体替换）与参数化选项互斥，只能选一种模式');
        if (!opts.file && !hasParam)
            return fail(json, '未传入任何修改：参数化（--merge-type/--weights/--partition-rule/--unique-key/--limit/--multi-source-priority）或 --file 整体替换');
        const { ref, node } = resolveMergeNode(json, opts.id, opts.node);
        const res = applyMergeNodeSet(ref, node, {
            mergeType: opts.mergeType,
            weightsSpec: opts.weights,
            partitionRuleSpecs: opts.partitionRule?.length ? opts.partitionRule : undefined,
            uniqueKey: opts.uniqueKey,
            limit: opts.limit,
            multiSourcePriority: opts.multiSourcePriority,
            file: opts.file,
        });
        out(json, { id: Number(opts.id), businessType: ref.businessType, ...res }, () => {
            if (res.error)
                return console.error(`错误: ${res.error}`);
            if (!res.ok) {
                console.error(`写前校验未通过，未落盘：`);
                (res.errors ?? []).forEach((e) => console.error(`  ✗ ERROR: ${e}`));
                (res.warnings ?? []).forEach((w) => console.error(`  ⚠ WARN: ${w}`));
                return;
            }
            console.log(`✓ 已写入本地（未上传）: ${res.file}`);
            console.log(`变更点:`);
            (res.changes ?? []).forEach((c) => console.log(`  · ${c}`));
            if (res.before) {
                console.log('── 改前 ──');
                renderMergeNodeSummary(res.before).forEach((l) => console.log(l));
            }
            if (res.after) {
                console.log('── 改后 ──');
                renderMergeNodeSummary(res.after).forEach((l) => console.log(l));
            }
            (res.warnings ?? []).forEach((w) => console.log(`  ⚠ WARN: ${w}`));
            console.log(`下一步：确认无误后由用户明确说"上传"，再执行 vbstrat strategy upload --id ${opts.id} --reason "<变更说明>" --dry-run`);
        });
        if (!res.ok)
            process.exit(1);
    });
    strategy
        .command('upload')
        .description('上传/更新本地改好的策略（含 meta dsl）到平台。写操作，operatorId 默认取自上下文，建议先 --dry-run')
        .requiredOption('--id <id>', '显示策略 ID')
        .option('--operator <operatorId>', 'operatorId 操作人ID（不传则取上下文 operator，见 vbstrat operator）')
        .option('--reason <text>', '本次修改说明（会自动追加「AI 生成」标记写入 reason 字段）；务必如实写清改了什么')
        .option('--file <path>', '自定义策略文件路径（默认按 id 在 strategies/<bt>/<id>/ 查找）')
        .option('--dry-run', '只回显将发送的请求体，不实际上传')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数');
        if (opts.operator != null && !/^\d+$/.test(String(opts.operator))) {
            return fail(!!opts.json, '--operator 必须是数字 operatorId');
        }
        if (!opts.dryRun && !(await autoLogin(!!opts.json)))
            return;
        const res = await uploadHumanStrategyDefinition(id, {
            operatorId: opts.operator,
            dryRun: !!opts.dryRun,
            file: opts.file,
            reason: opts.reason,
        });
        out(!!opts.json, res, () => {
            const opLabel = { context: 'operator.json', arg: '本次传入', identity: '登录身份', unset: '未设置' }[res.operatorSource ?? 'unset'];
            if (res.dryRun) {
                console.log(`【dry-run】将上传策略 ${strategyIdLink(getConfig(), res.id)}（本地文件: ${res.localFile}），operatorId=${res.operatorId}（来源:${opLabel}）`);
                if (res.reason)
                    console.log(`  reason: ${res.reason}`);
                console.log('请求体（未实际上传）:');
                console.log(printIndented(res.requestBody, 2));
                if (res.consoleUrl)
                    console.log(`  策略平台: ${res.consoleUrl}`);
                return;
            }
            if (res.gateBlocked) {
                console.log(`上传被skill能力权限拦截: 策略 ${res.id}（未发请求）`);
                (res.gateReasons ?? []).forEach((r) => console.log(`  ✗ ${r}`));
                console.log('  在「探索对齐」阶段确认操作业务+ERP 账号后再上传。');
                return;
            }
            if (res.error && !res.localFile)
                return console.log(`上传失败: ${res.error}`);
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error) {
                const d = res.errorDetail;
                const kindLabel = d ? { http: 'HTTP 错误', business: '业务错误', network: '网络错误', local: '本地错误' }[d.kind] : '错误';
                console.log(`上传失败（${kindLabel}）: 策略 ${res.id}`);
                if (d?.httpStatus != null)
                    console.log(`  HTTP 状态: ${d.httpStatus}`);
                if (d?.bizCode != null)
                    console.log(`  业务码: ${d.bizCode}`);
                if (d?.message)
                    console.log(`  平台信息: ${d.message}`);
                if (d?.fieldErrors?.length) {
                    console.log('  字段校验错误:');
                    d.fieldErrors.forEach((f) => console.log(`    ✗ ${f.path}: ${f.message}`));
                }
                if (d?.hints?.length) {
                    console.log('  可能原因 / 建议:');
                    d.hints.forEach((h) => console.log(`    - ${h}`));
                }
                if (res.response !== undefined) {
                    console.log('  平台返回原文:');
                    console.log(printIndented(res.response, 4));
                }
                console.log('  （本地文件未改动，可修正后重试；--dry-run 可回显将发送的请求体）');
                return;
            }
            console.log(`上传成功: 策略 ${strategyIdLink(getConfig(), res.id)}（HTTP ${res.status}，operatorId=${res.operatorId} 来源:${opLabel}）`);
            if (res.reason)
                console.log(`  reason: ${res.reason}`);
            if (res.data?.version != null)
                console.log(`  新版本: version=${res.data.version}  patch=${res.data.patch}`);
            if (res.savedBack)
                console.log(`  已用接口返回内容覆盖本地: ${res.localFile}`);
            else
                console.log(`  ⚠ 本地未覆盖（接口返回无 data 或写回失败）: ${res.localFile}`);
            if (res.consoleUrl)
                console.log(`  策略平台: ${res.consoleUrl}`);
        });
    });
}
