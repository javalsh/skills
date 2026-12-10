/**
 * $qu 变量【写侧】：开发全新上下文变量。
 *
 * 读侧（理解存量变量）是 params.ts：查 meta 命中即用、无需碰代码。
 * 写侧仅在 `vbstrat params --expr $qu.X` 查 meta **未命中**（真·全新变量）时触发：
 *   1. qu reuse  —— 读烘焙知识 knowledge/qu-var-knowledge.json，按 outputType/语义相似度
 *                    给出「能复用的已有 @QuService」候选 + 软建议（复用 X / 建议新建）。
 *                    原则：能复用就复用，不能才新增；**AI 给候选，人决策**（不追求算准复用度）。
 *   2. qu locate —— 定位本地 java-s-expression 仓库（config.quDevRepo）。探不到给 clone 指引。
 *                    新特征一律只加 expression-qu；java-s-qu 是存量不改；绝不 clone 进 vbstrat/。
 *
 * 闭环非全自动：改完代码要人工打包发版，meta 才可见新变量；`params --refresh` 是发版前验证闸。
 */
import path from 'path';
import * as fs from 'fs';
import { execFileSync } from 'child_process';
import { getConfig } from './client.js';
import { getKnowledgeDir } from '../artifact-graph/paths.js';
// ── 相似度：中英混合 ──────────────────────────────────────
// 变量名/BO 是英文驼峰 → 拆词；title/description 多为中文 → 取二元 gram。
// 两路 token 合并做加权 Jaccard，足够拉出"最像"的候选（不追求算准，人最终决策）。
function latinToks(s) {
    return (s || '')
        .replace(/([a-z0-9])([A-Z])/g, '$1 $2')
        .toLowerCase()
        .replace(/xiancai|闲才/g, '')
        .split(/[^a-z0-9]+/)
        .filter((t) => t && t.length > 1);
}
function cjkBigrams(s) {
    const chars = (s || '').match(/[一-龥]/g) || [];
    const grams = [];
    for (let i = 0; i < chars.length - 1; i++)
        grams.push(chars[i] + chars[i + 1]);
    return grams;
}
function tokenSet(...parts) {
    const s = new Set();
    for (const p of parts) {
        if (!p)
            continue;
        for (const t of latinToks(p))
            s.add('l:' + t);
        for (const g of cjkBigrams(p))
            s.add('c:' + g);
    }
    return s;
}
function jaccard(a, b) {
    if (!a.size || !b.size)
        return 0;
    let inter = 0;
    for (const x of a)
        if (b.has(x))
            inter++;
    return inter / (a.size + b.size - inter);
}
/** 读烘焙知识；随包分发，一定存在。缺失/损坏返回 error。 */
export function loadBakedQuKnowledge() {
    const f = path.join(getKnowledgeDir(), 'qu-var-knowledge.json');
    if (!fs.existsSync(f)) {
        return { ok: false, error: `烘焙知识缺失: ${f}（应随包分发；重跑 scripts/extract-qu-knowledge.mjs 生成）` };
    }
    try {
        const kb = JSON.parse(fs.readFileSync(f, 'utf8'));
        if (!Array.isArray(kb.variables))
            return { ok: false, error: 'qu-var-knowledge.json 缺 variables 数组' };
        // 坏数据警告（不阻断）：implemented=0 = 烘焙时没找到 Java 仓库，全员被误标 orphan
        if (kb._meta && !kb._meta.implemented) {
            console.error('⚠ qu-var-knowledge.json 疑似坏数据（implemented=0，全员 orphan），复用/反查结果不可信；重跑 scripts/extract-qu-knowledge.mjs 重烘');
        }
        return { ok: true, kb };
    }
    catch (e) {
        return { ok: false, error: `解析 qu-var-knowledge.json 失败: ${e.message}` };
    }
}
/**
 * 按关键词反查字段：扫烘焙知识每个变量的 outputFields，字段 id 或 title 含关键词即命中。
 * 大小写不敏感（英文）；中文原样子串匹配。
 * @param keyword 字段关键词，如 "城市" / "city" / "salary"
 * @param opts.repo 只看某仓库（java-s-qu | java-s-expression）
 * @param opts.scene 只看适用某 scene 的变量
 * @param opts.implementedOnly 只看代码有实现的变量（默认 false，含孤儿）
 */
