# video-auto-edit

面向**口播 / 知识分享 / 教程录屏**的自动剪辑 Skill：结合本机离线语音识别（ASR）与静音气口检测、多源免版权素材检索与本地缓存、FFmpeg 粗剪预览，以及 `pyJianYingDraft` 剪映专业版可编辑草稿生成。

## 目录结构

```text
video-auto-edit/
├── SKILL.md                          # Agent 执行工作流与两阶段门禁
├── README.md                         # 本说明与环境准备指南
├── pyproject.toml                    # uv 依赖声明（pyJianYingDraft / httpx / 可选 whisper）
├── references/
│   ├── config.example.json           # API Key 与默认参数模板（复制到 ~/.config/video-auto-edit/config.json）
│   └── edit_plan_schema.md           # Stage 1 -> Stage 2 交接契约
├── scripts/
│   ├── common.py                     # 跨平台路径、配置读取、时间映射与媒体探测工具
│   ├── analyze_media.py              # 媒体探测 + ffmpeg silencedetect + 本地 ASR 转写与时间轴映射
│   ├── fetch_assets.py               # 本地素材库 + Pexels / Pixabay / Freesound 检索与缓存下载
│   ├── preview_cut.py                # 按需生成低码率 FFmpeg 粗剪拼接预览 MP4
│   └── build_jianying_draft.py       # 使用 pyJianYingDraft 生成剪映草稿并可选同步到剪映目录
└── tests/
    └── test_pipeline.py              # 无网络端到端回归测试（含真实 ffmpeg + pyJianYingDraft 校验）
```

## 快速环境准备

依赖 `ffmpeg` / `ffprobe` 与 `uv`；为避免污染仓库目录，虚拟环境默认托管在 `~/.cache/video-auto-edit/venv`：

```bash
# 1. 创建并安装独立 venv（基础功能：草稿生成 + 素材检索）
uv venv "$HOME/.cache/video-auto-edit/venv" --python 3.12
uv pip install --python "$HOME/.cache/video-auto-edit/venv/bin/python" "pyJianYingDraft>=0.3.1" "httpx>=0.27.0"

# 2. 按平台安装本地离线 ASR（二选一）
# Apple Silicon Mac 推荐 mlx-whisper：
uv pip install --python "$HOME/.cache/video-auto-edit/venv/bin/python" "mlx-whisper>=0.4.0"
# Intel Mac / Windows / Linux 推荐 faster-whisper：
uv pip install --python "$HOME/.cache/video-auto-edit/venv/bin/python" "faster-whisper>=1.1.0"
```

### 配置开源免版权素材 API Key（可选）

不配任何 Key 也能离线跑通（自动退化为本地素材库与用户提供的素材）。如需联网自动补全空镜/音效/BGM：

```bash
mkdir -p "$HOME/.config/video-auto-edit"
cp references/config.example.json "$HOME/.config/video-auto-edit/config.json"
```

填入免费申请的 Key（或直接设置环境变量 `PEXELS_API_KEY`、`PIXABAY_API_KEY`、`FREESOUND_API_KEY`）。

## 注意事项

- **剪映版本兼容**：`pyJianYingDraft` 生成未加密 `draft_content.json`，适配剪映专业版 5.x（及兼容未加密草稿的桌面版）。若本机使用已启用草稿加密的剪映 6.x，请在打开前确认版本兼容性。
- **两阶段确认**：默认先产出 `edit_plan.md`（与可选预览视频）供确认，再批量下载网络素材并写入剪映草稿，避免浪费流量或反复返工。
