import { getIdentity, hasRealCreds, checkVibeSkillPermission, checkWriteGate } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerAuthCommand(program) {
    const auth = program.command('auth').description('鉴权状态管理（登录 + 权限）');
    auth
        .command('status')
        .description('检查当前登录状态与 Vibe Skill 使用权限')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const identity = getIdentity();
        const loggedIn = hasRealCreds();
        let permResult = { hasPermission: false, cached: false, error: '未登录' };
        if (loggedIn) {
            permResult = await checkVibeSkillPermission();
        }
        const writeGate = checkWriteGate();
        out(!!opts.json, { identity, loggedIn, permission: permResult, writeGate }, () => {
            console.log('=== 鉴权状态 ===');
            if (!loggedIn) {
                console.log('登录状态: ✗ 未登录');
                console.log('  请先运行: vbstrat login');
                return;
            }
            console.log(`登录状态: ✓ 已登录`);
            console.log(`  ERP: ${identity.erp ?? '?'}`);
            console.log(`  operatorId: ${identity.operatorId ?? '?'}`);
            console.log('\nVibe Skill 权限:');
            if (permResult.hasPermission) {
                console.log(`  ✓ 有权限${permResult.cached ? '（缓存）' : '（已验证）'}`);
            }
            else {
                console.log('  ✗ 无权限');
                if (permResult.error) {
                    console.log(`  错误: ${permResult.error}`);
                }
                else {
                    console.log('  请联系管理员开通 Vibe Skill 使用权限');
                }
            }
            console.log('\n登录/凭据门槛:');
            console.log(writeGate.allowed ? '  ✓ 已就绪' : '  ✗ 未就绪');
            if (!writeGate.allowed) {
                writeGate.reasons.forEach((r) => console.log(`    - ${r}`));
            }
        });
    });
}