export function searchQuFields(keyword, opts = {}) {
    const base = {
        available: true,
        keyword: keyword || '',
        varCount: 0,
        fieldCount: 0,
        matches: [],
    };
    const kw = (keyword || '').trim();
    if (!kw)
        return { ...base, error: '关键词为空' };
    const loaded = loadBakedQuKnowledge();
    if (!loaded.ok)
        return { ...base, available: false, error: loaded.error };
    const kwLower = kw.toLowerCase();
    const hitStr = (s) => !!s && s.toLowerCase().includes(kwLower);
    const matches = [];
    let fieldCount = 0;
    for (const v of loaded.kb.variables) {
        if (opts.repo && v.repo !== opts.repo)
            continue;
        if (opts.scene && !(v.scenes || []).includes(opts.scene))
            continue;
        if (opts.implementedOnly && !v.implemented)
            continue;
        const hits = [];
        for (const f of v.outputFields || []) {
            const onId = hitStr(f.id);
            const onTitle = hitStr(f.title);
            if (onId || onTitle) {
                hits.push({
                    id: f.id,
                    type: f.type,
                    title: f.title,
                    matchedOn: onId && onTitle ? 'both' : onId ? 'id' : 'title',
                });
            }
        }
        if (hits.length) {
            fieldCount += hits.length;
            matches.push({
                varId: v.varId,
                title: v.title,
                outputType: v.outputType,
                outputBOClass: v.outputBOClass,
                repo: v.repo,
                implemented: v.implemented,
                scenes: v.scenes,
                fields: hits,
            });
        }
    }
    // 命中字段多的变量排前（字段密集=更可能是该主题的主变量）
    matches.sort((a, b) => b.fields.length - a.fields.length);
    base.matches = matches;
    base.varCount = matches.length;
    base.fieldCount = fieldCount;
    return base;
}
/**
 * 复用候选分析：给定新变量需求，从烘焙知识里拉最像的已有 @QuService。
 * @param need 需求描述（自然语言，如"用户最近浏览过的公司列表"）
 * @param opts.outputType 期望输出类型 id（有则优先同 outputType 的候选）
 * @param opts.scene 业务 scene（如 C_RECOMMEND；命中加分）
 * @param opts.varId 若已知想用的 varId，先查它在不在 meta（在=无需开发）
 * @param opts.top 返回候选数，默认 8
 */
export function analyzeQuReuse(need, opts = {}) {
    const top = opts.top ?? 8;
    const base = {
        available: true,
        need: need || '',
        filter: { outputType: opts.outputType, scene: opts.scene },
        candidates: [],
        recommendation: '',
    };
    const loaded = loadBakedQuKnowledge();
    if (!loaded.ok)
        return { ...base, available: false, error: loaded.error };
    const vars = loaded.kb.variables;
    // 若给了 varId 且烘焙知识里已存在，直接提示（存量变量直接用）
    if (opts.varId) {
        const hit = vars.find((v) => v.varId === opts.varId);
        if (hit) {
            base.existing = {
                varId: hit.varId,
                hint: hit.implemented
                    ? `变量 ${hit.varId} 已存在（实现在 ${hit.repo}）。直接在策略里用 $qu.${hit.varId}.* 即可，无需开发。用 vbstrat params --expr '$qu.${hit.varId}' 查字段。`
                    : `变量 ${hit.varId} 在 meta 有登记但本地两仓库无实现（废弃孤儿/远程算出）。用 vbstrat params --expr '$qu.${hit.varId}' 确认字段可用性。`,
            };
        }
    }
    const needTokens = tokenSet(need, opts.varId);
    const scored = [];
    for (const v of vars) {
        if (!v.implemented)
            continue; // 只在已实现的里找复用；孤儿不可复用
        const reasons = [];
        let score = 0;
        // 语义相似（名字+标题+描述+输出BO）
        const varTokens = tokenSet(v.varId, v.title, v.description, v.outputBOClass);
        const sim = jaccard(needTokens, varTokens);
        score += sim * 0.7;
        if (sim > 0)
            reasons.push(`语义相似 ${sim.toFixed(2)}`);
        // 同 outputType 强命中
        if (opts.outputType != null && v.outputType === opts.outputType) {
            score += 0.4;
            reasons.push(`输出类型同为 ${opts.outputType}`);
        }
        // scene 命中
        if (opts.scene && (v.scenes || []).includes(opts.scene)) {
            score += 0.15;
            reasons.push(`适用 scene 含 ${opts.scene}`);
        }
        // expression-qu 可复用性提示（不加分，只标）
        const reusable = v.repo === 'java-s-expression';
        if (score <= 0)
            continue;
        scored.push({
            varId: v.varId,
            title: v.title,
            outputType: v.outputType,
            outputBOClass: v.outputBOClass,
            outputFields: v.outputFields,
            repo: v.repo,
            file: v.file,
            scenes: v.scenes,
            score: +score.toFixed(3),
            reusable,
            reasons,
        });
    }
    scored.sort((a, b) => b.score - a.score);
    base.candidates = scored.slice(0, top);
    // 软建议。关键事实：烘焙知识 = meta 全集，候选都是 implemented=true → **都已在 meta、可直接用**。
    // 所以 reuse 的首要价值是"发现现成变量"：先 params 查 top 候选字段，能满足就直接用、无需开发。
    // 绝不用绝对阈值劝新建——中文相似度因分母稀释天然偏低（排序可靠、绝对值不可靠），阈值会系统性误导。
    // 直接用不分 repo（$qu 都能取）；repo 之分只在"要新建/扩展代码"时才有意义（只碰 expression-qu）。
    if (base.existing) {
        base.recommendation = base.existing.hint;
    }
    else if (base.candidates.length === 0) {
        base.recommendation = `无任何相似候选，判为真·全新变量：在 expression-qu 新建 @QuService。用 vbstrat qu locate 定位本地仓库。`;
    }
    else {
        const top1 = base.candidates[0];
        const topFew = base.candidates.slice(0, 3).map((c) => c.varId);
        base.recommendation =
            `以下候选都是【已存在、可直接用】的变量（烘焙知识=meta 全集，非"待开发的代码"）。` +
                `先 vbstrat params --expr '$qu.${top1.varId}' 查字段（可再看 ${topFew.join(' / ')}），字段满足需求就直接用 $qu.<varId>.*，无需开发。` +
                `确认都不满足，才在 expression-qu 新建 @QuService（参考最像的候选逻辑；vbstrat qu locate 定位仓库）。`;
    }
    return base;
}
/** 取某目录 git remote 的 origin url（非 git 仓库/无 origin 返回空） */
function gitOriginUrl(dir) {
    try {
        const url = execFileSync('git', ['-C', dir, 'remote', 'get-url', 'origin'], {
            encoding: 'utf8',
            stdio: ['ignore', 'pipe', 'ignore'],
        }).trim();
        return url || undefined;
    }
    catch {
        return undefined;
    }
}
/** 归一 remote 便于匹配：去 .git 尾、去协议、去尾斜杠、小写 */
function normalizeRemote(url) {
    return (url || '')
        .trim()
        .replace(/\.git$/, '')
        .replace(/^(https?:\/\/|git@|ssh:\/\/)/, '')
        .replace(/:/g, '/')
        .replace(/\/+$/, '')
        .toLowerCase();
}
/**
 * 定位本地 java-s-expression 仓库：
 *   ① config.quDevRepo.localPath 指定且有效（remote 匹配）→ source=config
 *   ② 否则在 cwd 的父目录探测兄弟目录，git origin 匹配 remote → source=detected
 *   ③ 都没有 → source=none，给 clone 指引（绝不 clone 进 vbstrat/）
 */
