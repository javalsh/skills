import { analyzeQuReuse, locateQuDevRepo, searchQuFields } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerQuCommand(program) {
    const qu = program
        .command('qu')
        .description('开发全新 $qu 上下文变量（写侧）。仅当 params 查 meta 未命中该变量时才需要');
    qu
        .command('reuse')
        .description('给新变量需求找可复用的已有 @QuService（读烘焙知识，按 outputType/语义相似给候选 + 软建议）')
        .requiredOption('--need <text>', '新变量需求描述')
        .option('--output-type <id>', '期望输出类型 id')
        .option('--scene <scene>', '业务 scene')
        .option('--var <varId>', '若已知想用的 varId，先查它在不在')
        .option('--top <n>', '返回候选数（默认 8）')
        .option('--json', '结构化输出')
        .action((opts) => {
        const res = analyzeQuReuse(opts.need, {
            outputType: opts.outputType != null ? Number(opts.outputType) : undefined,
            scene: opts.scene,
            varId: opts.var,
            top: opts.top != null ? Number(opts.top) : undefined,
        });
        out(!!opts.json, res, () => {
            if (res.error)
                return console.log(`失败: ${res.error}`);
            console.log(`需求: ${res.need}`);
            if (res.existing)
                console.log(`\n⚠ ${res.existing.hint}`);
            if (res.candidates.length) {
                console.log(`\n复用候选（相似度降序）：`);
                res.candidates.forEach((c, i) => {
                    const tag = c.reusable ? '✎可复用' : '存量(不改)';
                    console.log(`  ${i + 1}. ${c.varId}「${c.title ?? ''}」  ${c.score}  [${c.repo}/${tag}]`);
                    console.log(`     outputType=${c.outputType} ${c.outputBOClass ?? ''}${c.scenes?.length ? ` scenes=${c.scenes.join(',')}` : ''}`);
                    if (c.reasons.length)
                        console.log(`     ${c.reasons.join(' · ')}`);
                    if (c.file)
                        console.log(`     ${c.file}`);
                });
            }
            else {
                console.log(`\n无相似候选。`);
            }
            console.log(`\n建议: ${res.recommendation}`);
        });
    });
    qu
        .command('locate')
        .description('定位本地 java-s-expression 仓库（新变量落这，新特征一律只加 expression-qu）')
        .option('--json', '结构化输出')
        .action((opts) => {
        const res = locateQuDevRepo();
        out(!!opts.json, res, () => {
            if (res.error)
                return console.log(`失败: ${res.error}`);
            console.log(`remote: ${res.remote ?? '(未配置)'}`);
            console.log(`moduleDir: ${res.moduleDir ?? '(未配置)'}`);
            if (res.localPath) {
                console.log(`本地仓库: ${res.localPath}  (来源: ${res.source})`);
                if (res.moduleAbsPath)
                    console.log(`模块目录: ${res.moduleAbsPath}`);
            }
            else {
                console.log(`本地仓库: 未定位到`);
            }
            console.log(`\n${res.hint}`);
        });
    });
    qu
        .command('field')
        .description('反查字段属于哪个 $qu 变量（扫烘焙知识 outputFields，字段 id/title 子串匹配）')
        .requiredOption('--keyword <kw>', '字段关键词')
        .option('--repo <repo>', '只看某仓库')
        .option('--scene <scene>', '只看适用某 scene 的变量')
        .option('--implemented', '只看代码有实现的变量')
        .option('--json', '结构化输出')
        .action((opts) => {
        const res = searchQuFields(opts.keyword, {
            repo: opts.repo,
            scene: opts.scene,
            implementedOnly: !!opts.implemented,
        });
        out(!!opts.json, res, () => {
            if (res.error)
                return console.log(`失败: ${res.error}`);
            if (res.varCount === 0) {
                console.log(`关键词「${res.keyword}」在烘焙知识中未命中任何字段。`);
                return;
            }
            console.log(`关键词「${res.keyword}」命中 ${res.varCount} 个变量 / ${res.fieldCount} 个字段（按命中字段数降序）：\n`);
            for (const m of res.matches) {
                const tag = m.implemented ? (m.repo === 'java-s-expression' ? '[expression-qu]' : '[java-s-qu]') : '[孤儿/别处]';
                const scenes = m.scenes?.length ? `  scenes=${m.scenes.join(',')}` : '';
                console.log(`  $qu.${m.varId}「${m.title ?? ''}」${tag}${scenes}`);
                for (const f of m.fields) {
                    const where = f.matchedOn === 'both' ? 'id+title' : f.matchedOn;
                    console.log(`    · ${f.id} : ${f.type}${f.title ? `「${f.title}」` : ''}  (命中${where})`);
                }
            }
        });
    });
}
