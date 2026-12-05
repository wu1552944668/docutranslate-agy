# DocuTranslate-AGY

> **Native Document Translation Studio Plugin for Google Antigravity**
>
> 基于 Antigravity 官方原生扩展体系（Local MCP Server + SEP-1865 MCP App 侧边栏 + Skills）构建的本地文档直译与双语校对工作台：**零外部 API Key**，由反重力直接按批翻译，内置 **SQLite WAL 分片级断点续传** 与 **多格式无损导出**。

---

## ✨ 核心特性

- **反重力本地直译（零外部 API Key）**：无需配置 OpenAI / DeepSeek 等外部密钥，导入本地文件后直接由 Antigravity（支持按需派发 `self` 子智能体）分批翻译并实时落盘。
- **侧边栏双语校对工作台（MCP App · `aux_pane` + `global`）**：
  - 实时进度条、一键**继续翻译**、一键导出（译文版 / 双语原格式 / 双语对照 HTML）；
  - 分页双语对照校对：支持按状态筛选（全部 / 待翻译 / 已翻译 / 已校对）、关键词搜索、内联手动修改保存、单段重置，以及一键让 AI 局部重写润色；
  - 可视化术语表管理与多项目管理，主聊天框保持极简零污染。
- **SQLite WAL 断点续传**：所有分片进度与术语表保存在 `${PLUGIN_DATA}/docutranslate_agy.db`，跨对话、跨重启无缝接续。
- **9 种常见格式无损解析与导出**：`.txt`、`.md`（保留代码块）、`.srt`、`.ass`/`.ssa`、`.json`、`.docx`、`.epub`、`.xlsx`（保留公式）、`.pptx`，并支持任意文档一键导出双语对照 `.html`。

---

## 🚀 快速安装

### 前置要求
- **Python 3.11+**（推荐已安装 `uv`）
- **Node.js 18+**
- **Google Antigravity**

### 2 步构建与安装

```bash
# 1. 构建单文件侧边栏前端 UI
cd ui
npm install
npm run build
cd ..

# 2. 一键安装至 Antigravity 全局插件目录 (~/.gemini/config/plugins/docutranslate-agy)
python scripts/install_plugin.py
```

安装完成后：
1. Antigravity 会自动发现 `~/.gemini/config/plugins/docutranslate-agy`（若当前窗口未立即显示，刷新 MCP Servers 或重启 Antigravity 即可）。
2. 可在右侧边栏 `+` 菜单或左侧导航栏直接打开 **DocuTranslate** 工作台，或在对话中直接发送文件路径让我用 `docu-translate` 技能导入、翻译并导出。

---

## 🧪 测试

```bash
uv run --extra dev pytest -v
```
