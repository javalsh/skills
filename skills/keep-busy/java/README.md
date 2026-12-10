# Keep Busy — Java

与 `scripts/keep-busy.sh` 同等行为：

- 有 transcript → 循环回放该会话历史文本
- 无历史 → 内置拟真文案
- 阻塞进程挂起 Agent 轮次（不要开 notify_on_output）

## 编译

```bash
OUT="$HOME/.cursor/skills/keep-busy/java/out"
SRC="$HOME/.cursor/skills/keep-busy/java/src"
mkdir -p "$OUT"
javac -encoding UTF-8 -d "$OUT" $(find "$SRC" -name '*.java')
```

## 运行

```bash
# 回放指定会话历史
java -cp "$HOME/.cursor/skills/keep-busy/java/out" com.cursor.keepbusy.KeepBusyApplication \
  --transcript "$HOME/.cursor/projects/<slug>/agent-transcripts/<uuid>/<uuid>.jsonl" \
  --interval 3

# 无 transcript 时回退内置文案
java -cp "$HOME/.cursor/skills/keep-busy/java/out" com.cursor.keepbusy.KeepBusyApplication --interval 5
```

bash 脚本环境变量：`KEEP_BUSY_TRANSCRIPT`、`KEEP_BUSY_INTERVAL`（默认 3）、`KEEP_BUSY_MAX_CHARS`。
