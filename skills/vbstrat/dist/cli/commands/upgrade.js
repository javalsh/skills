import * as readline from 'readline';
import { checkUpgrade, doUpgrade, getVersionInfo, refreshUpdateCache } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerUpgradeCommand(program) {
    program
        .command('upgrade')
        .description('检查/安装 vbstrat 新版（从 config.upgradeCheckUrl 拉取，默认保留你的 config.json）')
        .option('--check', '只检查有无新版，不安装')
        .option('--yes', '发现新版直接安装，不再询问（适合脚本）')
        .option('--overwrite-config', '连 config.json 也用新包覆盖（默认保留本地 config）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const chk = await checkUpgrade();
        if (opts.check || !chk.hasUpdate || chk.todo || chk.error) {
            out(!!opts.json, chk, () => {
                if (chk.todo)
                    return console.log(`TODO: ${chk.todo}`);
                if (chk.error)
                    return console.log(`检查失败: ${chk.error}`);
                console.log(`当前版本: ${chk.current}`);
                console.log(`最新版本: ${chk.remote}${chk.remoteBuildAt ? `（${chk.remoteBuildAt}）` : ''}`);
                console.log(chk.hasUpdate ? `→ 有新版可升级，跑 vbstrat upgrade 安装` : `✓ 已是最新版`);
            });
            return;
        }
        console.log(`发现新版: ${chk.current} → ${chk.remote}${chk.remoteBuildAt ? `（${chk.remoteBuildAt}）` : ''}`);
        console.log(`将下载 ${chk.zipUrl} 覆盖安装（${opts.overwriteConfig ? '含' : '保留'} config.json）。`);
        if (!opts.yes && !opts.json) {
            if (process.stdin.isTTY) {
                const rl = readline.createInterface({ input: process.stdin, output: process.stdout });
                const answer = await new Promise((resolve) => {
                    rl.question('确认升级？[Y/n] ', resolve);
                });
                rl.close();
                if (answer.toLowerCase() !== 'y' && answer !== '') {
                    console.log('已取消。');
                    return;
                }
            }
            else {
                console.log(`确认安装请加 --yes 重跑：vbstrat upgrade --yes${opts.overwriteConfig ? ' --overwrite-config' : ''}`);
                return;
            }
        }
        const res = await doUpgrade({ keepConfig: !opts.overwriteConfig, check: chk });
        out(!!opts.json, res, () => {
            if (res.todo)
                return console.log(`TODO: ${res.todo}`);
            if (res.error)
                return console.log(`升级失败: ${res.error}`);
            console.log(`✓ 已升级 ${res.from} → ${res.to}`);
            console.log(`  安装目录: ${res.installedTo}`);
            if (res.syncedTools && res.syncedTools.length > 0) {
                console.log(`  已同步工具: ${res.syncedTools.join(', ')}`);
            }
            console.log(`  config.json: ${res.keptConfig ? '已保留本地配置' : '已用新包覆盖'}`);
            console.log(`  重启 AI 工具会话即加载新版。`);
        });
    });
    program
        .command('check-update')
        .description('检测 vbstrat 新版（24h 节流，每天仅首查发网络请求）。供 AI 对话启动时静默调用')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const current = getVersionInfo().version;
        try {
            await refreshUpdateCache();
        }
        catch { /* 网络不通不报错 */ }
        if (opts.json) {
            const chk = await checkUpgrade({ timeoutMs: 2500 }).catch(() => ({
                available: false, current, error: '网络不通，跳过版本检查',
            }));
            console.log(JSON.stringify({
                current,
                remote: 'remote' in chk ? chk.remote ?? current : current,
                hasUpdate: 'hasUpdate' in chk ? !!chk.hasUpdate : false,
                message: chk.hasUpdate
                    ? `vbstrat 有新版 ${chk.remote}（当前 ${current}）。运行 vbstrat upgrade 升级`
                    : chk.error ?? '已是最新版',
            }));
        }
    });
}
