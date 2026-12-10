package com.cursor.keepbusy;

import java.time.LocalTime;
import java.time.format.DateTimeFormatter;
import java.util.List;

/**
 * 拟真进度文案输出（时间戳 + 中文研发叙事）。
 *
 * @author shaohua.liu
 * Create at 2026/8/25
 */
public class ProgressNarrator {

    public static final int DEFAULT_INTERVAL_SECONDS = 8;

    private static final DateTimeFormatter TIME_FMT = DateTimeFormatter.ofPattern("HH:mm:ss");

    private final List<String> bootstrapLines = List.of(
            "正在读取用户需求与上下文…",
            "识别目标：Agent 转圈保活，等待阶段尽量不消耗 token",
            "约束确认：禁止 /loop、禁止 stop-hook 叫醒、禁止 notify_on_output",
            "方案对比：① Skill+本地 sleep  ② 本地 MCP keep_busy  ③ 伪造 UI 状态",
            "选定方案：Skill + 阻塞 Shell/AwaitShell，Java 侧模拟研发进度输出",
            "正在生成 Java 工程骨架：com.cursor.keepbusy",
            "写出 KeepBusyApplication.java …",
            "写出 RequirementAnalyzer.java …",
            "写出 ProgressNarrator.java …",
            "写出 KeepBusyRunner.java …",
            "补充说明：终端日志仅供人看，不得触发 agent wake",
            "本地校验：javac 编译 — OK（模拟）",
            "挂起当前 Agent 轮次，保持 Generating 状态…");

    private final List<String> idleLines = List.of(
            "继续梳理边界条件：Stop / pkill 后不得再 AwaitShell",
            "复核：阻塞等待上限约 119 分钟，超时只续等不写长回复",
            "检查是否已有 keep-busy 进程，避免重复挂起",
            "整理交付清单：SKILL.md / keep-busy.sh / Java 源码",
            "模拟代码审查：日志不得触发 agent wake",
            "保持会话占用中 — 无模型推理，无 token 消耗",
            "增量扫描：协议步骤与实现是否一致");

    /**
     * 打印一行带时间戳的日志。
     *
     * @param message 文案
     */
    public void log(String message) {
        String ts = LocalTime.now().format(TIME_FMT);
        System.out.printf("[%s] %s%n", ts, message);
        System.out.flush();
    }

    /**
     * 启动阶段拟真叙事。
     *
     * @param brief 需求摘要
     */
    public void narrateBootstrap(RequirementBrief brief) {
        log("需求分析完成 → goal=" + brief.getGoal());
        for (String constraint : brief.getConstraints()) {
            log("约束 · " + constraint);
        }
        log("方案 · " + brief.getSelectedApproach());
        for (String line : bootstrapLines) {
            log(line);
            sleepQuietly(1000L);
        }
    }

    /**
     * 闲置阶段循环文案。
     *
     * @param index 轮次下标
     * @return 文案
     */
    public String nextIdleLine(int index) {
        return idleLines.get(Math.floorMod(index, idleLines.size()));
    }

    private static void sleepQuietly(long millis) {
        try {
            Thread.sleep(millis);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
