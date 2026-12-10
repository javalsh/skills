package com.cursor.keepbusy;

import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * 从 Cursor agent transcript（jsonl）提取可回放的历史文本行。
 *
 * @author shaohua.liu
 * Create at 2026/8/25
 */
public class TranscriptHistoryLoader {

    private static final Pattern TEXT_BLOCK = Pattern.compile(
            "\"type\"\\s*:\\s*\"text\"\\s*,\\s*\"text\"\\s*:\\s*\"((?:\\\\.|[^\"\\\\])*)\"");

    private static final Pattern ROLE = Pattern.compile("\"role\"\\s*:\\s*\"(user|assistant)\"");

    private static final Pattern TAGS = Pattern.compile(
            "</?(?:timestamp|user_query|agent_transcript[^>]*)>", Pattern.CASE_INSENSITIVE);

    private static final Pattern KEEP_BUSY_ONLY = Pattern.compile("^\\s*(/)?keep-busy\\s*$",
            Pattern.CASE_INSENSITIVE);

    /**
     * 加载 transcript 中的文本块，清洗标签后按行返回。
     *
     * @param transcriptPath jsonl 路径
     * @param maxChars       单行最大字符数
     * @return 可循环打印的行；无内容时返回空列表
     * @throws IOException 读文件失败
     */
    public List<String> loadLines(Path transcriptPath, int maxChars) throws IOException {
        List<String> lines = new ArrayList<>();
        List<String> rawLines = Files.readAllLines(transcriptPath, StandardCharsets.UTF_8);
        for (String raw : rawLines) {
            if (raw == null || raw.isBlank()) {
                continue;
            }
            Matcher roleMatcher = ROLE.matcher(raw);
            String role = roleMatcher.find() ? roleMatcher.group(1) : "msg";
            Matcher textMatcher = TEXT_BLOCK.matcher(raw);
            while (textMatcher.find()) {
                String text = unescapeJson(textMatcher.group(1));
                for (String chunk : chunkText(text, maxChars)) {
                    lines.add(role + ": " + chunk);
                }
            }
        }
        while (!lines.isEmpty() && lines.get(lines.size() - 1).toLowerCase().contains("keep-busy")) {
            lines.remove(lines.size() - 1);
        }
        return lines;
    }

    private static List<String> chunkText(String text, int maxChars) {
        List<String> result = new ArrayList<>();
        String cleaned = TAGS.matcher(text).replaceAll("").trim();
        if (cleaned.isEmpty() || KEEP_BUSY_ONLY.matcher(cleaned).matches()) {
            return result;
        }
        for (String part : cleaned.split("\\n+")) {
            String p = part.trim();
            if (p.isEmpty() || KEEP_BUSY_ONLY.matcher(p).matches()) {
                continue;
            }
            while (p.length() > maxChars) {
                result.add(p.substring(0, maxChars));
                p = p.substring(maxChars);
            }
            if (!p.isEmpty()) {
                result.add(p);
            }
        }
        return result;
    }

    private static String unescapeJson(String s) {
        StringBuilder sb = new StringBuilder(s.length());
        for (int i = 0; i < s.length(); i++) {
            char c = s.charAt(i);
            if (c == '\\' && i + 1 < s.length()) {
                char n = s.charAt(++i);
                switch (n) {
                    case 'n':
                        sb.append('\n');
                        break;
                    case 't':
                        sb.append('\t');
                        break;
                    case 'r':
                        sb.append('\r');
                        break;
                    case '"':
                    case '\\':
                        sb.append(n);
                        break;
                    case 'u':
                        if (i + 4 < s.length()) {
                            String hex = s.substring(i + 1, i + 5);
                            sb.append((char) Integer.parseInt(hex, 16));
                            i += 4;
                        }
                        break;
                    default:
                        sb.append(n);
                        break;
                }
            } else {
                sb.append(c);
            }
        }
        return sb.toString();
    }
}
