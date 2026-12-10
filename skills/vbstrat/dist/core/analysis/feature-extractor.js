/**
 * 特征提取器 —— 通过 getExpressionVariables 接口提取 QU / Solr / FS 特征
 *
 * 三类特征的定义：
 * - QU 特征：$qu.xxx 引用，来自接口返回的 $qu. 前缀变量
 * - Solr 特征：索引字段名，来自接口返回的 $recall. 前缀变量（含 : 取冒号后字段名）
 * - FS 特征（暂不实现）：来自 ranking groovy adjuster 的 v.get() 调用
 *
 * 接口：POST {metaServer}/humanStrategyDefinition/getExpressionVariables  { "id": <策略ID> }
 * 增强：Solr 特征可调用 schema API 补全字段类型、标题、描述；
 *       QU 特征可从 knowledge/qu-var-knowledge.json 补全标题、描述、输出类型
 */
import * as fs from 'fs';
import * as path from 'path';
function loadQuKnowledge(projectRoot) {
    const quPath = path.join(projectRoot, 'knowledge', 'qu-var-knowledge.json');
    if (!fs.existsSync(quPath))
        return new Map();
    try {
        const data = JSON.parse(fs.readFileSync(quPath, 'utf8'));
        const map = new Map();
        for (const v of data.variables || []) {
            map.set(v.varId, {
                title: v.title || '',
                description: v.description || '',
                outputType: v.outputType ?? null,
                outputBOClass: v.outputBOClass || '',
            });
        }
        return map;
    }
    catch {
        return new Map();
    }
}
// ─── Solr Schema 字段元数据 ───
export function buildSolrFieldMap(schemaResponses) {
    const map = new Map();
    for (const fields of schemaResponses) {
        if (!Array.isArray(fields))
            continue;
        for (const f of fields) {
            if (!f.field)
                continue;
            if (!map.has(f.field)) {
                map.set(f.field, {
                    field: f.field,
                    type: f.type || '',
                    title: f.title || '',
                    description: f.description || '',
                    query: f.query || [],
                });
            }
        }
    }
    return map;
}
// ─── 解析 ───
/**
 * 解析 $recall.xxx 条目，提取 Solr 字段名
 *
 * 规则：
 *   - 含 `:` → 取冒号后的部分（如 $recall.jdCreateStaffId:JD_CREATE_STAFF_ID → JD_CREATE_STAFF_ID）
 *   - 无 `:` 且含下划线 → 变量名本身即 Solr 字段（如 $recall.JD_ATS_HUMAN_RESOURCE_FLAG）
 *   - 无 `:` 且无下划线 → 跳过（如 $recall.ID、$recall.score，是变量引用非字段名）
 */
function parseRecallField(entry) {
    const varPart = entry.slice('$recall.'.length);
    if (varPart.includes(':')) {
        return varPart.split(':').pop();
    }
    if (varPart.includes('_'))
        return varPart;
    return null;
}
/** 从 $qu. 全路径提取顶层 varId（$qu.resume.age → resume） */
function extractQuVarId(entry) {
    const inner = entry.slice('$qu.'.length);
    return inner.split('.')[0];
}
// ─── 主提取函数 ───
export function extractFeatures(variableNames, solrFieldMap = new Map(), projectRoot) {
    const root = projectRoot || process.cwd();
    const quKnowledge = loadQuKnowledge(root);
    // ── QU 特征：按顶层 varId 去重 ──
    const quSeenVarIds = new Set();
    const quFeatures = [];
    for (const v of variableNames) {
        if (!v.startsWith('$qu.'))
            continue;
        const varId = extractQuVarId(v);
        if (quSeenVarIds.has(varId))
            continue;
        quSeenVarIds.add(varId);
        const k = quKnowledge.get(varId);
        quFeatures.push({
            path: varId,
            fullPath: v,
            title: k?.title || '',
            description: k?.description || '',
            outputType: k?.outputType != null ? `${k.outputType}` : '',
            outputBOClass: k?.outputBOClass || '',
        });
    }
    // ── Solr 特征：从 $recall. 中解析字段名，去重 ──
    const solrSeenFields = new Set();
    const solrFeatures = [];
    for (const v of variableNames) {
        if (!v.startsWith('$recall.'))
            continue;
        const field = parseRecallField(v);
        if (!field || solrSeenFields.has(field))
            continue;
        solrSeenFields.add(field);
        const meta = solrFieldMap.get(field);
        solrFeatures.push({
            field,
            type: meta?.type || '',
            title: meta?.title || '',
            description: meta?.description || '',
            query: meta?.query || [],
        });
    }
    solrFeatures.sort((a, b) => a.field.localeCompare(b.field));
    return {
        quFeatures,
        solrFeatures,
        fsFeatures: [{ name: '（暂不支持）', note: '需分析 ranking groovy adjuster v.get() + QU Java 源码映射' }],
    };
}
// ─── HTML 格式化 ───
function escapeHtml(s) {
    return String(s || '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
export function formatFeatureReport(report) {
    const quTableHtml = report.quFeatures.length === 0
        ? '<p style="color:#888;">本策略未引用 QU 特征</p>'
        : `<table>
        <tr><th>#</th><th>QU 变量</th><th>标题</th><th>输出类型</th><th>引用路径</th></tr>
        ${report.quFeatures.map((f, i) => `
        <tr>
          <td>${i + 1}</td>
          <td><code>$qu.${f.path}</code></td>
          <td>${escapeHtml(f.title) || '<span style="color:#999;">-</span>'}</td>
          <td style="font-size:12px;color:#666;">${escapeHtml(f.outputBOClass ? f.outputBOClass.split('.').pop() : f.outputType) || '-'}</td>
          <td style="font-size:12px;color:#666;"><code>${escapeHtml(f.fullPath)}</code></td>
        </tr>`).join('')}
      </table>`;
    const solrTableHtml = report.solrFeatures.length === 0
        ? '<p style="color:#888;">未检测到 Solr 字段</p>'
        : `<table>
        <tr><th>#</th><th>索引字段名</th><th>类型</th><th>描述</th></tr>
        ${report.solrFeatures.map((f, i) => `
        <tr>
          <td>${i + 1}</td>
          <td><code>${f.field}</code></td>
          <td style="font-size:12px;">${escapeHtml(f.type) || '<span style="color:#999;">-</span>'}</td>
          <td style="font-size:12px;">${escapeHtml(f.title) || escapeHtml(f.description) || '<span style="color:#999;">-</span>'}</td>
        </tr>`).join('')}
      </table>`;
    const fsTableHtml = `<table>
      <tr><th>#</th><th>FS 特征</th><th>说明</th></tr>
      ${report.fsFeatures.map((f, i) => `
      <tr>
        <td>${i + 1}</td>
        <td><code>${f.name}</code></td>
        <td style="color:#888;">${f.note}</td>
      </tr>`).join('')}
    </table>`;
    return {
        quTableHtml, solrTableHtml, fsTableHtml,
        quCount: report.quFeatures.length,
        solrCount: report.solrFeatures.length,
    };
}
