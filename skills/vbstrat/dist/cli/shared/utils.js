/**
 * CLI 共享工具函数：输出、格式化等。
 */
/** 统一输出：--json 打印 JSON，否则打印人类可读文本 */
export function out(json, data, human) {
    if (json) {
        console.log(JSON.stringify(data, null, 2));
    }
    else {
        human();
    }
}
export function fail(json, message) {
    if (json) {
        console.log(JSON.stringify({ error: message }, null, 2));
    }
    else {
        console.error(`错误: ${message}`);
    }
    process.exit(1);
}
/** 打印 hosts 自动映射结果（人类可读模式）。失败时给手动指引。 */
export function printHostsResult(h) {
    if (!h || h.skipped)
        return;
    if (h.alreadyMapped) {
        console.log(`  hosts: ${h.host} → 127.0.0.1 已就位`);
    }
    else if (h.added) {
        console.log(`  hosts: 已自动写入 ${h.host} → 127.0.0.1`);
    }
    else if (!h.ok) {
        console.log(`  hosts: 自动映射失败（${h.error ?? '未知'}）`);
        if (h.manualHint)
            console.log('  ' + h.manualHint.replace(/\n/g, '\n  '));
    }
}
/** 预定义下载结果的人类可读摘要 */
export function formatPredefinedSummary(p) {
    if (p.total === 0)
        return '预定义: 无引用';
    const nested = p.maxDepth && p.maxDepth > 0 ? `，含 ${p.maxDepth} 层嵌套引用` : '';
    const fb = p.fellBackToLatest && p.fellBackToLatest > 0
        ? `，其中 ${p.fellBackToLatest} 个引用版历史已缺失、已回退最新版`
        : '';
    if (p.failed === 0)
        return `预定义: 全部 ${p.total} 个下载成功${nested}${fb}`;
    return `预定义: ${p.ok}/${p.total} 个成功，${p.failed} 个失败${nested}${fb}`;
}
/** 渲染 Vibe Skill 使用权限状态 */
export function printVibeSkillStatus(id) {
    if (id.hasVibeSkill === undefined) {
        console.log('  ? Vibe Skill 权限: 未校验（下次执行受控命令时自动校验）');
        return;
    }
    const when = id.vibeSkillCheckedAt
        ? `（校验于 ${id.vibeSkillCheckedAt}）`
        : '';
    if (id.hasVibeSkill) {
        console.log(`  ✓ Vibe Skill 权限: 有权限${when}；权限有变请重新 vbstrat login 刷新`);
    }
    else {
        console.log(`  ✗ Vibe Skill 权限: 无权限${when}，请联系管理员开通后重新 vbstrat login`);
    }
}
/** 把对象 JSON 缩进打印，每行再加 pad 个空格前缀 */
export function printIndented(obj, pad) {
    const prefix = ' '.repeat(pad);
    return JSON.stringify(obj, null, 2)
        .split('\n')
        .map((l) => prefix + l)
        .join('\n');
}
