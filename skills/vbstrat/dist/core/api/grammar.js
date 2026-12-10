/**
 * recall 语法参考（query-dsl / b 层）。移植自 scripts/lib/dsl_grammar.sh。
 * 数据来源：knowledge/query-dsl/query-dsl.md（语法表）+ knowledge/query-dsl/examples/*.yaml（demo）。
 * 注：agent 实际生成的是 meta-dsl（a 层），见 knowledge/meta-dsl/meta-dsl.md 与 knowledge/dsl-layers.md。
 */
import path from 'path';
import * as fs from 'fs';
import { getKnowledgeDir } from '../artifact-graph/paths.js';
const GRAMMAR_FILE = () => path.join(getKnowledgeDir(), 'query-dsl', 'query-dsl.md');
const EXAMPLES_DIR = () => path.join(getKnowledgeDir(), 'query-dsl', 'examples');
/** 别名归一化：hits score -> hits_score 等 */
export function normalizeName(raw) {
    const n = raw.toLowerCase().replace(/[\s-]+/g, '_').replace(/_+/g, '_');
    const map = {
        hit_score: 'hits_score', hits: 'hits_score', hitscore: 'hits_score',
        matchboolean: 'match_boolean', match_bool: 'match_boolean',
        spannear: 'span_near', spanscore: 'span_score', dismax: 'dis_max',
        ngram: 'ngram_match', ngrammatch: 'ngram_match',
        functionscore: 'function_score', conditionscore: 'condition_score',
        payloadcheck: 'payload_check', payloadscore: 'payload_score', payloadboost: 'payload_boost',
    };
    return map[n] ?? n;
}
/** 解析 query-dsl.md 里的语法表格。约定：原子语法表 4 列、复合语法表 3 列。 */
export function parseGrammarTable() {
    const file = GRAMMAR_FILE();
    if (!fs.existsSync(file))
        return [];
    const lines = fs.readFileSync(file, 'utf8').split('\n');
    const rows = [];
    let category = null;
    for (const line of lines) {
        if (!line.trim().startsWith('|')) {
            // 离开表格区块，重置分类，避免把后续无关表格当语法表
            category = null;
            continue;
        }
        const cols = line.split('|').slice(1, -1).map((c) => c.trim().replace(/`/g, ''));
        if (cols.every((c) => /^[-:]*$/.test(c)))
            continue; // 分隔行
        if (cols[0] === 'DSL') {
            // 仅以 "DSL" 开头的表头才是语法表；其余表格（如 sourceName 映射）category 置 null 跳过
            category = cols.length >= 4 ? '原子语法' : '复合语法';
            continue;
        }
        if (!cols[0] || category === null)
            continue;
        if (category === '原子语法') {
            rows.push({ syntax: cols[0], category, use: cols[2], params: cols[3] });
        }
        else if (category === '复合语法') {
            rows.push({ syntax: cols[0], category, use: cols[1], params: cols[2] });
        }
    }
    return rows;
}
export function grammarList() {
    const rows = parseGrammarTable();
    return {
        atom: rows.filter((r) => r.category === '原子语法').map((r) => r.syntax),
        composite: rows.filter((r) => r.category === '复合语法').map((r) => r.syntax),
    };
}
/** 找某语法的 demo 文件（精确 + 前缀匹配） */
export function exampleFiles(syntax) {
    const dir = EXAMPLES_DIR();
    if (!fs.existsSync(dir))
        return [];
    return fs
        .readdirSync(dir)
        .filter((f) => f === `${syntax}.yaml` || f.startsWith(`${syntax}_`))
        .map((f) => path.join(dir, f));
}
export function grammarShow(rawSyntax) {
    const syntax = normalizeName(rawSyntax);
    const row = parseGrammarTable().find((r) => r.syntax === syntax);
    const files = exampleFiles(syntax);
    const example = files.length ? fs.readFileSync(files[0], 'utf8').slice(0, 6000) : undefined;
    return {
        syntax,
        category: row?.category ?? '未知分类',
        params: row?.params ?? '未收录；请在 java-s-dsl 源码确认',
        exampleFiles: files,
        example,
        note: files.length ? undefined : `未找到 ${syntax} 的 demo，建议在 java-s-dsl 项目检索`,
    };
}
