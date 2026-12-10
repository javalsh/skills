---
name: bilibili-video-summary
description: 总结 B 站（bilibili.com）视频内容。当用户给出 B 站视频链接或 BV 号，要求「总结/概括/讲讲这个视频」「这个视频讲了什么」时使用。适用于无字幕视频——通过 playurl 接口下载音频流，再用本地 faster-whisper 转写，最后产出结构化总结。触发词：B站、哔哩哔哩、bilibili、BV号、视频总结。
agent_created: true
---

# B 站视频内容总结

## 适用场景

用户给出 `https://www.bilibili.com/video/BVxxxx` 链接或 BV 号，要求总结视频内容。

**关键前提**：很多 B 站视频没有官方字幕，`subtitle.list` 为空，`x/web-interface/view/conclusion/get`（AI 总结）接口需要登录态（返回 `-403 访问权限不足`）。因此**默认走「下载音频 + 本地转写」路线**，不要在这两个接口上浪费时间。

## 标准流程

### 第 1 步：获取视频元信息

```bash
curl -s "https://api.bilibili.com/x/web-interface/view?bvid=<BV号>" \
  -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36" \
  -o /tmp/v.json
```

从 `data` 中取：`title`、`desc`、`owner.name`（UP 主）、`duration`（秒）、`cid`、`stat`（播放/点赞/收藏）、`pubdate`、`ugc_season`（所属合集及全部集数）。

注意：`pubdate` 是 Unix 时间戳，用 `date -r <ts>` 转换，不要心算。

### 第 2 步：拿音频流地址

分享链接里的 `buvid` 参数可复用为 Cookie（格式：`buvid3=<值>infoc`），签到/登录态不是必需。

```bash
curl -s "https://api.bilibili.com/x/player/playurl?bvid=<BV号>&cid=<cid>&qn=32&fnval=16&fourk=1" \
  -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0 Safari/537.36" \
  -H "Referer: https://www.bilibili.com/video/<BV号>/" \
  -H "Cookie: buvid3=<分享链接中的buvid>infoc" -o /tmp/playurl.json
```

`data.dash.audio` 是音频轨数组，取 `[0]`（约 64 kbps，语音识别足够，23 分钟约 11 MB）。
下载时 **Referer 必须带**，否则 403：

```bash
curl -s "$AUDIO_URL" -H "User-Agent: ..." \
  -H "Referer: https://www.bilibili.com/video/<BV号>/" -o /tmp/audio.m4s
```

`.m4s` 是 ISO MP4 音频，faster-whisper 的 PyAV 可直接解码，**不需要 ffmpeg**。

### 第 3 步：转写（本地 faster-whisper）

首次需准备环境（约 3 分钟，走清华源）：

```bash
/Users/liushaohua/.workbuddy/binaries/python/versions/3.13.12/bin/python3 -m venv /tmp/venv_asr
/tmp/venv_asr/bin/pip install -q -i https://pypi.tuna.tsinghua.edu.cn/simple faster-whisper
```

**坑：不要试图往 `~/.workbuddy/binaries/python/envs/` 建 venv**，在该目录下创建会被沙箱杀掉（exit 137）。用 `/tmp/venv_asr`。

转写脚本要点（`language="zh"` + `vad_filter=True` + `beam_size=5` + `initial_prompt` 给主题词以提升专有名词准确率），输出带 `[mm:ss]` 时间戳的逐段文本。

**必须设 HF 镜像**，否则模型下载会卡死：

```bash
HF_ENDPOINT=https://hf-mirror.com /tmp/venv_asr/bin/python /tmp/transcribe.py /tmp/audio.m4s small /tmp/transcript.txt
```

模型选择：
- `small`：模型加载 ~4 分钟，23 分钟音频转写 ~5 分钟（CPU int8，8 线程）。中文口语场景可用，**默认选它**。
- 内容含大量专业术语或需要逐字引用时再升级到 `medium`。

**必须用 `run_in_background=true`**，整个过程约 10 分钟，超过前台超时。

### 第 4 步：产出总结

不要直接把转写稿丢给用户。基于全文重新组织结构化总结：核心命题 → 分论点/框架 → 例子 → 金句 → 可操作清单。

- 用户偏好**结构化 + 表格**输出。
- 如果是教育/方法论类内容，用 `show_widget` 画一张框架图（对比型或流程型）。
- 同时产出 `.md` 文件到工作区便于归档，并用 `present_files` 呈现。

## 已验证无效的路线（不要重试）

| 路线 | 结果 |
|---|---|
| `x/web-interface/view/conclusion/get`（B 站 AI 总结） | 未登录返回 `-403 访问权限不足` |
| `x/player/wbi/v2` 取字幕 | 无字幕视频 `subtitles` 为空数组 |
| macOS 原生 Swift + `SFSpeechRecognizer`（zh-CN，on-device） | 编译通过但运行即 SIGABRT / 无输出，沙箱内不可用 |
| `yt-dlp` | 未预装，且 playurl + curl 已够用，无需引入 |

## 合规提示

仅用于个人理解与摘要。转写稿属于衍生使用，不要在回复中原样大段输出全文；总结应体现提炼与重组。
