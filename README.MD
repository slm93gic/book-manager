# 图书分类管理系统

面向 NAS 书库的浏览器端分类工具：在 Windows / Docker 环境中扫描电子书、建立本地索引，并通过同一文件系统上的重命名完成分类迁移（避免整本复制）。

详细需求基线见 [`docs/需求规格说明书.md`](docs/需求规格说明书.md)。

## 系统概览

```text
浏览器 (Vue 3)
    │
    ▼
FastAPI 服务
    ├─ SQLite 索引（未分类 library / 已整理 shelf）
    ├─ 后台任务（扫描、移动、删除、替换、AI 修正…）
    └─ 书库磁盘
         ├─ /library  未分类（原始书库）
         └─ /shelf    已整理（分类目录，如 books/）
```

- **一本书 ≈ 一个文件夹**：文件夹内可有多种格式；优先读 `metadata.opf`，再解析 EPUB/PDF 等内部元数据。
- **移动即重命名**：目标须与源在同一可写卷上；失败会记录原因，不静默复制。
- **索引在本机 / 容器数据卷**：查询走 SQLite，不实时扫 NAS。

## 主要功能

### 浏览

| 菜单 | 说明 |
| --- | --- |
| 未分类 | 原始书库列表；左侧按书名首字母（含拼音）虚拟目录；海报卡片浏览 |
| 已整理 | 分类后书库；左侧真实目录树；可隐藏目录下图书 |

常用操作：搜索与排序（默认按书名）、多选（支持按住滑动连续勾选）、移动到分类、字符替换、移除书名《》、**AI 修正**元数据、删除、扫描。

### 整理

| 菜单 | 说明 |
| --- | --- |
| 未分类重复 | 仅在未分类库内按书名/ISBN 找重复 |
| 已整理重复 | 仅在已整理库内找重复 |
| 全部重复 | 跨未分类 + 已整理一起找重复 |

可忽视一组、按组/批量删除（带进度）。

### 记录与设置

- **任务**：扫描/移动/删除/替换/AI 修正等进度，可暂停、继续、取消。
- **操作日志**：移动等操作可追溯，支持撤销（条件允许时）。
- **设置**：书库路径、口令、扫描并发、批量确认阈值、AI 接口（OpenAI 兼容）等。

### 其它能力

- 元数据回写主格式文件，并同步/兜底写入 `metadata.opf`；回写失败会回滚索引锁。
- 右下角统一展示操作日志卡片与任务进度。
- 封面优先文件夹内图片，其次电子书内嵌封面；缺失时使用默认图。

## 技术栈

| 层级 | 技术 |
| --- | --- |
| 前端 | Vue 3、Vite、TypeScript |
| 后端 | Python 3.12、FastAPI |
| 索引 | SQLite（WAL + FTS5） |
| 解析 | lxml / ebooklib / pypdf 等 |
| 部署 | Docker 多阶段构建（Node 构建前端 + Python 运行） |

## 目录结构

```text
book-manager/
├── backend/          # FastAPI 应用与测试
├── frontend/         # Vue 前端
├── docs/             # 需求等文档
├── data/             # 本地运行时数据（索引等，勿放 NAS）
├── Dockerfile
├── docker-compose.yml
└── README.MD
```

## 快速开始

### Docker（推荐）

1. 按实际 NAS 路径修改 `docker-compose.yml` 中的挂载：
   - `.../data` → 索引与任务数据（`BOOK_MANAGER_DATA`）
   - `...:/library` → 未分类书库
   - `...:/shelf` → 已整理目录
2. 构建并启动：

```bash
docker compose up -d --build
```

3. 浏览器打开 `http://主机:8000`。首次进入按提示设置口令（默认实现可能已有初始口令，以设置页为准）。

构建默认走国内镜像源；如需官方镜像可覆盖构建参数，例如：

```bash
docker build --build-arg PYTHON_IMAGE=python:3.12-slim --build-arg NODE_IMAGE=node:22-alpine .
```

### 本地开发

**后端**

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
# 设置数据目录后启动，例如：
# set BOOK_MANAGER_DATA=..\data
uvicorn app.main:app --reload --port 8000
```

**前端**

```bash
cd frontend
npm ci
npm run dev
```

开发时将 API 代理到后端（见前端 Vite 配置）。生产构建由 Docker 多阶段完成，也可 `npm run build` 后由后端托管静态资源。

## 使用提示

1. 先在**设置**中确认书库路径可读写，再执行扫描。
2. 分类移动使用「移动到…」或拖到已整理目录；大批量会先确认。
3. **AI 修正**需在设置中配置兼容 OpenAI 的接口地址、模型与 API Key；日志会展示书名修改前后。
4. 重复整理建议先「忽视」误报组，再删除确认多余副本。
5. 索引库放在数据卷，不要把 SQLite 放在高延迟 NAS 共享上。

## 相关文档

- [需求规格说明书](docs/需求规格说明书.md) — 背景、判定规则、验收与分期
