import { loginWithToken, startSsoLogin, ensureCallbackHostMapped, checkVibeSkillPermission, checkWriteGate, } from '../../core/api/index.js';
import { out, printHostsResult } from '../shared/utils.js';
export function registerLoginCommand(program) {
    program
        .command('login')
        .description('SSO 登录：自动配 hosts→开浏览器→登录→回调自动写身份（回调主机 vbstrat-local.zhaopin.com）')
        .option('--token <token>', 'cookie 拿不到时兜底：直接传 INNER_AUTHENTICATION 值（隐藏选项）')
        .option('--no-open', '不自动打开浏览器，只打印 SSO URL（用户自己点）')
        .option('--no-hosts', '不自动修改 hosts（已自己配好 / CI 环境）')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        if (opts.token) {
            const res = await loginWithToken(opts.token);
            out(!!opts.json, res, async () => {
                if (!res.available)
                    return console.log(res.error ?? '登录未就绪');
                if (res.error)
                    return console.log(`登录失败: ${res.error}`);
                const u = res.user ?? {};
                console.log(`登录成功: ${u.cnName ?? ''}（loginName=${u.loginName}, empId=${u.empId}）`);
                console.log(`  operatorId=${res.identity?.operatorId}  username=${res.identity?.username}`);
                const perm = await checkVibeSkillPermission();
                console.log(perm.hasPermission ? '  ✓ Vibe Skill 权限: 有权限' : '  ✗ Vibe Skill 权限: 无权限（请联系管理员开通）');
                if (perm.error)
                    console.log(`    （${perm.error}）`);
                const gate = checkWriteGate();
                console.log(gate.allowed ? '  ✓ 登录/凭据: 已就绪' : '  ✗ 登录/凭据: 未就绪 - ' + gate.reasons.join('; '));
            });
            return;
        }
        const hosts = opts.hosts === false ? undefined : await ensureCallbackHostMapped();
        const handle = startSsoLogin({ openBrowserUrl: opts.open !== false });
        if (!opts.json) {
            console.log('已启动 SSO 登录回调服务。');
            printHostsResult(hosts);
            console.log(`  回调地址(service): ${handle.callbackUrl}`);
            console.log(`  SSO 登录: ${handle.ssoUrl}`);
            console.log(opts.open !== false ? '  已尝试打开浏览器，请完成登录…' : '  请手动打开上面的 SSO 登录 URL…');
            console.log('  Ctrl+C 中止。');
        }
        try {
            const res = await handle.complete;
            out(!!opts.json, res, async () => {
                if (res.error)
                    return console.log(`登录失败: ${res.error}`);
                const u = res.user ?? {};
                console.log(`✓ 登录成功: ${u.cnName ?? ''}（loginName=${u.loginName}, empId=${u.empId}）`);
                console.log(`  operatorId=${res.identity?.operatorId}  username=${res.identity?.username}`);
                const perm = await checkVibeSkillPermission();
                console.log(perm.hasPermission ? '  ✓ Vibe Skill 权限: 有权限' : '  ✗ Vibe Skill 权限: 无权限（请联系管理员开通）');
                if (perm.error)
                    console.log(`    （${perm.error}）`);
                const gate = checkWriteGate();
                console.log(gate.allowed ? '  ✓ 登录/凭据: 已就绪' : '  ✗ 登录/凭据: 未就绪 - ' + gate.reasons.join('; '));
            });
        }
        finally {
            handle.close();
        }
    });
}
