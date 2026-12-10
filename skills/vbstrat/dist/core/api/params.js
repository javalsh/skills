/**
 * $request / $qu 参数解析。
 *
 * 召回 meta-dsl 里上下文取值有两种前缀：
 *   - $request.<字段...>        来自 *ClientRequest（按 businessType 映射类名）
 *   - $qu.<varId>.<字段...>     来自 qu 变量；varId 的 outputTypeId 指向某个上下文类型
 *
 * 两个 meta 接口（POST {page:{pageNo,pageSize}}，返回 {code,data:{items|list}}）：
 *   1. quDefinitionList  /quDefinition/listQuDefinition   —— qu 变量定义，含 id + outputTypeId
 *   2. typeList          /typeDefinition/listTypeDefinition —— 上下文类型定义，含 fields
 *
 * 解析流程：
 *   $request.a.b  → 用 businessType 找 *ClientRequest 类型 → 按字段 a→b 逐层下钻
 *   $qu.V.a.b     → 接口1 找 varId=V 的 outputTypeId → 接口2 按数字 id 找根类型 → 字段 a→b 下钻
 * 字段下钻：字段含 extraClassName 时按 className 找下一层类型继续；叶子后仍有路径则报错。
 *
 * 定义量小、变动少：首次拉取缓存到 vbstrat/context/{qu-definitions,type-definitions}.json，
 * 之后默认读本地（--refresh 强制重拉）。接口未接入时如实返回 todo。
 */
import path from 'path';
import * as fs from 'fs';
import { getConfig, buildMetaUrl, httpPostJson } from './client.js';
import { getWorkspaceRoot } from '../artifact-graph/paths.js';
function contextDir(cwd) {
    return path.join(getWorkspaceRoot(cwd), 'context');
}
/** 从 meta list 接口返回里取 items 数组（兼容 items / list / data 直接是数组） */
function extractItems(data) {
    if (Array.isArray(data))
        return data;
    if (data && typeof data === 'object') {
        if (Array.isArray(data.items))
            return data.items;
        if (Array.isArray(data.list))
            return data.list;
    }
    return [];
}
/**
 * 读取某个 meta list 定义：默认读本地缓存，缺失或 refresh 时调接口并落盘。
 * @param endpointKey metaEndpoints 里的键
 * @param cacheFile 缓存文件名（context 目录下）
 * @param pageSize 拉取分页大小
 */
