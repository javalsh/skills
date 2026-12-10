/**
 * 路径解析：定位包根、schema 目录、knowledge 目录、配置、策略工作区。
 * 包根 = 含 package.json 的 vbstrat 安装目录；
 * 工作区 = 用户项目下的 vbstrat/ 目录（拉取/创建的策略落在 strategies/）。
 */
import path from 'path';
import * as fs from 'fs';
import { fileURLToPath } from 'url';
const __dirname = path.dirname(fileURLToPath(import.meta.url));
/** vbstrat 包安装根目录（dist 的上两级） */
export function getPackageRoot() {
    // dist/core/artifact-graph -> 包根
    return path.resolve(__dirname, '..', '..', '..');
}
/** knowledge 静态知识目录 */
export function getKnowledgeDir() {
    return path.join(getPackageRoot(), 'knowledge');
}
/** 包内默认 config.json 路径 */
export function getPackageConfigPath() {
    return path.join(getPackageRoot(), 'config.json');
}
/** 用户项目下的 vbstrat 工作区根目录 */
export function getWorkspaceRoot(cwd = process.cwd()) {
    return path.join(cwd, 'vbstrat');
}
/** 拉取/创建的策略落盘目录 */
export function getStrategiesRoot(cwd = process.cwd()) {
    return path.join(getWorkspaceRoot(cwd), 'strategies');
}
/** actuate 响应自动保存目录（按 businessType 分）*/
export function getResponseDir(businessType, cwd = process.cwd()) {
    return path.join(getWorkspaceRoot(cwd), 'response', businessType);
}
/** 请求体保存目录（按 businessType 分文件夹；online-request --out / AI 构造的调试请求体统一落这里）*/
export function getRequestDir(businessType, cwd = process.cwd()) {
    const base = path.join(getWorkspaceRoot(cwd), 'request');
    return businessType ? path.join(base, businessType) : base;
}
/**
 * 读取 config.json：优先用户项目 vbstrat/config.json，回退包内 config.json。
 */
export function loadConfig(cwd = process.cwd()) {
    const candidates = [
        path.join(getWorkspaceRoot(cwd), 'config.json'),
        getPackageConfigPath(),
    ];
    for (const p of candidates) {
        if (fs.existsSync(p)) {
            return JSON.parse(fs.readFileSync(p, 'utf8'));
        }
    }
    throw new Error(`config.json not found in: ${candidates.join(', ')}`);
}
