import { getIdentity, setIdentity, clearIdentity, resolveIdentityByErp, checkWriteGate, } from '../../core/api/index.js';
import { out, printVibeSkillStatus } from '../shared/utils.js';
export function registerIdentityCommand(program) {
    const identity = program
        .command('identity')
        .description('操作身份：确认 ERP 账号（创建/修改类写操作的前置门槛）');
    identity
        .command('set')
        .description('确认操作人 ERP 账号；接口就绪时按 ERP 解析 username/operatorId 并缓存')
        .requiredOption('--erp <account>', '操作人 ERP 账号')
        .option('--json', '结构化输出')
        .action(async (opts) => {
        const resolved = await resolveIdentityByErp(opts.erp);
        const patch = { erp: opts.erp };
        if (resolved.available && resolved.identity) {
            Object.assign(patch, resolved.identity);
        }
        const id = setIdentity(patch);
        const gate = checkWriteGate();
        out(!!opts.json, { identity: id, resolve: resolved, gate }, () => {
            console.log(`已确认操作身份: ERP=${id.erp}`);
            if (resolved.todo) {
                console.log(`  凭据解析: ${resolved.todo}`);
            }
            else if (resolved.error) {
                console.log(`  凭据解析失败: ${resolved.error}（仅记录 ERP，凭据请走 vbstrat login 获取）`);
            }
            else if (resolved.identity) {
                console.log(`  已解析并缓存凭据: operatorId=${resolved.identity.operatorId ?? '?'}`);
            }
            console.log(gate.allowed ? '  ✓ 登录/凭据: 已就绪' : '  ✗ 登录/凭据: 未就绪:');
            if (!gate.allowed)
                gate.reasons.forEach((r) => console.log(`    - ${r}`));
            printVibeSkillStatus(id);
        });
    });
    identity
        .command('get')
        .description('查看当前操作身份与skill能力权限状态')
        .option('--json', '结构化输出')
        .action((opts) => {
        const id = getIdentity();
        const gate = checkWriteGate();
        out(!!opts.json, { identity: id, gate }, () => {
            if (!id.erp) {
                console.log('当前未确认操作身份。使用skill能力前请先：vbstrat login（或 vbstrat identity set --erp <ERP账号>）');
                return;
            }
            console.log(`操作身份: ERP=${id.erp}`);
            if (id.operatorId)
                console.log(`  已缓存凭据: operatorId=${id.operatorId}`);
            console.log(gate.allowed ? '  ✓ 登录/凭据: 已就绪' : '  ✗ 登录/凭据: 未就绪:');
            if (!gate.allowed)
                gate.reasons.forEach((r) => console.log(`    - ${r}`));
            printVibeSkillStatus(id);
        });
    });
    identity
        .command('clear')
        .description('清除当前操作身份')
        .option('--json', '结构化输出')
        .action((opts) => {
        const res = clearIdentity();
        out(!!opts.json, res, () => console.log(res.cleared ? `已清除操作身份: ${res.file}` : '当前无操作身份，无需清除'));
    });
}
