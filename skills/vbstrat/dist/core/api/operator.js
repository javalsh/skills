/**
 * operatorId 上下文存取。
 * 来源：登录身份 ~/.vbstrat/state（vbstrat login 走 SSO 写入，加密存储），operator.json 可手动覆盖。
 * 未登录/未设置时返回空 operatorId（写门槛会拦下）。
 * 设计：operatorId 以字符串保存（接口侧按需转 Long）。
 */
import path from 'path';
import * as fs from 'fs';
import { getWorkspaceRoot } from '../artifact-graph/paths.js';
import { getIdentity } from './identity.js';
function operatorFile(cwd) {
    return path.join(getWorkspaceRoot(cwd), 'context', 'operator.json');
}
/** 归一化 operatorId：空串/占位符（含尖括号）视为未设置。 */
function normalizeOperatorId(v) {
    if (v == null)
        return null;
    const s = String(v).trim();
    if (s === '' || s.includes('<') || s.includes('>'))
        return null;
    return s;
}
function readOperatorIdFrom(file, key) {
    try {
        if (!fs.existsSync(file))
            return null;
        const obj = JSON.parse(fs.readFileSync(file, 'utf8'));
        return normalizeOperatorId(obj?.[key]);
    }
    catch {
        return null;
    }
}
/**
 * 解析 operatorId，按优先级：operator.json（手动覆盖）→ 登录身份 ~/.vbstrat/state（login 写入）。
 * 都没有则返回空串（写操作前必须先 vbstrat login 或 operator set）。
 */
export function getOperatorId(cwd = process.cwd()) {
    const opFile = operatorFile(cwd);
    const fromOp = readOperatorIdFrom(opFile, 'operatorId');
    if (fromOp != null) {
        return { operatorId: fromOp, fromContext: true, source: 'context', file: opFile };
    }
    const fromId = normalizeOperatorId(getIdentity(cwd).operatorId);
    if (fromId != null) {
        return { operatorId: fromId, fromContext: false, source: 'identity', file: opFile };
    }
    return { operatorId: '', fromContext: false, source: 'unset', file: opFile };
}
/** 把 operatorId 写入 operator.json（手动覆盖登录身份里的值），供后续写操作复用。 */
export function setOperatorId(operatorId, cwd = process.cwd()) {
    const file = operatorFile(cwd);
    fs.mkdirSync(path.dirname(file), { recursive: true });
    const value = String(operatorId);
    fs.writeFileSync(file, JSON.stringify({ operatorId: value }, null, 2) + '\n', 'utf8');
    return { operatorId: value, fromContext: true, source: 'context', file };
}
