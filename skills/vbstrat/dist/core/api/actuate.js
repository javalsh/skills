/**
 * 调用策略（actuator）。两种调用端点：
 * 1) 不指定策略：POST {域名}/test/actuate
 * 2) 指定策略  ：POST {域名}/test/actuateByStrategyId，请求体中【必须】含非空 strategyId。
 *
 * 域名由 businessType 经 config.actuatorDomainByBusiness 映射；端点路径取自 config.actuatorEndpoints。
 * actuator 域是 *.zpidc.com，与 gatewayServerPre(*.zhaopin.com) 不同域，发请求不带登录鉴权头。
 *
 * 请求体结构（嵌套）：
 *   { businessType, strategyId?, request: {...}, debuggerOptions: {...} }
 * 自动注入（用户无需手填）：
 *   - request.requestId  ：缺失时随机生成 32 位 hex
 *   - request.testplatform：强制 = 1
 *   - debuggerOptions    ：缺失时补默认模板
 * businessType / strategyId 优先从请求体解析，CLI 入参可覆盖。
 *
 * 场景 2（刚改完策略要测）：先 parseStrategy(整策略 json) 拿 machineStrategyId，
 * 再把它当 strategyId 执行本调用。见 parseStrategy()。
 */
import * as fs from 'fs';
import * as path from 'path';
import * as crypto from 'crypto';
import YAML from 'yaml';
import { getConfig, buildMetaUrl, httpPostJson } from './client.js';
import { getStrategiesRoot, getResponseDir } from '../artifact-graph/paths.js';
import { businessTypeDir, findStrategyDirById, getHumanStrategyDefinition, } from './strategy.js';
/**
 * 两种 id 形态判别（强制区分，actuator 接口要的是机器策略 id 不是显示策略 id）：
 * - **策略 ID（humanStrategy id / 补丁 id）**：纯数字（如 7508）。必须先 parseStrategy 编译。
 * - **机器策略 ID（machineStrategyId）**：UUID 或 32 位 hex（如 d49778704ea94fc59ff069df44293128）。actuator strategyId 参数要的就是它。
 */
export function isMachineStrategyId(s) {
    if (typeof s !== 'string')
        return false;
    return /^[a-f0-9]{32}$/i.test(s) || /^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/i.test(s);
}
/** 纯数字判别（用于识别用户误传显示策略 id 给 --strategy-id 的情况） */
export function isHumanStrategyId(s) {
    if (typeof s !== 'string' && typeof s !== 'number')
        return false;
    return /^\d+$/.test(String(s));
}
/** debuggerOptions 默认模板（用户没给时自动补上） */
const DEFAULT_DEBUGGER_OPTIONS = {
    enabled: true,
    captionEnabled: true,
    nodeOptions: [
        {
            enabled: true,
            trackingEnabled: true,
            nodeType: 'RECALL',
            options: { outputDsl: false, outputOriginalRequest: true },
        },
    ],
};
/** 随机 32 位 hex requestId（无连字符，与平台示例一致） */
function genRequestId() {
    return crypto.randomUUID().replace(/-/g, '');
}
/**
 * 生成响应保存的子目录名和文件名。
 *
 * 目录结构：vbstrat/response/<businessType>/<sid8>_<YYYYMMDD>/
 *   - 同一个 strategyId 在同一天 pre/prod 两次调用的响应落到同一个文件夹，便于对比。
 *   - strategyId 优先用请求体里的；没有时由调用方传入响应命中的策略 id（data.strategy.baseInfo.id）。
 *
 * 文件名：<env>_<HHmmss>.json
 *   - env=pre|prod，时间戳区分同天多次调用。
 *   - timeTag 可外部传入：同时请求 pre+prod（--env both）时两文件共用同一后缀，
 *     只靠前缀 pre/prod 区分（如 pre_103524.json / prod_103524.json）。
 *
 * 无 strategyId 时 sid 用 'nosid'。
 */
