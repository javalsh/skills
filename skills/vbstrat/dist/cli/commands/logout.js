import { clearIdentity } from '../../core/api/index.js';
import { out } from '../shared/utils.js';
export function registerLogoutCommand(program) {
    program
        .command('logout')
        .description('退出登录：清除本地身份凭据（加密身份文件）')
        .option('--json', '结构化输出')
        .action((opts) => {
        const res = clearIdentity();
        out(!!opts.json, res, () => console.log(res.cleared ? `已退出登录: ${res.file}` : '当前未登录，无需退出'));
    });
}
