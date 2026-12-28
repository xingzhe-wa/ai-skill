---
name: video-auto-edit
description: Automated video editing for spoken-word, knowledge sharing, and tutorial screencasts. Analyzes source video with offline ASR and silence detection, matches local and royalty-free B-roll/SFX/BGM (Pexels/Pixabay/Freesound), previews rough cuts via FFmpeg, and generates editable Jianying Pro (CapCut) drafts. Use when the user asks to auto-edit video, cut dead air/silences, match B-roll or sound effects, or generate a Jianying draft from raw footage and prompt requirements.
---

# Video Auto-Edit — 口播/录屏自动剪辑工作流

围绕「**先分析定剪辑单、人拍板后再下载建草稿**」的两阶段流程运行。所有 Python 脚本使用 `~/.cache/video-auto-edit/venv/bin/python`（或 Windows 下对应 Scripts/python.exe）执行，不向仓内写 `.venv` 或 `uv.lock`。

## 阶段零：环境与输入检查

1. 核对前置工具与输入：
   - 必须：`ffmpeg`、`ffprobe`、`uv`；若 `~/.cache/video-auto-edit/venv` 尚未初始化，先按 [README.md](README.md) 用 `uv venv` + `uv pip install` 安装（Mac Apple Silicon 优先加装 `mlx-whisper`，其余加装 `faster-whisper`）。
   - 收集用户提供的**源视频路径**、**自带本地素材目录/文件**（如有）以及**剪辑要求**（节奏、风格、重点章节、目标输出目录）。
2. 为本次任务建立独立工作目录 `<work_dir>`（如 `./output/<project_name>/`），所有中间 JSON、预览视频与最终草稿均写入该目录。

**完成标准**：源视频可被 `ffprobe` 正常读取，`<work_dir>` 已就绪。

## 阶段一：语音/气口分析与素材匹配方案（停人确认）

1. **提取音轨、检测气口并离线转写**：
   ```bash
   python scripts/analyze_media.py \
     --input "<source_video>" \
     --out-dir "<work_dir>" \
     --assets-dir "<optional_user_assets_dir>"
   ```
   产出 `<work_dir>/analysis.json`（含视频分辨率/fps、静音裁剪后的 `keep_segments`、词/句级 `transcript`、源时间到剪后时间轴的映射、以及自带素材清单）。
   - 若本机尚未安装 ASR 模型库，`analyze_media.py` 会自动仅做静音去气口并明确提示缺失哪一项 ASR extra；此时可先基于静音段推进，或提示用户安装 ASR extra 后重跑。

2. **规划剪辑结构与检索候选素材**：
   - 基于 `analysis.json` 的逐字稿与用户剪辑要求，梳理要保留/删减的口播片段（如重复口误、长停顿），确定需要在哪些剪后时间点插入：
     - **B-roll 空镜 / 画面叠加**（每个空镜给出 2–4 个英文检索关键词，如 `programmer typing terminal`）
     - **转场 / 重点音效（SFX）**（如 `whoosh`、`keyboard click`、`notification ding`）
     - **BGM 背景音乐**（按视频情绪给出 1 个氛围检索词与低音量参数）
   - 运行统一检索（本地素材库 + 缓存优先，有 Key 时同步检索 Pexels / Pixabay / Freesound）：
     ```bash
     python scripts/fetch_assets.py search \
       --queries-file "<work_dir>/search_queries.json" \
       --assets-dir "<optional_user_assets_dir>" \
       --out "<work_dir>/search_results.json"
     ```
   - 结合检索结果与用户自带素材，按 [references/edit_plan_schema.md](references/edit_plan_schema.md) 写出 `<work_dir>/edit_plan.json` 与人类可读的 `<work_dir>/edit_plan.md`（包含：删减片段原文对照、剪后总时长、每处 B-roll/SFX/BGM 的候选标题与预览链接/本地路径）。

3. **按需生成粗剪预览（可选）**：
   若用户要求先看剪辑节奏效果，运行低码率快速拼接预览：
   ```bash
   python scripts/preview_cut.py \
     --plan "<work_dir>/edit_plan.json" \
     --out "<work_dir>/preview_rough.mp4"
   ```

4. **发起阶段一确认（必须停下来等用户拍板）**：
   向用户展示 `<work_dir>/edit_plan.md` 摘要（删减后时长、B-roll/SFX/BGM 匹配方案、若无 API Key 则标明哪些在线槽位降级为本地/待补，以及预览视频路径），请用户确认或微调具体片段与候选素材。

**完成标准**：用户明确确认 `edit_plan.json`（或提出修改意见并更新完毕）。

## 阶段二：素材落盘与剪映草稿生成

1. **下载已确认的在线素材到本地缓存并生成署名台账**：
   ```bash
   python scripts/fetch_assets.py materialize \
     --plan "<work_dir>/edit_plan.json" \
     --out-plan "<work_dir>/edit_plan.resolved.json" \
     --attributions "<work_dir>/ATTRIBUTIONS.md"
   ```

2. **生成剪映专业版草稿（多轨道 + 字幕 SRT + 音频淡入淡出）**：
   ```bash
   python scripts/build_jianying_draft.py \
     --plan "<work_dir>/edit_plan.resolved.json" \
     --draft-root "<work_dir>" \
     --draft-name "<project_name>_draft"
   ```
   - 若本机检测到剪映专业版草稿目录且用户希望直达软件列表，追加 `--sync-jianying`（自动探测 macOS/Windows 标准草稿路径或读取配置 `paths.jianying_drafts_dir` 复制一份过去）。
   - 生成过程中会自动将剪后字幕导出为 `<work_dir>/subtitles.srt` 并写入字幕轨，B-roll 置于画中画叠加轨，SFX 与 BGM 分轨放置并自动配好音量与淡入淡出。

3. **交付汇报**：
   给出草稿目录路径、是否已同步到剪映草稿库、轨道统计、[`ATTRIBUTIONS.md`](references/edit_plan_schema.md) 版权署名文件位置，以及版本兼容提示（`pyJianYingDraft` 适配未加密草稿的剪映 5.x）。

**完成标准**：`<work_dir>/<project_name>_draft/draft_content.json` 与 `draft_meta_info.json` 生成且非空。
