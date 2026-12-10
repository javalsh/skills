import { getProdQuotaStatus, grantProdQuota, PROD_QUOTA_MAX } from '../../core/api/index.js';
import { out, fail } from '../shared/utils.js';
export function registerProdApproveCommand(program) {
    program
        .command('prod-approve')
        .description(`签发 actuator prod 调用配额票据（单票≤${PROD_QUOTA_MAX} 次、有效期 15 分钟、新票覆盖旧票）`)
        .option('--count <n>', `本批允许的 prod 调用次数（1..${PROD_QUOTA_MAX}）`)
        .option('--note <text>', '备注')
        .option('--status', '只查看当前票据状态')
        .option('--json', '结构化输出')
        .action((opts) => {
        if (opts.status || !opts.count) {
            const st = getProdQuotaStatus();
            return out(!!opts.json, st, () => {
                if (!st.exists)
                    return console.log('无 prod 配额票据。签发: vbstrat prod-approve --count <N>');
                const t = st.ticket;
                console.log(`票据: 签发于 ${t.grantedAt}，总额 ${t.total}，已用 ${t.used}，剩余 ${st.remaining}${st.expired ? '（已过期）' : `，${st.expiresAt} 过期`}${t.note ? `，备注: ${t.note}` : ''}`);
            });
        }
        const n = Number(opts.count);
        if (!Number.isInteger(n) || n < 1 || n > PROD_QUOTA_MAX) {
            return fail(!!opts.json, `--count 需为 1..${PROD_QUOTA_MAX} 的整数`);
        }
        const ticket = grantProdQuota(n, opts.note);
        out(!!opts.json, { ok: true, ticket }, () => {
            console.log(`✓ prod 已放行 ${ticket.total} 次`);
        });
    });
}
