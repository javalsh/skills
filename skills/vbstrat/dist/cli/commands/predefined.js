import * as fs from 'fs';
import YAML from 'yaml';
import { listPredefinedDefinitions, listPredefinedCategories, createPredefinedDefinition, updatePredefinedDefinition, } from '../../core/api/index.js';
import { autoLogin } from '../shared/auth.js';
import { out, fail, printIndented } from '../shared/utils.js';
export function registerPredefinedCommand(program) {
    const predefined = program.command('predefined').description('预定义（可复用 query 片段）创建相关');
    predefined
        .command('list')
        .description('列某 businessType 下的所有预定义（查找/重名检测先用它）。POST listPredefinedDefinition')
        .requiredOption('--business <bt>', 'businessType，如 C_SEARCH、HOT_WORD')
        .option('--keyword <kw>', '按名称/标题过滤（不区分大小写，子串匹配）')
        .option('--page-size <n>', '拉取条数', '500')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const res = await listPredefinedDefinitions(opts.business, {
            pageSize: Number(opts.pageSize) || 500,
        });
        let items = res.items ?? [];
        if (opts.keyword) {
            const kw = String(opts.keyword).toLowerCase();
            items = items.filter((it) => it.name?.toLowerCase().includes(kw) ||
                it.title?.toLowerCase().includes(kw));
        }
        out(!!opts.json, { ...res, items }, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`查询失败: ${res.error}`);
            const suffix = opts.keyword ? `（关键词「${opts.keyword}」过滤后）` : '';
            console.log(`${res.businessType} 下共 ${items.length} 个预定义${suffix}:`);
            items.forEach((it) => console.log(`  id=${it.id ?? '?'}  categoryId=${it.categoryId ?? '?'}  ${it.name}  「${it.title ?? ''}」  v${it.version ?? '?'}`));
        });
    });
    predefined
        .command('categories')
        .description('列某 businessType 下的预定义分类（category），供选 categoryId')
        .requiredOption('--business <bt>', 'businessType，如 C_SEARCH')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const res = await listPredefinedCategories(opts.business);
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`查询失败: ${res.error}`);
            const list = res.categories ?? [];
            console.log(`${res.businessType} 下共 ${list.length} 个预定义分类:`);
            list.forEach((c) => console.log(`  id=${c.id}  ${c.name}  「${c.title ?? ''}」`));
        });
    });
    predefined
        .command('create')
        .description('创建预定义（写操作）。query 由 agent 用 grammar 生成后经 --query-file/--query 传入')
        .requiredOption('--business <bt>', 'businessType')
        .requiredOption('--category <id>', 'categoryId（先用 predefined categories 选）')
        .requiredOption('--name <name>', '预定义名称')
        .option('--title <title>', '标题（默认同 name）')
        .requiredOption('--operator <id>', 'operatorId 操作人ID')
        .option('--query-file <path>', 'query 内容文件（.json / .yaml）')
        .option('--query <json>', 'query 内容内联 JSON 字符串')
        .option('--dry-run', '只回显将发送的请求体，不实际创建')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        let query;
        if (opts.queryFile) {
            if (!fs.existsSync(opts.queryFile))
                return fail(!!opts.json, `query 文件不存在: ${opts.queryFile}`);
            const text = fs.readFileSync(opts.queryFile, 'utf8');
            try {
                query = opts.queryFile.endsWith('.json') ? JSON.parse(text) : YAML.parse(text);
            }
            catch (e) {
                return fail(!!opts.json, `query 文件解析失败: ${e?.message}`);
            }
        }
        else if (opts.query) {
            try {
                query = JSON.parse(opts.query);
            }
            catch (e) {
                return fail(!!opts.json, `--query 不是合法 JSON: ${e?.message}`);
            }
        }
        else {
            return fail(!!opts.json, '必须提供 --query-file 或 --query（预定义的 query 内容）');
        }
        if (!opts.dryRun && !(await autoLogin(!!opts.json)))
            return;
        const res = await createPredefinedDefinition({
            businessType: opts.business,
            categoryId: opts.category,
            name: opts.name,
            title: opts.title ?? opts.name,
            operatorId: opts.operator,
            query,
        }, { dryRun: !!opts.dryRun });
        out(!!opts.json, res, () => {
            if (res.dryRun) {
                console.log('【dry-run】将发送的请求体（未实际创建）:');
                console.log(JSON.stringify(res.requestBody, null, 2));
                return;
            }
            if (res.gateBlocked) {
                console.log(`创建被skill能力权限拦截: ${res.name}（未发请求）`);
                (res.gateReasons ?? []).forEach((r) => console.log(`  ✗ ${r}`));
                console.log('  在「探索对齐」阶段确认操作业务+ERP 账号后再创建。');
                return;
            }
            if (res.exists) {
                console.log(`⚠ 已存在同名预定义，未创建。businessType=${res.businessType}, categoryId=${res.categoryId}, name=${res.name}`);
                const e = res.existing ?? {};
                console.log(`  已有: id=${e.id ?? '?'}  version=${e.version ?? '?'}  title=「${e.title ?? ''}」  state=${e.state ?? '?'}`);
                if (e.query !== undefined) {
                    console.log('  已有 query:');
                    console.log(printIndented(e.query, 4));
                }
                console.log('\n请换一个名字再创建。');
                return;
            }
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`创建失败: HTTP ${res.status ?? ''} ${res.error}`);
            console.log(`创建成功: ${res.name}（businessType=${res.businessType}, categoryId=${res.categoryId}）`);
            if (res.data?.id != null)
                console.log(`  预定义ID: ${res.data.id}  version: ${res.data.version ?? '?'}`);
        });
    });
    predefined
        .command('update')
        .description('更新预定义（写操作）。先 predefined list 拿到现有对象(含 id/version)，本地改 query/title 后用 --file 传入；operatorId 自动从登录身份注入')
        .option('--file <path>', '完整预定义对象文件(.json/.yaml，须含 id)')
        .option('--operator <id>', 'operatorId（默认取自登录身份）')
        .option('--dry-run', '只回显将发送的请求体，不实际更新')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        if (!opts.file)
            return fail(!!opts.json, '必须提供 --file（含 id 的完整预定义对象，先 predefined list 拿到再本地改）');
        if (!fs.existsSync(opts.file))
            return fail(!!opts.json, `文件不存在: ${opts.file}`);
        let predefinedObj;
        try {
            const text = fs.readFileSync(opts.file, 'utf8');
            predefinedObj = opts.file.endsWith('.json') ? JSON.parse(text) : YAML.parse(text);
        }
        catch (e) {
            return fail(!!opts.json, `预定义文件解析失败: ${e?.message}`);
        }
        if (!opts.dryRun && !(await autoLogin(!!opts.json)))
            return;
        const res = await updatePredefinedDefinition(predefinedObj, {
            dryRun: !!opts.dryRun,
            operatorId: opts.operator,
        });
        out(!!opts.json, res, () => {
            if (res.dryRun) {
                console.log(`【dry-run】将发送的请求体（未实际更新；operatorId=${res.operatorId || '空'} 来源:${res.operatorSource}）:`);
                console.log(JSON.stringify(res.requestBody, null, 2));
                return;
            }
            if (res.gateBlocked) {
                console.log(`更新被skill能力权限拦截（未发请求）`);
                (res.gateReasons ?? []).forEach((r) => console.log(`  ✗ ${r}`));
                return;
            }
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`更新失败: HTTP ${res.status ?? ''} ${res.error}`);
            console.log(`更新成功: name=${res.name ?? '?'} id=${res.id ?? '?'}（operatorId=${res.operatorId}）`);
            if (res.data?.version != null)
                console.log(`  新 version: ${res.data.version}`);
        });
    });
}
