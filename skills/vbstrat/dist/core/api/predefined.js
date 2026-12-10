/**
 * meta 后台 - 预定义查询。
 * getPredefinedDefinition: POST {metaServer}/predefinedDefinition/getPredefinedDefinition
 *   body {"businessType","categoryId","name"}，无需鉴权。返回 {code,data}，拆 data。
 * metaEndpoints.predefinedGet 为空时返回 TODO。
 */
import { getConfig, buildMetaUrl, httpPostJson } from './client.js';
import { checkWriteGate } from './identity.js';
import { getOperatorId } from './operator.js';
/**
 * 查询单个预定义详情（不落盘，仅返回）。
 */
export async function getPredefinedDefinition(businessType, categoryId, name, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.predefinedGet;
    const base = { businessType, categoryId, name };
    if (!endpoint) {
        return {
            ...base,
            available: false,
            todo: '查询预定义接口未接入。请在 config.json 的 metaEndpoints.predefinedGet 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    // categoryId 接口要求字符串
    const res = await httpPostJson(url, { businessType, categoryId: String(categoryId), name }, cfg);
    if (!res.ok) {
        return { ...base, available: true, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    }
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return {
            ...base,
            available: true,
            url,
            status: res.status,
            error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}`,
        };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    return { ...base, available: true, url, status: res.status, data };
}
/**
 * 按指定版本查询预定义历史内容（不落盘，仅返回）。
 * 接口精确按 version 返回该版本。越界/不存在版本返回 code=562、data=null，
 * 此时置 notFound=true（非报错），供版本差异审计按“无此版本”处理。
 */
export async function getPredefinedHistory(businessType, categoryId, name, version, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.predefinedHistory;
    const base = { businessType, categoryId, name, version };
    if (!endpoint) {
        return {
            ...base,
            available: false,
            todo: '查询预定义历史接口未接入。请在 config.json 的 metaEndpoints.predefinedHistory 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType, categoryId: String(categoryId), name, version }, cfg);
    if (!res.ok) {
        return { ...base, available: true, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    }
    const body = res.json ?? res.text;
    const code = body && typeof body === 'object' && 'code' in body ? body.code : undefined;
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    // code=562：该版本历史不存在；data 为空同样视为无此版本
    if (code === 562 || data == null) {
        return { ...base, available: true, url, status: res.status, notFound: true };
    }
    if (code !== undefined && code !== 200) {
        return {
            ...base,
            available: true,
            url,
            status: res.status,
            error: `业务错误 code=${code}${body.message ? ` ${body.message}` : ''}`,
        };
    }
    return { ...base, available: true, url, status: res.status, data };
}
/**
 * 更新预定义（写操作）。
 * - 入参 `predefined` 是要更新的整个预定义对象（须含 id；通常含 version/businessType/categoryId/name/title/query），
 *   一般先 `listPredefinedDefinitions` 或 `getPredefinedDefinition` 拿到现有对象，本地改 query/title 后传入。
 * - **operatorId 强制注入**：默认从登录身份（login 后生成）解析，也可 opts.operatorId 覆盖；
 *   字符串形态，放 spread 之后覆盖对象里可能存在的旧值——缺它接口会报错。
 * metaEndpoints.predefinedUpdate 为空时返回 TODO；dryRun=true 时只回显请求体不调接口。
 */
export async function updatePredefinedDefinition(predefined, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const base = {
        businessType: predefined?.businessType,
        categoryId: predefined?.categoryId,
        name: predefined?.name,
        id: predefined?.id,
    };
    // id 必须有——更新要定位到具体预定义
    if (predefined?.id == null || String(predefined.id).trim() === '') {
        return { ...base, available: true, error: '更新预定义要求对象里含 id（先 list/get 拿到现有预定义再改）。' };
    }
    // operatorId：显式传入 → 用之；否则从登录身份解析（login 后生成）
    let operatorId;
    let operatorSource;
    if (opts.operatorId != null && String(opts.operatorId).trim() !== '') {
        operatorId = String(opts.operatorId);
        operatorSource = 'arg';
    }
    else {
        const ctx = getOperatorId(cwd);
        operatorId = ctx.operatorId;
        operatorSource = ctx.source;
    }
    // 请求体：整个预定义对象 + 【强制】注入字符串 operatorId（覆盖旧值）
    const requestBody = { ...predefined, operatorId };
    if (opts.dryRun) {
        return { ...base, available: true, dryRun: true, requestBody, operatorId, operatorSource };
    }
    // 写门槛（dry-run 已豁免）：未确认 ERP 或缺真实凭据（含 operatorId）时拒绝，不发请求。
    const gate = checkWriteGate({ cwd });
    if (!gate.allowed) {
        return { ...base, available: true, requestBody, operatorId, operatorSource, gateBlocked: true, gateReasons: gate.reasons };
    }
    const endpoint = cfg.metaEndpoints?.predefinedUpdate;
    if (!endpoint) {
        return {
            ...base,
            available: false,
            todo: '更新预定义接口未接入。请在 config.json 的 metaEndpoints.predefinedUpdate 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, requestBody, cfg);
    if (!res.ok)
        return { ...base, available: true, url, status: res.status, requestBody, operatorId, operatorSource, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { ...base, available: true, url, status: res.status, requestBody, operatorId, operatorSource, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    return { ...base, available: true, url, status: res.status, operatorId, operatorSource, data };
}
/**
 * 列某 businessType 下的所有预定义（查找/重名检测优先用它）。
 * metaEndpoints.predefinedList 为空时返回 TODO。
 */
export async function listPredefinedDefinitions(businessType, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.predefinedList;
    if (!endpoint) {
        return {
            businessType,
            available: false,
            todo: '列预定义接口未接入。请在 config.json 的 metaEndpoints.predefinedList 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType, page: { pageNo: 1, pageSize: opts.pageSize ?? 500 } }, cfg);
    if (!res.ok)
        return { businessType, available: true, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { businessType, available: true, url, status: res.status, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const items = Array.isArray(data)
        ? data
        : Array.isArray(data?.items)
            ? data.items
            : [];
    return { businessType, available: true, url, status: res.status, items };
}
/**
 * 列某 businessType 下的预定义分类（category），供用户选 categoryId。
 * metaEndpoints.predefinedCategoryList 为空时返回 TODO。
 */
export async function listPredefinedCategories(businessType, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.predefinedCategoryList;
    if (!endpoint) {
        return {
            businessType,
            available: false,
            todo: '查询预定义分类接口未接入。请在 config.json 的 metaEndpoints.predefinedCategoryList 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType, page: { pageNo: 1, pageSize: opts.pageSize ?? 500 } }, cfg);
    if (!res.ok)
        return { businessType, available: true, url, status: res.status, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { businessType, available: true, url, status: res.status, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    const items = Array.isArray(data)
        ? data
        : Array.isArray(data?.items)
            ? data.items
            : [];
    return { businessType, available: true, url, status: res.status, categories: items };
}
/**
 * 创建预定义（写操作）。query 由调用方（agent 用 grammar 生成）给出。
 * metaEndpoints.predefinedCreate 为空时返回 TODO；dryRun=true 时只回显请求体不调接口。
 */
export async function createPredefinedDefinition(input, opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const { businessType, categoryId, name, title, operatorId, query } = input;
    const base = { businessType, categoryId, name };
    // 接口要求 categoryId / operatorId 为字符串
    const requestBody = {
        businessType,
        categoryId: String(categoryId),
        name,
        title,
        operatorId: String(operatorId),
        query,
    };
    if (opts.dryRun) {
        return { ...base, available: true, dryRun: true, requestBody };
    }
    // 写门槛（dry-run 已豁免）：未确认 ERP 或缺真实凭据时拒绝。
    const gate = checkWriteGate({ cwd });
    if (!gate.allowed) {
        return { ...base, available: true, requestBody, gateBlocked: true, gateReasons: gate.reasons };
    }
    // 重名检测：创建前先查同 businessType+categoryId+name 是否已存在，存在则不创建
    const existing = await getPredefinedDefinition(businessType, categoryId, name, { cwd, cfg });
    if (existing.available && !existing.error && existing.data != null) {
        return { ...base, available: true, exists: true, existing: existing.data, requestBody };
    }
    const endpoint = cfg.metaEndpoints?.predefinedCreate;
    if (!endpoint) {
        return {
            ...base,
            available: false,
            todo: '创建预定义接口未接入。请在 config.json 的 metaEndpoints.predefinedCreate 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, requestBody, cfg);
    if (!res.ok)
        return { ...base, available: true, url, status: res.status, requestBody, error: res.error ?? `HTTP ${res.status}` };
    const body = res.json ?? res.text;
    if (body && typeof body === 'object' && 'code' in body && body.code !== 200) {
        return { ...base, available: true, url, status: res.status, requestBody, error: `业务错误 code=${body.code}${body.message ? ` ${body.message}` : ''}` };
    }
    const data = body && typeof body === 'object' && 'data' in body ? body.data : body;
    return { ...base, available: true, url, status: res.status, data };
}
