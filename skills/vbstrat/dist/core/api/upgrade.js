/**
 * vbstrat 自升级（内网 HTTP 通道）。
 *
 * 约定 config.upgradeCheckUrl 指向一个 version.json：
 *   { "version": "0.1.0-20260707-abc1234", "buildAt": "...", "zipUrl": "http://.../vbstrat-skill.zip" }
 *
 * 流程：
 *   check  —— GET upgradeCheckUrl，比对本地 knowledge/version.json.version，报告有无新版。
 *   do     —— 有新版时下载 zipUrl 到 temp → 解压 → 用解出的 vbstrat/ 覆盖当前安装目录
 *             （**默认保留用户的 config.json**，见 keepConfig）。
 *
 * URL 未配置（占位）时如实返回 todo，绝不伪造——与 baselineMerge 同一套占位约定。
 * zip 解压用纯 Node.js zlib（不依赖系统 unzip），避免 macOS com.apple.provenance xattr 干扰。
 */
import path from 'path';
import * as fs from 'fs';
import * as os from 'os';
import * as zlib from 'zlib';
import { getConfig } from './client.js';
import { getPackageRoot } from '../artifact-graph/paths.js';
import { getVersionInfo, compareVersions } from './version.js';
/** 分发时随包走、升级时从新包覆盖过来的文件/目录（与 pack-skill.sh ships 的一致，但 config 单列） */
const SHIPPED = ['SKILL.md', 'bin', 'dist', 'knowledge', 'package.json'];
/** 支持的 AI 工具根目录列表（与 install-skill.sh / install-consumer.sh 保持同步） */
const TOOL_HOMES = ['.claude', '.cursor', '.qoder', '.codex', '.trae-cn', '.workbuddy'];
/**
 * 将升级后的 skill 内容同步到本机所有已安装的 AI 工具目录。
 * 从主安装目录（如 ~/.claude/skills/vbstrat/）拷贝到其他工具目录，跳过自身。
 */
function syncToAllTools(sourceDir) {
    const synced = [];
    const home = os.homedir();
    for (const toolHome of TOOL_HOMES) {
        const targetDir = path.join(home, toolHome, 'skills', 'vbstrat');
        // 跳过自身（源目录）和不存在工具目录的
        if (path.resolve(targetDir) === path.resolve(sourceDir))
            continue;
        if (!fs.existsSync(path.join(home, toolHome)))
            continue;
        try {
            fs.mkdirSync(targetDir, { recursive: true });
            for (const item of SHIPPED) {
                const src = path.join(sourceDir, item);
                const dst = path.join(targetDir, item);
                if (!fs.existsSync(src))
                    continue;
                fs.rmSync(dst, { recursive: true, force: true });
                fs.cpSync(src, dst, { recursive: true });
            }
            // node_modules
            const srcNM = path.join(sourceDir, 'node_modules');
            if (fs.existsSync(srcNM)) {
                const dstNM = path.join(targetDir, 'node_modules');
                fs.rmSync(dstNM, { recursive: true, force: true });
                fs.cpSync(srcNM, dstNM, { recursive: true });
            }
            // 不覆盖各工具的 config.json（保留各自配置）
            synced.push(toolHome);
        }
        catch {
            // 单个工具同步失败不阻断整体升级
        }
    }
    return synced;
}
/** GET 一个返回 JSON 的 URL（内网，无需鉴权）。用内置 fetch；timeoutMs 时用 AbortController 超时中断。 */
async function fetchJson(url, timeoutMs) {
    const ctrl = timeoutMs && timeoutMs > 0 ? new AbortController() : undefined;
    const timer = ctrl ? setTimeout(() => ctrl.abort(), timeoutMs) : undefined;
    try {
        const res = await fetch(url, ctrl ? { signal: ctrl.signal } : undefined);
        if (!res.ok)
            return { ok: false, error: `HTTP ${res.status}` };
        return { ok: true, json: await res.json() };
    }
    catch (e) {
        return { ok: false, error: e?.message ?? String(e) };
    }
    finally {
        if (timer)
            clearTimeout(timer);
    }
}
/** 检查是否有新版：GET upgradeCheckUrl 比对本地 version。timeoutMs 限制网络超时（静默刷新用）。 */
export async function checkUpgrade(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const current = getVersionInfo().version;
    const url = cfg.upgradeCheckUrl;
    if (!url) {
        return {
            available: false,
            current,
            todo: 'upgradeCheckUrl 未接入。请在 config.json 填写 upgradeCheckUrl（指向发布的 version.json）后启用。',
        };
    }
    const r = await fetchJson(url, opts.timeoutMs);
    if (!r.ok)
        return { available: true, current, error: `拉取 ${url} 失败: ${r.error}` };
    const remote = r.json;
    if (!remote || typeof remote.version !== 'string' || !remote.version) {
        return { available: true, current, error: `${url} 返回的不是合法 version.json（缺 version 字段）` };
    }
    // 仅当远程严格新于本地才算“有新版”（避免本地 dev/更新版本被误报为可升级）；
    // 无法解析时回退到“不相等即有新版”的保底逻辑。
    const cmp = compareVersions(remote.version, current);
    const hasUpdate = cmp === null ? remote.version !== current : cmp === 1;
    return {
        available: true,
        current,
        remote: remote.version,
        remoteBuildAt: remote.buildAt,
        zipUrl: remote.zipUrl || cfg.upgradeUrl,
        hasUpdate,
    };
}
/**
 * 流式下载 URL 到本地文件，支持超时与指数退避重试。
 * 流式写入避免全量缓冲到内存；重试 + 超时解决内网波动导致 AI 被迫手动 curl 的问题。
 */
