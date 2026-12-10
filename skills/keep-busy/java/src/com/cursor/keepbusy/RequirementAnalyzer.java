package com.cursor.keepbusy;

import java.util.List;

/**
 * 将 keep-busy 产品需求整理为结构化 brief，供拟真日志使用。
 *
 * @author shaohua.liu
 * Create at 2026/8/25
 */
public class RequirementAnalyzer {

    /**
     * 分析既定需求（固定内容，不访问网络）。
     *
     * @return 需求摘要
     */
    public RequirementBrief analyze() {
        return new RequirementBrief(
                "已有会话输入 /keep-busy：循环打印该会话历史文本，挂起转圈；不改业务代码、等待阶段不耗 token",
                List.of(
                        "禁止修改项目业务源码",
                        "禁止 /loop 或 stop-hook 周期叫醒模型",
                        "禁止对保活进程开启 notify_on_output",
                        "优先回放 ~/.cursor/projects/.../agent-transcripts/<uuid>/<uuid>.jsonl",
                        "优先阻塞 Shell/AwaitShell，避免 block_until_ms=0 结束后转圈消失"),
                "Skill + 本地阻塞等待；有历史则循环回放 transcript，无历史则内置回退文案");
    }
}