export function makeResponseFilename(env, strategyId, timeTag) {
    const now = new Date();
    const pad = (n, len = 2) => String(n).padStart(len, '0');
    const date = `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}`;
    const time = timeTag || makeResponseTimeTag();
    const sid = strategyId ? strategyId.replace(/-/g, '').slice(0, 8) : 'nosid';
    return {
        subdir: `${sid}_${date}`,
        filename: `${env}_${time}.json`,
    };
}
/** 响应文件名的时间戳后缀（HHmmss）。both 模式先生成一次，pre/prod 两次保存共用 */
export function makeResponseTimeTag() {
    const now = new Date();
    const pad = (n) => String(n).padStart(2, '0');
    return `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
}
/**
 * 把 actuate 响应保存到 vbstrat/response/<businessType>/<sid8>_<date>/<env>_<HHmmss>.json（timeTag 可传入以共用后缀）。
 * 子目录的 strategyId 取值：请求体里有 strategyId 直接用；没有（不指定策略模式）则用响应里
 * 实际命中的 data.strategy.baseInfo.id，两者都没有才回退 'nosid'。
 */
export function saveActuateResponse(result, opts = {}) {
    const bt = result.businessType ?? '_unknown';
    const env = opts.env ?? 'pre';
    const base = getResponseDir(bt, opts.cwd ?? process.cwd());
    const respSid = result.response?.data?.strategy?.baseInfo?.id;
    const sid = result.strategyId || (typeof respSid === 'string' && respSid ? respSid : undefined);
    const { subdir, filename } = makeResponseFilename(env, sid, opts.timeTag);
    const dir = path.join(base, subdir);
    fs.mkdirSync(dir, { recursive: true });
    const filepath = path.join(dir, filename);
    // 保存完整响应（含 requestBody + response）
    fs.writeFileSync(filepath, JSON.stringify(result, null, 2) + '\n', 'utf8');
    return filepath;
}
/**
 * 列出 vbstrat/response/<businessType>/ 下的响应文件（递归搜索子目录），按修改时间降序。
 * @param env 过滤 pre|prod（undefined=全部）
 */
export function listResponseFiles(businessType, opts = {}) {
    const base = getResponseDir(businessType, opts.cwd ?? process.cwd());
    if (!fs.existsSync(base))
        return [];
    const allFiles = [];
    // 递归收集：兼容旧版平铺文件和新版子目录两种结构
    const collect = (dir) => {
        for (const entry of fs.readdirSync(dir)) {
            const fullPath = path.join(dir, entry);
            const stat = fs.statSync(fullPath);
            if (stat.isDirectory()) {
                collect(fullPath);
            }
            else if (entry.endsWith('.json') &&
                (!opts.env || entry.startsWith(opts.env + '_'))) {
                allFiles.push({ filepath: fullPath, mtime: stat.mtimeMs });
            }
        }
    };
    collect(base);
    allFiles.sort((a, b) => b.mtime - a.mtime);
    const paths = allFiles.map((f) => f.filepath);
    return opts.limit ? paths.slice(0, opts.limit) : paths;
}
/** 从一篇原始 document 抽取展示字段 */
function pickDoc(raw) {
    const p = raw?.payload ?? {};
    return {
        id: raw?.id ?? raw?.properties?.ID,
        order: p.order ?? undefined,
        score: p.totalScore ?? p.score ?? undefined,
        source: p.source?.name ?? undefined,
        properties: raw?.properties ?? undefined,
    };
}
/**
 * 从 actuator 响应 data 提取展示摘要：
 * - documents：优先 data.documents（输出节点最终结果）；为空时回退到 debugger 各召回路的 documents。
 * - nodes：来自 data.nodeStates（最干净的节点结果情况），附分片召回数。
 */
export function buildActuateSummary(data) {
    if (!data || typeof data !== 'object')
        return undefined;
    // 1) 节点结果情况
    const nodes = [];
    let exceptionNodeCount = 0;
    const ns = data.nodeStates ?? {};
    for (const [nodeType, arr] of Object.entries(ns)) {
        for (const n of (Array.isArray(arr) ? arr : [])) {
            const exc = typeof n?.exception === 'string' ? n.exception : '';
            if (exc)
                exceptionNodeCount++;
            nodes.push({
                nodeType,
                nodeId: n?.nodeId,
                state: n?.state ?? undefined,
                elapsed: n?.elapsed ?? undefined,
                foundCount: n?.foundCount ?? null,
                recallCount: n?.recallCount ?? null,
                cutoffCount: n?.cutoffCount ?? null,
                exception: exc,
                partitions: Array.isArray(n?.partitionStates)
                    ? n.partitionStates.map((p) => ({ name: p?.partitionName, recallCount: p?.recallCount }))
                    : undefined,
            });
        }
    }
    // 2) 文档列表：优先输出节点
    let documents = [];
    let documentsFrom = 'output';
    if (Array.isArray(data.documents) && data.documents.length > 0) {
        documents = data.documents.map(pickDoc);
    }
    else {
        // 回退：从 debugger 各召回路收集（输出为空但召回有命中时仍能给用户看）
        const recallNodes = data.debugger?.nodes ?? {};
        for (const arr of Object.values(recallNodes)) {
            for (const n of (Array.isArray(arr) ? arr : [])) {
                const infos = n?.debuggerInfo?.recallDebuggerInfos ?? {};
                for (const v of Object.values(infos)) {
                    for (const doc of (Array.isArray(v?.documents) ? v.documents : [])) {
                        documents.push(pickDoc(doc));
                    }
                }
            }
        }
        if (documents.length > 0)
            documentsFrom = 'recall';
    }
    return {
        state: data.state ?? undefined,
        elapsed: data.elapsed ?? undefined,
        totalCount: data.totalCount ?? undefined,
        returnedCount: documents.length,
        documentsFrom,
        documents,
        nodes,
        exceptionNodeCount,
    };
}
export function resolveActuatorDomain(businessType, opts = {}) {
    // 兼容旧调用：第二参为 cwd string
    const cwd = typeof opts === 'string' ? opts : (opts.cwd ?? process.cwd());
    const env = typeof opts === 'string' ? 'pre' : (opts.env ?? 'pre');
    const cfg = getConfig(cwd);
    const map = env === 'prod' ? cfg.actuatorDomainByBusinessProd : cfg.actuatorDomainByBusiness;
    const v = map?.[businessType];
    return typeof v === 'string' && v ? v : undefined;
}
/** 列出全部 businessType → 域名映射（过滤注释键 _comment） */
export function listActuatorDomains(opts = {}) {
    const cwd = typeof opts === 'string' ? opts : (opts.cwd ?? process.cwd());
    const env = typeof opts === 'string' ? 'pre' : (opts.env ?? 'pre');
    const cfg = getConfig(cwd);
    const map = env === 'prod'
        ? (cfg.actuatorDomainByBusinessProd ?? {})
        : (cfg.actuatorDomainByBusiness ?? {});
    return Object.entries(map)
        .filter(([k]) => !k.startsWith('_'))
        .map(([businessType, domain]) => ({ businessType, domain: String(domain) }));
}
/** 读取请求体文件（yaml/json）。解析失败抛错。 */
function loadJsonOrYaml(file) {
    if (!fs.existsSync(file))
        throw new Error(`文件不存在: ${file}`);
    const text = fs.readFileSync(file, 'utf8');
    return file.endsWith('.json') ? JSON.parse(text) : YAML.parse(text);
}
/** 拼 {域名}{path}，归一化双方斜杠 */
function joinUrl(domain, endpointPath) {
    return domain.replace(/\/+$/, '') + '/' + endpointPath.replace(/^\/+/, '');
}
/**
 * 把输入文件 + CLI 入参规整成 actuator 完整请求体。
 * 文件可以是：① 完整体（含 request 字段）；② 仅 request 内容（无 request 字段，整体当作 request）。
 */
function buildActuateBody(opts) {
    let raw = {};
    if (opts.file)
        raw = loadJsonOrYaml(opts.file);
    if (raw === null || typeof raw !== 'object' || Array.isArray(raw)) {
        throw new Error('请求参数必须是一个 JSON 对象');
    }
    // 判定：有 request 字段 → 完整体；否则把整个对象当作 request 内容
    const isFullBody = raw.request && typeof raw.request === 'object' && !Array.isArray(raw.request);
    const body = isFullBody ? { ...raw } : {};
    const request = isFullBody ? { ...raw.request } : { ...raw };
    // businessType / strategyId：CLI 入参覆盖请求体
    const businessType = opts.businessType ?? body.businessType;
    const strategyId = opts.strategyId !== undefined && opts.strategyId !== ''
        ? String(opts.strategyId)
        : body.strategyId !== undefined && body.strategyId !== ''
            ? String(body.strategyId)
            : undefined;
    if (businessType !== undefined)
        body.businessType = businessType;
    if (strategyId !== undefined)
        body.strategyId = strategyId;
    else
        delete body.strategyId; // 不指定策略模式：确保不残留 strategyId
    // 自动注入 request 字段
    if (!request.requestId)
        request.requestId = genRequestId();
    request.testplatform = 1; // 强制
    // 分页默认：不传 start/rows 时输出节点不分页，会出现 totalCount 有值但 documents 为空。
    // 用 === undefined 判定，尊重用户显式传的 0。
    if (request.start === undefined)
        request.start = 0;
    if (request.rows === undefined)
        request.rows = 10;
    body.request = request;
    // debuggerOptions 缺省补默认
    if (!body.debuggerOptions || typeof body.debuggerOptions !== 'object') {
        body.debuggerOptions = DEFAULT_DEBUGGER_OPTIONS;
    }
    return { body, businessType, strategyId };
}
/**
 * 调用策略。提供 strategyId（CLI 或请求体）即走指定策略模式，发请求前严格校验 strategyId 非空。
 * 校验/映射不过直接返回 error，绝不发请求、绝不伪造结果。
 */
export async function actuate(opts, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    let built;
    try {
        built = buildActuateBody(opts);
    }
    catch (e) {
        return { mode: 'actuate', error: e?.message ?? '请求参数解析失败' };
    }
    const { body, businessType, strategyId } = built;
    const specifyStrategy = strategyId !== undefined;
    const mode = specifyStrategy ? 'actuateByStrategyId' : 'actuate';
    // 1) businessType 必须有
    if (!businessType) {
        return {
            mode,
            strategyId,
            error: 'businessType 缺失：请在请求体里给出，或用 --business 指定。',
        };
    }
    // 2) 指定策略模式：strategyId 必须是【机器策略 id】(UUID/hex)，不是显示策略 id(数字)。
    if (specifyStrategy) {
        if (strategyId === undefined || String(strategyId).trim() === '') {
            return { businessType, mode, error: '指定策略调用要求 strategyId 非空。' };
        }
        // 护栏：纯数字几乎一定是显示策略 id（如 7508），误传会让平台报「机器策略不存在」。
        if (isHumanStrategyId(strategyId)) {
            return {
                businessType,
                mode,
                strategyId,
                error: `strategyId「${strategyId}」是纯数字，看起来是【策略 ID（显示策略/补丁）】而非 actuator 需要的【机器策略 ID（UUID/hex）】。` +
                    `请改用 --strategy ${strategyId}（自动编译该策略拿机器策略 id 再调），` +
                    `或先 vbstrat actuate --parse-strategy <策略文件> 拿到机器策略 id。`,
            };
        }
        if (!isMachineStrategyId(strategyId)) {
            return {
                businessType,
                mode,
                strategyId,
                error: `strategyId「${strategyId}」不是合法的机器策略 ID（应为 32 位 hex 或 UUID）。` +
                    `若你手上是数字策略 id，请用 --strategy <id>；若是本地策略文件，用 --parse-strategy <文件>。`,
            };
        }
    }
    // 3) 域名映射（pre 默认，prod 需用户明确指定）
    const isProd = opts.env === 'prod';
    const domainMap = isProd ? cfg.actuatorDomainByBusinessProd : cfg.actuatorDomainByBusiness;
    const domain = domainMap?.[businessType];
    if (!domain) {
        return {
            businessType,
            mode,
            strategyId,
            error: `businessType「${businessType}」无对应 actuator 域名。可用列表见 vbstrat actuate --list。`,
        };
    }
    // 4) 端点路径
    const endpointPath = specifyStrategy
        ? cfg.actuatorEndpoints?.actuateByStrategyId
        : cfg.actuatorEndpoints?.actuate;
    if (!endpointPath) {
        return {
            businessType,
            mode,
            strategyId,
            domain,
            todo: `actuatorEndpoints.${mode} 未配置。请在 config.json 填写后启用。`,
        };
    }
    const url = joinUrl(domain, endpointPath);
    // 5) dry-run：回显不发
    if (opts.dryRun) {
        return { businessType, mode, strategyId, domain, url, dryRun: true, requestBody: body };
    }
    // 6) 实际请求（actuator 非 gateway 域，client.ts 按域自动不加鉴权头）
    const res = await httpPostJson(url, body, cfg);
    const data = res.json?.data ?? res.json;
    return {
        businessType,
        mode,
        strategyId,
        domain,
        url,
        requestBody: body,
        status: res.status,
        ok: res.ok,
        response: res.json,
        raw: res.json ? undefined : res.text,
        summary: res.ok ? buildActuateSummary(data) : undefined,
        error: res.ok ? undefined : res.error ?? `HTTP ${res.status}`,
    };
}
/**
 * 融合策略补丁 + 基线为一个完整显示策略。走 meta debug/compositeHumanStrategy。
 * layers 取补丁 strategy.json 的 versionIds（形如 [{基线id,version},{补丁id,version}]）。
 * 返回 data 即融合后的 humanStrategy（直接含 nodes），是补丁编译机器策略 id 的前置步骤。
 */
export async function compositeHumanStrategy(businessType, layers, cwd = process.cwd()) {
    const cfg = getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.debugCompositeHumanStrategy;
    if (!endpoint) {
        return {
            ok: false,
            todo: '策略融合接口未接入。请在 config.json 的 metaEndpoints.debugCompositeHumanStrategy 填写后启用。',
        };
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType, layers }, cfg);
    const body = res.json;
    const bizCode = body && typeof body === 'object' && 'code' in body ? body.code : undefined;
    const bizOk = res.ok && (bizCode === undefined || bizCode === 200);
    if (!bizOk) {
        const detail = typeof body?.message === 'string' && body.message
            ? body.message
            : res.error ?? '';
        return {
            ok: false,
            status: res.status,
            response: body ?? res.text,
            error: `策略融合失败${bizCode !== undefined ? ` code=${bizCode}` : ''}${detail ? ` ${detail}` : ''}`,
        };
    }
    const data = body && typeof body === 'object' ? body.data : undefined;
    if (!data || typeof data !== 'object') {
        return {
            ok: false,
            status: res.status,
            response: body,
            error: '融合接口已返回但 data 为空或非对象，无法取得融合后的 humanStrategy。',
        };
    }
    return { ok: true, status: res.status, humanStrategy: data, response: body };
}
/**
 * 把整个显示策略 json 编译成机器策略，返回 machineStrategyId（场景：刚改完本地策略文件要测）。
 * 走 meta debug/parseStrategy。提取不到 machineStrategyId 时不臆造，原样回 response 供排查。
 */
export async function parseStrategy(strategyFile, cwd = process.cwd()) {
    let strategy;
    try {
        strategy = loadJsonOrYaml(strategyFile);
    }
    catch (e) {
        return { available: true, error: e?.message ?? '策略文件解析失败' };
    }
    return parseStrategyObject(strategy, cwd, { saveDir: path.dirname(strategyFile) });
}
/**
 * 按【策略 ID（数字）】编译：优先读本地 strategies/<bt>/<id>/strategy.json，
 * 本地没有则远程 strategy get 拉取，再编译拿 machineStrategyId。
 * 这是"调试策略 7508"的正解——数字 id 必须先经此编译，不能直接当 actuator strategyId。
 */
export async function parseStrategyById(id, cwd = process.cwd()) {
    // 1) 本地优先
    let strategy;
    const dir = findStrategyDirById(getStrategiesRoot(cwd), id);
    const localFile = dir ? path.join(dir, 'strategy.json') : undefined;
    if (localFile && fs.existsSync(localFile)) {
        try {
            strategy = JSON.parse(fs.readFileSync(localFile, 'utf8'));
        }
        catch {
            strategy = undefined;
        }
    }
    // 2) 本地没有 → 远程拉取
    if (!strategy) {
        const got = await getHumanStrategyDefinition(id, { cwd, predefined: false });
        if (got.todo)
            return { available: false, todo: got.todo };
        if (got.error || !got.data) {
            return { available: true, status: got.status, error: got.error ?? `拉取策略 ${id} 失败` };
        }
        strategy = got.data;
    }
    const saveDir = dir ?? path.join(getStrategiesRoot(cwd), businessTypeDir(strategy?.businessType), String(id));
    return parseStrategyObject(strategy, cwd, { saveDir });
}
/**
 * 编译核心：拿整策略对象 → 调 debug/parseStrategy → 返回 machineStrategyId。
 * 真实契约：顶层 body { businessType, humanStrategy: <内层 humanStrategy 对象> }。
 */
async function parseStrategyObject(strategy, cwd = process.cwd(), opts = {}) {
    const cfg = getConfig(cwd);
    const endpoint = cfg.metaEndpoints?.debugParseStrategy;
    if (!endpoint) {
        return {
            available: false,
            todo: '策略编译接口未接入。请在 config.json 的 metaEndpoints.debugParseStrategy 填写后启用。',
        };
    }
    const businessType = typeof strategy?.businessType === 'string' ? strategy.businessType : undefined;
    // 下载的 strategy.json 形如 {businessType,...,humanStrategy:{nodes:[...]}}，取内层 humanStrategy；
    // 若文件本身就是 humanStrategy 对象（直接含 nodes），则原样用。
    let humanStrategy = strategy?.humanStrategy && typeof strategy.humanStrategy === 'object'
        ? strategy.humanStrategy
        : strategy;
    // 策略补丁（patch:true 或带正整数的 sourceHumanStrategyId）：编译前必须先 composite 融合基线，
    // 否则只编译到补丁自身的残缺节点，得到错误的 machineStrategyId。
    let composited = false;
    let compositeStrategyFile;
    const isPatch = strategy?.patch === true ||
        (strategy?.sourceHumanStrategyId != null && strategy.sourceHumanStrategyId > 0);
    if (isPatch) {
        // 构造融合 layers：优先用现成 versionIds（已按 [基线,补丁] 排序）；
        // 缺失则用 sourceHumanStrategyId/Version（基线）+ 自身 id/version（补丁）拼。
        let layers;
        if (Array.isArray(strategy?.versionIds) && strategy.versionIds.length > 0) {
            layers = strategy.versionIds;
        }
        else if (strategy?.sourceHumanStrategyId != null &&
            strategy.sourceHumanStrategyId > 0) {
            layers = [
                { id: strategy.sourceHumanStrategyId, version: strategy.sourceHumanStrategyVersion },
                { id: strategy.id, version: strategy.version },
            ];
        }
        if (!layers || layers.length === 0) {
            return {
                available: true,
                ok: false,
                businessType,
                error: '策略为补丁（patch）但缺少融合所需的 versionIds 或 sourceHumanStrategyId，无法 composite 融合基线。',
            };
        }
        const comp = await compositeHumanStrategy(businessType, layers, cwd);
        if (comp.todo)
            return { available: false, todo: comp.todo };
        if (!comp.ok || !comp.humanStrategy) {
            return {
                available: true,
                status: comp.status,
                ok: false,
                businessType,
                response: comp.response,
                error: `补丁策略融合阶段失败：${comp.error ?? `HTTP ${comp.status}`}`,
            };
        }
        humanStrategy = comp.humanStrategy;
        composited = true;
        // 落盘 compositeStrategy.json：{businessType, humanStrategy(融合后), versionIds(实际使用的 layers)}
        if (opts.saveDir) {
            try {
                if (!fs.existsSync(opts.saveDir))
                    fs.mkdirSync(opts.saveDir, { recursive: true });
                compositeStrategyFile = path.join(opts.saveDir, 'compositeStrategy.json');
                fs.writeFileSync(compositeStrategyFile, JSON.stringify({ businessType, humanStrategy, versionIds: layers }, null, 2), 'utf8');
            }
            catch (e) {
                console.error(`[warn] compositeStrategy.json 落盘失败：${e?.message ?? e}`);
                compositeStrategyFile = undefined;
            }
        }
    }
    const url = buildMetaUrl(cfg, endpoint);
    const res = await httpPostJson(url, { businessType, humanStrategy }, cfg);
    // 业务层判错：{code,data}，code!==200 即业务错误；错误时 data 可能是 {items:[{path,message}]} 串
    const body = res.json;
    const bizCode = body && typeof body === 'object' && 'code' in body ? body.code : undefined;
    const bizOk = res.ok && (bizCode === undefined || bizCode === 200);
    if (!bizOk) {
        let detail = res.error ?? '';
        const dataRaw = body && typeof body === 'object' ? body.data : undefined;
        if (typeof body?.message === 'string' && body.message)
            detail = body.message;
        let fieldErrors;
        try {
            const obj = typeof dataRaw === 'string' ? JSON.parse(dataRaw) : dataRaw;
            if (Array.isArray(obj?.items)) {
                fieldErrors = obj.items.map((it) => ({ path: it?.path, message: it?.message }));
            }
        }
        catch {
            /* ignore */
        }
        return {
            available: true,
            url,
            status: res.status,
            ok: false,
            businessType,
            response: body ?? res.text,
            error: `策略编译失败${bizCode !== undefined ? ` code=${bizCode}` : ''}${detail ? ` ${detail}` : ''}`,
            fieldErrors,
        };
    }
    // 成功：兼容多种返回位置提取 machineStrategyId
    const d = body?.data ?? body;
    const machineStrategyId = (typeof d?.machineStrategyId === 'string' && d.machineStrategyId) ||
        (typeof body?.machineStrategyId === 'string' && body.machineStrategyId) ||
        (typeof d?.id === 'string' && d.id) ||
        (typeof d === 'string' && d) ||
        undefined;
    return {
        available: true,
        url,
        status: res.status,
        ok: true,
        machineStrategyId,
        businessType,
        response: body,
        composited,
        compositeStrategyFile,
        error: machineStrategyId
            ? undefined
            : '接口已返回但未能提取 machineStrategyId，请查看 response 确认字段位置。',
    };
}
