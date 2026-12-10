import { getModuleDefinition } from '../../core/api/index.js';
import { out, fail, printIndented } from '../shared/utils.js';
export function registerModuleCommand(program) {
    const moduleCmd = program.command('module').description('meta 后台模块定义查询');
    moduleCmd
        .command('get')
        .description('查某模块定义（入参 moduleId 来自 graph 节点；含 type/connection/configuration）')
        .requiredOption('--id <moduleId>', 'moduleId（来自 vbstrat graph 的节点）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const id = Number(opts.id);
        if (!Number.isInteger(id) || id <= 0)
            return fail(!!opts.json, '--id 必须是正整数 moduleId');
        const res = await getModuleDefinition(id);
        out(!!opts.json, res, () => {
            if (res.error)
                return console.log(`查询失败: ${res.error}`);
            console.log(`模块 #${res.id}「${res.title ?? ''}」 type=${res.type ?? '?'}`);
            if (res.description)
                console.log(`  描述: ${res.description}`);
            if (res.connection)
                console.log(`  连接(connection): ${res.connection}`);
            if (res.schemaName)
                console.log(`  召回 schema(schemaName): ${res.schemaName}`);
            if (res.idField)
                console.log(`  主键(idField): ${res.idField}`);
            if (res.idFieldNames)
                console.log(`  id字段(idFieldNames): [${res.idFieldNames.join(', ')}]`);
            console.log(`  configuration:`);
            console.log(printIndented(res.configuration, 4));
        });
    });
}
