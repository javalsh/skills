package com.cursor.keepbusy;

import java.util.List;

/**
 * 保活运行器：有历史则循环回放；否则先拟真叙事再闲置循环。
 *
 * @author shaohua.liu
 * Create at 2026/8/25
 */
public class KeepBusyRunner {

    private final ProgressNarrator narrator;

    private final RequirementBrief brief;

    /**
     * @param narrator 进度输出
     * @param brief    需求摘要
     */
    public KeepBusyRunner(ProgressNarrator narrator, RequirementBrief brief) {
        this.narrator = narrator;
        this.brief = brief;
    }

    /**
     * 运行保活循环，正常情况下不会返回。
     *
     * @param intervalSeconds 打印间隔秒数
     * @param historyLines    历史回放行；空则走内置拟真文案
     */
    public void run(int intervalSeconds, List<String> historyLines) {
        if (intervalSeconds <= 0) {
            throw new IllegalArgumentException("intervalSeconds must be positive");
        }
        List<String> loopLines;
        if (historyLines != null && !historyLines.isEmpty()) {
            narrator.log("历史回放模式 · lines=" + historyLines.size());
            loopLines = historyLines;
        } else {
            narrator.narrateBootstrap(brief);
            loopLines = List.of(
                    "继续梳理边界条件：Stop / pkill 后不得再 AwaitShell",
                    "复核：阻塞等待上限约 119 分钟，超时只续等不写长回复",
                    "保持会话占用中 — 无模型推理，无 token 消耗",
                    "无历史 transcript 时使用内置回退文案");
        }
        narrator.log("进入循环打印（间隔 " + intervalSeconds + "s）。不修改代码、不唤醒模型。");
        int i = 0;
        while (!Thread.currentThread().isInterrupted()) {
            narrator.log(loopLines.get(Math.floorMod(i, loopLines.size())));
            i++;
            sleepSeconds(intervalSeconds);
        }
    }

    /**
     * 兼容旧入口：无历史回放。
     *
     * @param intervalSeconds 间隔秒数
     */
    public void run(int intervalSeconds) {
        run(intervalSeconds, List.of());
    }

    private static void sleepSeconds(int seconds) {
        try {
            Thread.sleep(seconds * 1000L);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
