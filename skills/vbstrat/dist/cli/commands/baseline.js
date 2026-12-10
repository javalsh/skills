import { listBaselineDefinitions, extractScenes, formatTrafficRules, strategyIdLink, buildStrategyConsoleUrl, getConfig, } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerBaselineCommand(program) {
    const baseline = program.command('baseline').description('meta 后台基线查询');
    baseline
        .command('list')
        .description('列某 businessType 下的所有基线（含关联策略 id/version）。POST listBaselineDefinition')
        .requiredOption('--business <bt>', 'businessType，如 C_RECOMMEND')
        .option('--keyword <kw>', '按标题/描述/name 过滤（不区分大小写，子串匹配）')
        .option('--page-size <n>', '拉取条数', '500')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const res = await listBaselineDefinitions(opts.business, {
            pageSize: Number(opts.pageSize) || 500,
        });
        let items = res.items ?? [];
        if (opts.keyword) {
            const kw = String(opts.keyword).toLowerCase();
            items = items.filter((it) => it.title?.toLowerCase().includes(kw) ||
                it.description?.toLowerCase().includes(kw) ||
                it.name?.toLowerCase().includes(kw));
        }
        const cfgForJson = getConfig();
        const enriched = items.map((it) => {
            const sid = it.humanStrategyVersionId?.id;
            return {
                ...it,
                scenes: extractScenes(it.trafficList),
                trafficSummary: formatTrafficRules(it.trafficList),
                strategyConsoleUrl: sid != null ? buildStrategyConsoleUrl(cfgForJson, sid) : undefined,
            };
        });
        out(!!opts.json, { ...res, items: enriched }, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`查询失败: ${res.error}`);
            const cfg = getConfig();
            const suffix = opts.keyword ? `（关键词「${opts.keyword}」过滤后）` : '';
            console.log(`${res.businessType} 下共 ${items.length} 条基线${suffix}:\n`);
            items.forEach((it) => {
                const v = it.humanStrategyVersionId ?? {};
                const idCell = v.id != null ? strategyIdLink(cfg, v.id) : '?';
                const scenes = extractScenes(it.trafficList);
                const sceneCell = scenes.length ? scenes.join(', ') : '(无 scene 维度)';
                console.log(`「${it.title ?? ''}」`);
                console.log(`  name:   ${it.name ?? '?'}`);
                console.log(`  策略id: ${idCell}  version=${v.version ?? '?'}`);
                console.log(`  scene:  ${sceneCell}`);
                console.log(`  规则:   ${formatTrafficRules(it.trafficList)}`);
                if (it.description && it.description !== it.title)
                    console.log(`  描述:   ${it.description}`);
                console.log('');
            });
        });
    });
}