async function loadMetaList(endpointKey, cacheFile, pageSize, opts) {
    const { cwd, cfg, refresh } = opts;
    const cachePath = path.join(contextDir(cwd), cacheFile);
    if (!refresh && fs.existsSync(cachePath)) {
        try {
            const items = JSON.parse(fs.readFileSync(cachePath, 'utf8'));
            return { available: true, source: 'local', items };
        }
        catch {
            /* 缓存损坏则远程重拉 */
        }
    }
    const endpoint = cfg.metaEndpoints?.[endpointKey];
    if (!endpoint) {
        return {
            available: false,
            todo: `${endpointKey} 接口未接入。请在 config.json 的 metaEndpoints.${endpointKey} 填写后启用。`,
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { page: { pageNo: 1, pageSize } }, cfg);
    if (!res.ok)
        return { available: true, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { available: true, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const items = extractItems(data);
    fs.mkdirSync(contextDir(cwd), { recursive: true });
    fs.writeFileSync(cachePath, JSON.stringify(items, null, 2) + '\n', 'utf8');
    return { available: true, source: 'remote', items };
}
// pageSize 取足够大的一页，全量拉回：qu/type 定义总量都在几百级，接口无真分页需求。
// 之前写死 300/400 会截断（后台 type 已 438 条 > 400，导致大 id 类型缺失、字段结构烘焙不出）。
export const loadQuDefinitions = (opts) => loadMetaList('quDefinitionList', 'qu-definitions.json', 5000, opts);
export const loadTypeDefinitions = (opts) => loadMetaList('typeList', 'type-definitions.json', 5000, opts);
export const loadBusinessDefinitions = (opts) => loadMetaList('businessDefinitionList', 'business-definitions.json', 5000, opts);
/** 解析表达式前缀与分段。返回 null 表示既不是 $request 也不是 $qu */
function parseExpr(expr) {
    const e = expr.trim().replace(/^\$/, '');
    if (e.startsWith('request.') || e === 'request') {
        return { kind: 'request', segments: e === 'request' ? [] : e.slice('request.'.length).split('.').filter(Boolean) };
    }
    if (e.startsWith('qu.') || e === 'qu') {
        return { kind: 'qu', segments: e === 'qu' ? [] : e.slice('qu.'.length).split('.').filter(Boolean) };
    }
    return null;
}
/** 在类型索引里按字段路径逐层下钻 */
function walkFields(rootType, segments, byClassName) {
    const steps = [];
    let current = rootType;
    let lastField;
    for (const seg of segments) {
        if (!current) {
            steps.push({ segment: seg, error: '上一层类型定义缺失，无法继续下钻' });
            break;
        }
        const field = current.fields?.find((f) => f.id === seg);
        if (!field) {
            steps.push({ segment: seg, error: `类型「${current.className ?? current.title ?? current.id}」中无字段 ${seg}` });
            break;
        }
        const nextClassName = field.extraClassName || undefined;
        steps.push({ segment: seg, field, nextClassName });
        lastField = field;
        current = nextClassName ? byClassName.get(nextClassName) : undefined;
    }
    return { steps, resolved: lastField };
}
/**
 * 解析一个 $request / $qu 表达式到其字段定义。
 * @param expr 形如 "$request.a.b" 或 "$qu.searchKeywordIntentForC.bm25IntentStruct"
 * @param opts.businessType $request 必填；$qu 可不填
 */
export async function resolveRequestParam(expr, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = getConfig(cwd);
    const parsed = parseExpr(expr);
    if (!parsed) {
        return { expr, kind: 'unknown', available: true, error: '表达式需以 $request. 或 $qu. 开头' };
    }
    // helper：加载类型定义并建索引（两个分支按需调用，$qu 找到变量后才用）
    async function loadTypeIndex() {
        const typeRes = await loadTypeDefinitions({ cwd, cfg, refresh: opts.refresh });
        if (typeRes.todo)
            return { ok: false, todo: typeRes.todo };
        if (typeRes.error)
            return { ok: false, error: typeRes.error };
        const types = typeRes.items ?? [];
        const byId = new Map(types.map((t) => [t.id, t]));
        const byClassName = new Map();
        for (const t of types)
            if (t.className)
                byClassName.set(t.className, t);
        return { ok: true, source: typeRes.source, byId, byClassName };
    }
    if (parsed.kind === 'request') {
        const bt = opts.businessType;
        if (!bt)
            return { expr, kind: 'request', available: true, error: '$request 解析需要 --business <businessType>' };
        const ti = await loadTypeIndex();
        if (!ti.ok)
            return { expr, kind: 'request', businessType: bt, available: !ti.todo, todo: ti.todo, error: ti.error };
        // 解析 ClientRequest 根类型：
        //  ① 优先 config.requestClientByBusiness 手工覆盖（如需固定某业务用特定类）；
        //  ② 否则动态查 businessDefinition：businessType → requestTypeId → typeList 里 id 匹配 → className。
        //     覆盖全部 businessType，无需手配。
        let rootType;
        const overrideClass = cfg.requestClientByBusiness?.[bt];
        if (overrideClass) {
            rootType = ti.byClassName.get(overrideClass);
            if (!rootType) {
                return { expr, kind: 'request', businessType: bt, available: true, source: ti.source, error: `config.requestClientByBusiness 指定的 ${overrideClass} 在类型定义里未找到` };
            }
        }
        else {
            const bizRes = await loadBusinessDefinitions({ cwd, cfg, refresh: opts.refresh });
            if (bizRes.todo)
                return { expr, kind: 'request', businessType: bt, available: false, todo: bizRes.todo };
            if (bizRes.error)
                return { expr, kind: 'request', businessType: bt, available: true, error: bizRes.error };
            const bizDef = (bizRes.items ?? []).find((b) => b.businessType === bt);
            if (!bizDef) {
                return { expr, kind: 'request', businessType: bt, available: true, source: bizRes.source, error: `业务定义里未找到 businessType=${bt}（listBusinessDefinition 共 ${(bizRes.items ?? []).length} 条）` };
            }
            if (bizDef.requestTypeId == null) {
                return { expr, kind: 'request', businessType: bt, available: true, error: `业务 ${bt} 无 requestTypeId，无法定位 ClientRequest 类型` };
            }
            rootType = ti.byId.get(bizDef.requestTypeId);
            if (!rootType) {
                return { expr, kind: 'request', businessType: bt, available: true, source: ti.source, error: `类型定义里未找到 id=${bizDef.requestTypeId}（${bt} 的 requestTypeId）` };
            }
        }
        const { steps, resolved } = walkFields(rootType, parsed.segments, ti.byClassName);
        return {
            expr,
            kind: 'request',
            businessType: bt,
            available: true,
            source: ti.source,
            rootType: { id: rootType.id, className: rootType.className, title: rootType.title },
            steps,
            resolved: parsed.segments.length === 0 ? { isRoot: true, type: rootType } : resolved,
        };
    }
    // $qu：① 先查 qu 变量定义；找不到立即停止，不加载类型大表
    const quRes = await loadQuDefinitions({ cwd, cfg, refresh: opts.refresh });
    if (quRes.todo)
        return { expr, kind: 'qu', available: false, todo: quRes.todo };
    if (quRes.error)
        return { expr, kind: 'qu', available: true, error: quRes.error };
    const quDefs = quRes.items ?? [];
    const [varId, ...fieldSegs] = parsed.segments;
    if (!varId)
        return { expr, kind: 'qu', available: true, error: '$qu 后需跟变量ID，如 $qu.searchKeywordIntentForC' };
    const quVar = quDefs.find((q) => q.id === varId);
    if (!quVar) {
        return {
            expr,
            kind: 'qu',
            available: true,
            source: quRes.source,
            error: `qu 变量定义里未找到 ${varId}（quDefinition 共 ${quDefs.length} 条），停止解析`,
            // meta 未命中 = 真·全新变量。转写侧：跑 qu reuse 找可复用的已有 @QuService，再决定复用/新建。
            missHint: `变量 ${varId} 在 meta 未登记（真·全新变量）。若确需新增：先 vbstrat qu reuse --need '<需求>' 找可复用候选，再 vbstrat qu locate 定位 expression-qu 仓库开发。`,
        };
    }
    if (quVar.outputTypeId == null) {
        return { expr, kind: 'qu', available: true, quVariable: quVar, error: `qu 变量 ${varId} 无 outputTypeId，无法定位上下文类型` };
    }
    // ② 找到变量后，再加载类型定义，按 id=outputTypeId 定位根类型
    const ti = await loadTypeIndex();
    if (!ti.ok)
        return { expr, kind: 'qu', available: !ti.todo, quVariable: quVar, todo: ti.todo, error: ti.error };
    const rootType = ti.byId.get(quVar.outputTypeId);
    if (!rootType) {
        return { expr, kind: 'qu', available: true, quVariable: quVar, error: `类型定义里未找到 id=${quVar.outputTypeId}（outputTypeId）` };
    }
    const { steps, resolved } = walkFields(rootType, fieldSegs, ti.byClassName);
    return {
        expr,
        kind: 'qu',
        available: true,
        source: ti.source,
        quVariable: quVar,
        rootType: { id: rootType.id, className: rootType.className, title: rootType.title },
        steps,
        resolved: fieldSegs.length === 0 ? { isRoot: true, type: rootType } : resolved,
    };
}
