/**
 * 版本号。真值在 knowledge/version.json，由 pack-skill.sh / install-skill.sh 构建期写入
 * （格式 0.1.0-<YYYYMMDD>-<shortsha>）。源码目录里是占位 "0.1.0-dev"。
 * CLI --version 与 upgrade 命令都读这里，单一真相源。
 */
import path from 'path';
import * as fs from 'fs';
import { getKnowledgeDir } from '../artifact-graph/paths.js';
const FALLBACK = '0.1.0-unknown';
/** 读 knowledge/version.json；缺失/损坏回退到占位串（绝不抛，--version 必须能出东西） */
export function getVersionInfo() {
    try {
        const f = path.join(getKnowledgeDir(), 'version.json');
        const obj = JSON.parse(fs.readFileSync(f, 'utf8'));
        if (obj && typeof obj.version === 'string' && obj.version) {
            return { version: obj.version, buildAt: obj.buildAt || undefined, gitSha: obj.gitSha || undefined };
        }
    }
    catch {
        /* 落到 fallback */
    }
    return { version: FALLBACK };
}
/** 只取版本串，给 commander .version() 用 */
export function getVersion() {
    return getVersionInfo().version;
}
/**
 * 比较两个版本串：a<b 返回 -1，a==b 返回 0，a>b 返回 1，无法解析返回 null。
 * 版本形如 "0.1.5-20260729-38a1712" / "0.1.0-dev" / "0.1.3"。
 * 规则：先比数字主干 x.y.z（缺位补 0）；主干相等再比 8 位日期段（无日期视为 0，最旧）；末尾 sha 忽略。
 * 用于「远程是否严格更新」判定，避免本地(dev/更新)版本被误报为“有新版”而提示降级。
 */
export function compareVersions(a, b) {
    const parse = (v) => {
        if (typeof v !== 'string')
            return null;
        const core = v.match(/^\d+(?:\.\d+)*/); // 主干数字，如 0.1.5
        if (!core)
            return null;
        const nums = core[0].split('.').map((n) => Number(n));
        const dateM = v.match(/-(\d{8})(?:-|$)/); // 8 位日期段 -YYYYMMDD-sha / -YYYYMMDD
        return { nums, date: dateM ? Number(dateM[1]) : 0 };
    };
    const pa = parse(a);
    const pb = parse(b);
    if (!pa || !pb)
        return null;
    const len = Math.max(pa.nums.length, pb.nums.length);
    for (let i = 0; i < len; i++) {
        const x = pa.nums[i] ?? 0;
        const y = pb.nums[i] ?? 0;
        if (x !== y)
            return x < y ? -1 : 1;
    }
    if (pa.date !== pb.date)
        return pa.date < pb.date ? -1 : 1;
    return 0;
}
/** 远程版本是否「严格新于」当前版本（无法可靠比较时保守返回 false，不误报）。 */
export function isRemoteNewer(remote, current) {
    return compareVersions(remote, current) === 1;
}