async function download(url, dest, retries = 3, timeoutMs = 30_000) {
    let lastError = '';
    for (let attempt = 0; attempt < retries; attempt++) {
        try {
            const ctrl = new AbortController();
            const timer = setTimeout(() => ctrl.abort(), timeoutMs);
            try {
                const res = await fetch(url, { signal: ctrl.signal });
                if (!res.ok) {
                    lastError = `HTTP ${res.status}`;
                    continue;
                }
                if (!res.body) {
                    lastError = '响应无 body';
                    continue;
                }
                // 流式写入：边下边写，避免全量缓冲
                const writer = fs.createWriteStream(dest);
                let size = 0;
                const drained = new Promise((resolve, reject) => {
                    writer.on('finish', resolve);
                    writer.on('error', reject);
                });
                try {
                    for await (const chunk of res.body) {
                        size += chunk.byteLength;
                        writer.write(Buffer.from(chunk));
                    }
                }
                finally {
                    writer.end();
                }
                // 等待 fs 刷盘完成再返回，否则调用方立即读文件可能拿到不完整内容
                await drained;
                return { ok: true, size };
            }
            finally {
                clearTimeout(timer);
            }
        }
        catch (e) {
            lastError = e?.message ?? String(e);
            if (attempt < retries - 1) {
                // 指数退避：1s / 2s / 4s
                await new Promise((r) => setTimeout(r, 1000 * Math.pow(2, attempt)));
            }
        }
    }
    return { ok: false, error: lastError };
}
/**
 * 纯 Node.js zip 解压，不依赖系统 unzip。
 * 避免 macOS com.apple.provenance xattr 导致 shell 命令操作失败。
 * 支持 stored（method 0）和 deflate（method 8）两种压缩方式。
 */
function unzipSync(zipPath, destDir) {
    const buf = fs.readFileSync(zipPath);
    // 从尾部向前搜索 EOCD 签名 0x06054b50（zip 注释最长 65535 字节）
    let eocdOff = -1;
    const searchStart = Math.max(0, buf.length - 65557);
    for (let i = searchStart; i < buf.length - 21; i++) {
        if (buf[i] === 0x50 && buf[i + 1] === 0x4b && buf[i + 2] === 0x05 && buf[i + 3] === 0x06) {
            eocdOff = i;
            break;
        }
    }
    if (eocdOff < 0)
        throw new Error('不是有效的 zip 文件（未找到 EOCD）');
    const cdOff = buf.readUInt32LE(eocdOff + 16);
    const total = buf.readUInt16LE(eocdOff + 10);
    if (total === 0 || total > 65535)
        throw new Error(`zip 文件条目数异常: ${total}`);
    let pos = cdOff;
    for (let i = 0; i < total; i++) {
        if (buf.readUInt32LE(pos) !== 0x02014b50)
            throw new Error('中央目录损坏');
        const method = buf.readUInt16LE(pos + 10);
        const compSize = buf.readUInt32LE(pos + 20);
        const uncompSize = buf.readUInt32LE(pos + 24);
        const nameLen = buf.readUInt16LE(pos + 28);
        const extraLen = buf.readUInt16LE(pos + 30);
        const commentLen = buf.readUInt16LE(pos + 32);
        const localOff = buf.readUInt32LE(pos + 42);
        const name = buf.toString('utf8', pos + 46, pos + 46 + nameLen);
        pos += 46 + nameLen + extraLen + commentLen;
        // 跳过目录条目
        if (name.endsWith('/') || name.endsWith('\\')) {
            fs.mkdirSync(path.join(destDir, name), { recursive: true });
            continue;
        }
        // 读 local file header
        if (buf.readUInt32LE(localOff) !== 0x04034b50)
            throw new Error(`本地文件头损坏: ${name}`);
        const lNameLen = buf.readUInt16LE(localOff + 26);
        const lExtraLen = buf.readUInt16LE(localOff + 28);
        const dataOff = localOff + 30 + lNameLen + lExtraLen;
        const outPath = path.join(destDir, name);
        fs.mkdirSync(path.dirname(outPath), { recursive: true });
        if (method === 0) {
            // stored（无压缩）
            fs.writeFileSync(outPath, buf.subarray(dataOff, dataOff + compSize));
        }
        else if (method === 8) {
            // deflate
            const raw = zlib.inflateRawSync(buf.subarray(dataOff, dataOff + compSize));
            // 截断到声明的 uncompSize（部分 zip 工具产出的原始流尾部可能有填充）
            const out = uncompSize > 0 && raw.length > uncompSize ? raw.subarray(0, uncompSize) : raw;
            fs.writeFileSync(outPath, out);
        }
        else {
            throw new Error(`不支持的压缩方法 ${method}（文件: ${name}）`);
        }
    }
}
/**
 * 执行升级：下载新 zip → 解压 → 用解出的 vbstrat/ 覆盖当前安装目录。
 * @param opts.keepConfig 默认 true：不覆盖当前 config.json，保留用户配置。
 * @param opts.check 已跑过的 check 结果（避免重复请求）；不传则内部先 check。
 */
