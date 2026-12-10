import { getProposeCommand } from './workflows/propose.js';
import { getApplyCommand } from './workflows/apply.js';
import { getVerifyCommand } from './workflows/verify.js';
import { getMergeCommand } from './workflows/merge.js';
import { getHelpCommand } from './workflows/help.js';
/** 全部工作流命令内容。数组顺序 = 推荐使用顺序（help 作为导览入口放最后）。 */
export function getAllCommands() {
    return [
        getProposeCommand(),
        getApplyCommand(),
        getVerifyCommand(),
        getMergeCommand(),
        getHelpCommand(),
    ];
}
/** 核心工作流主线的推荐顺序（不含 help 导览入口） */
export const WORKFLOW_ORDER = ['propose', 'apply', 'verify', 'merge'];
export { getProposeCommand, getApplyCommand, getVerifyCommand, getMergeCommand, getHelpCommand };
