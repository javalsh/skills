/**
 * 新版提示（方案 A：查与提示解耦）。
 *
 * 两个动作各司其职，互不阻塞：
 * - refreshUpdateCache(cwd)：**静默刷新**。节流 24h，缓存新鲜就直接返回（零网络）；
 *   过期才带短超时 GET 远程 version.json，把结果写 ~/.vbstrat/update-check.json。
 *   **绝不输出任何提示、吞掉所有错误**。由 `log begin` 每轮调用（埋点隐身，用户无感）。
 * - notifyIfUpdate()：**纯读缓存展示**。若缓存里的 remote 与当前运行版本不同，向 stderr
 *   打一行横幅。不碰网络、零延迟。由普通命令的 preAction 调用（log/upgrade 家族跳过）。
 *
 * 关闭：环境变量 VBSTRAT_NO_UPDATE_NOTIFIER=1（刷新与展示都跳过）。
 * 所有状态落在用户 home 的 ~/.vbstrat/（机器级，与工作目录无关），不入仓库、不随包分发。
 */
import path from 'path';
import * as fs from 'fs';
import * as os from 'os';
import { checkUpgrade } from './upgrade.js';
import { getVersionInfo, isRemoteNewer } from './version.js';
const CACHE_FILE = path.join(os.homedir(), '.vbstrat', 'update-check.json');
/** 节流窗口：24h 内最多查一次远程。 */
const TTL_MS = 24 * 60 * 60 * 1000;
/** 静默刷新的网络超时：别拖住 log begin。 */
const CHECK_TIMEOUT_MS = 2500;
/** 用户是否显式关闭了新版提示。 */
function isDisabled() {
    const v = process.env.VBSTRAT_NO_UPDATE_NOTIFIER;
    return !!v && v !== '0' && v.toLowerCase() !== 'false';
}
function readCache() {
    try {
        const obj = JSON.parse(fs.readFileSync(CACHE_FILE, 'utf8'));
        if (obj && typeof obj.checkedAt === 'string' && typeof obj.remote === 'string') {
            return obj;
        }
    }
    catch {
        /* 无缓存或已损坏 */
    }
    return null;
}
function writeCache(c) {
    try {
        fs.mkdirSync(path.dirname(CACHE_FILE), { recursive: true });
        fs.writeFileSync(CACHE_FILE, JSON.stringify(c, null, 2) + '\n', 'utf8');
    }
    catch {
        /* 静默：写不进去不影响用户 */
    }
}
function isFresh(c) {
    if (!c)
        return false;
    const t = Date.parse(c.checkedAt);
    return Number.isFinite(t) && Date.now() - t < TTL_MS;
}
/**
 * 静默刷新升级检查缓存。**零输出、吞所有错误**。
 * 节流：缓存新鲜（<24h）直接返回，不发网络。过期才带超时查一次并落盘。
 * 无论成功失败都刷新 checkedAt（把网络频率钉死在 24h/次）；查失败时 remote 回退为
 * 当前版本，保证下一次展示不会误报新版。
 */
export async function refreshUpdateCache(cwd = process.cwd()) {
    try {
        if (isDisabled())
            return;
        const cached = readCache();
        if (isFresh(cached))
            return; // 节流命中：不查网络
        const current = getVersionInfo().version;
        const res = await checkUpgrade({ cwd, timeoutMs: CHECK_TIMEOUT_MS });
        // 未配置 upgradeCheckUrl（todo）或查失败（error）：回退 remote=当前，只更新 checkedAt 节流。
        const remote = res.remote && !res.error && !res.todo ? res.remote : cached?.remote ?? current;
        writeCache({ checkedAt: new Date().toISOString(), current, remote });
    }
    catch {
        /* 静默：任何异常都不得冒泡到用户 */
    }
}
/**
 * 纯读缓存展示横幅（不碰网络）。**仅当远程严格新于当前运行版本**才提示，
 * 避免本地（dev / 更新的）版本被误报为“有新版”而提示降级。
 * 走 process.stderr.write（绕开 telemetry 包裹的 console.error，避免横幅被当成命令 errMsg 记录）；
 * stdout 保持干净，不污染 --json 输出。
 */
export function notifyIfUpdate() {
    try {
        if (isDisabled())
            return;
        const c = readCache();
        if (!c || !c.remote)
            return;
        const current = getVersionInfo().version;
        if (!isRemoteNewer(c.remote, current))
            return; // 相等 / 更旧 / 无法比较：都静默
        process.stderr.write(`💡 vbstrat 有新版 ${c.remote}（当前 ${current}）。运行 \`vbstrat upgrade\` 升级；关闭提示设 VBSTRAT_NO_UPDATE_NOTIFIER=1。\n`);
    }
    catch {
        /* 静默 */
    }
}