export async function doUpgrade(opts = {}) {
    const cwd = opts.cwd ?? process.cwd();
    const cfg = opts.cfg ?? getConfig(cwd);
    const keepConfig = opts.keepConfig !== false; // 默认保留
    const chk = opts.check ?? (await checkUpgrade({ cwd, cfg }));
    if (chk.todo)
        return { available: false, todo: chk.todo };
    if (chk.error)
        return { available: true, error: chk.error };
    if (!chk.hasUpdate) {
        return { available: true, from: chk.current, to: chk.current, error: `已是最新版 ${chk.current}，无需升级` };
    }
    const zipUrl = chk.zipUrl;
    if (!zipUrl) {
        return { available: false, todo: 'version.json 里没有 zipUrl、config.upgradeUrl 也为空，无从下载升级包。' };
    }
    const installDir = getPackageRoot(); // 当前 skill 安装目录（要被覆盖的）
    const tmp = fs.mkdtempSync(path.join(os.tmpdir(), 'vbstrat-upgrade-'));
    const zipPath = path.join(tmp, 'vbstrat-skill.zip');
    try {
        const dl = await download(zipUrl, zipPath);
        if (!dl.ok)
            return { available: true, error: `下载 ${zipUrl} 失败: ${dl.error}` };
        // 解压：纯 Node.js 实现，不依赖系统 unzip（避免 macOS com.apple.provenance xattr 干扰）
        try {
            unzipSync(zipPath, tmp);
        }
        catch (e) {
            return { available: true, error: `解压失败: ${e?.message ?? e}` };
        }
        const extracted = path.join(tmp, 'vbstrat');
        if (!fs.existsSync(extracted)) {
            return { available: true, error: `升级包结构异常：解压后没有 vbstrat/ 目录` };
        }
        // 覆盖 SHIPPED 里的文件/目录；config.json 按 keepConfig 决定
        for (const item of SHIPPED) {
            const src = path.join(extracted, item);
            const dst = path.join(installDir, item);
            if (!fs.existsSync(src))
                continue;
            fs.rmSync(dst, { recursive: true, force: true });
            fs.cpSync(src, dst, { recursive: true });
        }
        // node_modules：新包带了就一并换（保持运行依赖同步）
        const srcNM = path.join(extracted, 'node_modules');
        if (fs.existsSync(srcNM)) {
            const dstNM = path.join(installDir, 'node_modules');
            fs.rmSync(dstNM, { recursive: true, force: true });
            fs.cpSync(srcNM, dstNM, { recursive: true });
        }
        // config.json：keepConfig=false 才覆盖
        if (!keepConfig) {
            const srcCfg = path.join(extracted, 'config.json');
            if (fs.existsSync(srcCfg))
                fs.cpSync(srcCfg, path.join(installDir, 'config.json'));
        }
        // 同步到本机所有其他 AI 工具目录
        const syncedTools = syncToAllTools(installDir);
        return {
            available: true,
            from: chk.current,
            to: chk.remote,
            installedTo: installDir,
            keptConfig: keepConfig,
            syncedTools,
        };
    }
    finally {
        fs.rmSync(tmp, { recursive: true, force: true });
    }
}
