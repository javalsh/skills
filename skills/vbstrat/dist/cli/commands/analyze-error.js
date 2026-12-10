import * as fs from 'fs';
import { analyzeResponse, renderDiagnoses } from '../../core/analysis/error-analyzer.js';
import { out, fail } from '../shared/utils.js';
export function registerAnalyzeErrorCommand(program) {
    program
        .command('analyze-error')
        .description('分析已保存的 actuator 响应里的召回报错（如 query string missing），回溯到出问题的 dsl')
        .requiredOption('--file <path>', 'actuator 响应 JSON 文件')
        .option('--json', '结构化输出')
        .action((opts) => {
        if (!fs.existsSync(opts.file))
            return fail(!!opts.json, `文件不存在: ${opts.file}`);
        let response;
        try {
            response = JSON.parse(fs.readFileSync(opts.file, 'utf8'));
        }
        catch (e) {
            return fail(!!opts.json, `响应文件解析失败: ${e?.message}`);
        }
        const diagnoses = analyzeResponse(response);
        out(!!opts.json, { diagnoses }, () => {
            if (!diagnoses.length) {
                console.log('未发现召回报错，或无可分析的 exceptions。');
                return;
            }
            console.log(renderDiagnoses(diagnoses));
        });
    });
}
