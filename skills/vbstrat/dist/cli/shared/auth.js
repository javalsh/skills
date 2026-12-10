/**
 * CLI 共享鉴权函数：自动登录、权限校验。
 */
import { ensureLoggedIn, checkVibeSkillPermission } from '../../core/api/index.js';
import { printHostsResult } from './utils.js';
export async function autoLogin(json) {
    const r = await ensureLoggedIn({
        onPrompt: ({ ssoUrl, callbackUrl, hosts }) => {
            if (json)
                return;
            console.log('检测到未登录，正在发起 SSO 登录…');
            printHostsResult(hosts);
            console.log(`  回调地址(service): ${callbackUrl}`);
            console.log(`  SSO 登录: ${ssoUrl}`);
            console.log('  已尝试打开浏览器，请完成登录…');
        },
    });
    if (r.ok) {
        if (!json && !r.alreadyLoggedIn) {
            console.log(`✓ 登录成功，operatorId=${r.identity?.operatorId}，继续操作…`);
        }
        return true;
    }
    if (json) {
        console.log(JSON.stringify({ error: `登录失败: ${r.error}` }, null, 2));
    }
    else {
        console.error(`登录失败，已中止写操作: ${r.error}`);
    }
    return false;
}
export async function ensureAuth(json) {
    const loginOk = await autoLogin(json);
    if (!loginOk)
        return false;
    const perm = await checkVibeSkillPermission();
    if (perm.hasPermission)
        return true;
    const errMsg = perm.error
        ? `权限校验失败（${perm.error}），请重试或联系管理员开通权限`
        : '没有权限，请联系管理员开通权限';
    if (json) {
        console.log(JSON.stringify({ error: errMsg }, null, 2));
    }
    else {
        console.error(errMsg);
    }
    return false;
}