export function locateQuDevRepo(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const repo = cfg.quDevRepo ?? {};
    const remote = repo.remote;
    const moduleDir = repo.moduleDir;
    const wantRemote = normalizeRemote(remote);
    const withModule = (localPath) => {
        if (!moduleDir)
            return {};
        const p = path.join(localPath, moduleDir);
        return fs.existsSync(p) ? { moduleAbsPath: p } : {};
    };
    const cloneHint = remote
        ? `未定位到本地仓库。请在 vbstrat/ 之外 clone：\n  git clone ${remote}\n然后把仓库根目录绝对路径填进 config.json 的 quDevRepo.localPath（或 vbstrat/config.json 覆盖）。`
        : `config.quDevRepo.remote 未配置，无法给出 clone 指引。请先在 config.json 填写 quDevRepo.remote。`;
    // ① config.localPath
    const cfgPath = repo.localPath?.trim();
    if (cfgPath) {
        if (!fs.existsSync(cfgPath)) {
            return {
                available: true,
                remote,
                moduleDir,
                source: 'none',
                hint: `config.quDevRepo.localPath 指向的目录不存在: ${cfgPath}\n${cloneHint}`,
            };
        }
        const origin = gitOriginUrl(cfgPath);
        if (wantRemote && origin && normalizeRemote(origin) !== wantRemote) {
            return {
                available: true,
                remote,
                moduleDir,
                localPath: cfgPath,
                source: 'config',
                hint: `⚠ localPath 的 git origin(${origin}) 与配置 remote(${remote}) 不一致，请确认是否同一仓库。`,
                ...withModule(cfgPath),
            };
        }
        return {
            available: true,
            remote,
            moduleDir,
            localPath: cfgPath,
            source: 'config',
            hint: `已定位（config.localPath）。新变量落在 ${moduleDir ?? '<moduleDir>'}/src/main/java/.../qu/business/ 下：新建 @QuService(id="<varId>") 类 + 1 个 @QuMethod。改完人工打包发版后，vbstrat params --expr '$qu.<varId>' --refresh 应能查到。`,
            ...withModule(cfgPath),
        };
    }
    // ② 探测兄弟目录
    if (wantRemote) {
        const parent = path.dirname(cwd);
        let siblings = [];
        try {
            siblings = fs.readdirSync(parent).map((n) => path.join(parent, n));
        }
        catch {
            /* 读父目录失败则跳过探测 */
        }
        for (const dir of siblings) {
            try {
                if (!fs.statSync(dir).isDirectory())
                    continue;
            }
            catch {
                continue;
            }
            const origin = gitOriginUrl(dir);
            if (origin && normalizeRemote(origin) === wantRemote) {
                return {
                    available: true,
                    remote,
                    moduleDir,
                    localPath: dir,
                    source: 'detected',
                    hint: `在兄弟目录探测到（${dir}）。建议把它写进 config.quDevRepo.localPath 固定下来。新变量在 ${moduleDir ?? '<moduleDir>'} 下新建 @QuService。`,
                    ...withModule(dir),
                };
            }
        }
    }
    // ③ 未定位到
    return {
        available: true,
        remote,
        moduleDir,
        source: 'none',
        hint: cloneHint,
    };
}
