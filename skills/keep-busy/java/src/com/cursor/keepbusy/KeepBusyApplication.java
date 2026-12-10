package com.cursor.keepbusy;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.List;

/**
 * Keep-busy 入口：优先循环回放当前会话 transcript 历史文本；无历史则拟真回退。
 *
 * <p>不修改业务代码；终端输出禁止搭配 notify_on_output，以免唤醒模型耗 token。</p>
 *
 * @author shaohua.liu
 * Create at 2026/8/25
 */
public final class KeepBusyApplication {

    private KeepBusyApplication() {
    }

    /**
     * 启动保活循环。
     *
     * <p>参数：</p>
     * <ul>
     *   <li>可选 {@code --transcript PATH}</li>
     *   <li>可选 {@code --interval SEC}（默认 3）</li>
     * </ul>
     *
     * @param args 命令行参数
     * @throws Exception 启动失败
     */
    public static void main(String[] args) throws Exception {
        Path transcript = null;
        int intervalSeconds = 3;
        int maxChars = 240;
        for (int i = 0; i < args.length; i++) {
            if ("--transcript".equals(args[i]) && i + 1 < args.length) {
                transcript = Path.of(args[++i]);
            } else if ("--interval".equals(args[i]) && i + 1 < args.length) {
                intervalSeconds = Integer.parseInt(args[++i]);
            } else if ("--max-chars".equals(args[i]) && i + 1 < args.length) {
                maxChars = Integer.parseInt(args[++i]);
            } else if (!args[i].startsWith("-")) {
                intervalSeconds = Integer.parseInt(args[i]);
            }
        }

        List<String> history = List.of();
        if (transcript != null && Files.isRegularFile(transcript)) {
            history = new TranscriptHistoryLoader().loadLines(transcript, maxChars);
        }

        RequirementBrief brief = new RequirementAnalyzer().analyze();
        ProgressNarrator narrator = new ProgressNarrator();
        KeepBusyRunner runner = new KeepBusyRunner(narrator, brief);
        runner.run(intervalSeconds, history);
    }
}
