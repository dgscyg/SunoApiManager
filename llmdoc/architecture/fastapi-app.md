# FastAPI 应用架构

> 本文档基于 `.llmdoc-tmp/investigations/app-architecture.md` 调查结果。

## 应用入口

**文件**: `app.py` (1646行)

```python
app = FastAPI(title="Suno Manager")
app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/downloads", StaticFiles(directory="downloads"), name="downloads")
templates = Jinja2Templates(directory="templates")
```

## 路由层次

### 页面路由

| 路径 | 模板 | 功能 |
|------|------|------|
| `/` | `dashboard.html` | 仪表盘 - 统计、积分、近期生成 |
| `/upload` | `upload.html` | Excel/CSV 批量上传 |
| `/songs` | `songs.html` | 歌曲管理 - 分页、搜索、状态筛选 |
| `/settings` | `settings.html` | 设置 - Cookie、模型、下载配置 |
| `/history` | `history.html` | Suno 远程历史浏览 |
| `/docs-page` | `docs.html` | API 文档页面 |

### Manager API (`/api/*`)

完整端点列表见 [API 端点参考](../reference/api-endpoints.md)。

核心端点：

| 端点 | 方法 | 功能 | 背景任务 |
|------|------|------|----------|
| `/api/start-generation` | POST | 启动批量生成 | `generate_songs_task` |
| `/api/poll-status` | POST | 轮询生成状态 | `download_songs_task` |
| `/api/download-completed` | POST | 下载已完成歌曲 | `download_songs_task` |
| `/api/upload-excel` | POST | 上传 Excel 文件 | - |
| `/api/suno-history` | GET | 获取 Suno 历史 | - |
| `/ws` | WS | WebSocket 连接 | - |

### OpenAI-Compatible API (`/v1/*`)

兼容层直接定义在 `app.py`，用于接收 Agent / GPT 风格请求：

| 端点 | 方法 | 功能 |
|------|------|------|
| `/v1/models` | GET | 返回简化的 OpenAI 风格模型列表 |
| `/v1/chat/completions` | POST | 读取最后一个 `role=user` 的消息内容，并映射到 Suno 生成接口 |

### Suno API (`/suno/*`)

由 `suno_router.py` 提供，见 [Suno API 客户端设计](suno-api-client.md)。

## 背景任务机制

### 任务调度

使用 FastAPI `BackgroundTasks` 参数注入：

```python
@app.post("/api/start-generation")
async def start_generation(background_tasks: BackgroundTasks):
    background_tasks.add_task(generate_songs_task, pending, batch_size, batch_delay)
```

### 核心背景任务

#### generate_songs_task

批量生成歌曲，特点：
- 批次内 3 秒间隔
- 批次间可配置延迟（默认 30 秒）
- 自动处理 429 速率限制（等待 60 秒）
- WebSocket 推送批次进度

#### download_songs_task

完整下载流程：
1. 检查时长过滤
2. MP3 下载（带进度回调）
3. WAV 转换和下载（如需要）
4. 封面图片下载
5. `info.txt` / `metadata.json` 保存
6. MP3 ID3 标签写入（标题、艺术家、专辑、歌词、封面）
7. 静音分析
8. 数据库更新

#### redownload_task

重新下载单个歌曲，支持格式切换，并在 MP3 存在时重新写入歌词/封面标签。

#### local metadata repair

`/api/repair-downloaded-metadata` 会把本地 `downloads/*/metadata.json`、`cover.*` 与 `.mp3` 重新关联，批量补写旧下载目录中缺失的 MP3 封面和歌词标签，不重新下载音频。

## WebSocket 管理

### WSManager 类

```python
class WSManager:
    def __init__(self):
        self.connections: list[WebSocket] = []

    async def connect(self, ws: WebSocket)
    def disconnect(self, ws: WebSocket)
    async def broadcast(self, event: str, data: dict)
```

### 事件类型

| 事件 | 数据 | 触发场景 |
|------|------|----------|
| `progress` | `{suno_id, status, progress, message}` | 下载进度 |
| `generation_update` | `{song_id, suno_id?, status, error?}` | 生成状态变化 |
| `generation_batch` | `{batch, total_batches, waiting}` | 批次等待 |
| `captcha_update` | `{status, message}` | CAPTCHA 状态 |
| `toast` | `{message, type}` | 通知消息 |

## 下载进度跟踪

### 数据结构

```python
download_progress: dict[str, dict] = {}
# Key: suno_id
# Value: {status, progress, message, updated_at}
```

### SSE 端点

`GET /api/download-progress/{suno_id}` 提供服务器推送事件流：
- 每 0.5 秒检查进度
- complete/error 时关闭流
- 60 秒无变化则超时

## 配置加载

### 优先级

```
config.yaml > .env 环境变量 > 硬编码默认值 > 数据库设置表
```

### 启动初始化

```python
@app.on_event("startup")
async def startup():
    db.init_db()
    # 加载默认配置到数据库（仅首次）
    for key, val in defaults.items():
        if db.get_setting(key) is None:
            db.set_setting(key, val)
```

## 模板集成

### 自定义过滤器

| 过滤器 | 函数 | 功能 |
|--------|------|------|
| `format_duration` | `format_duration(seconds)` | 秒数转 mm:ss |
| `timeago` | `timeago(dt_str)` | 相对时间 |

### 翻译系统

```python
templates.env.globals["t"] = _t
templates.env.globals["_get_lang"] = _get_lang

def _get_lang(request: Request) -> str:
    return request.cookies.get("lang", "zh")
```

## 异常处理

### 端点级处理

```python
try:
    # 业务逻辑
except Exception as e:
    return JSONResponse({"error": str(e)}, status_code=500)
```

OpenAI 兼容层额外约束：

- `stream=true` 当前返回 400，不支持流式 chunk
- 必须有至少一条 `role=user` 且可提取文本内容的消息
- 返回体使用 OpenAI 风格 `chat.completion` 外壳，但 `choices[0].message.content` 为歌曲摘要 markdown

### Suno API 错误

```python
async def _get_client_or_error():
    try:
        return await get_client()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Suno API not available: {e}")
```

## 模块依赖

```
app.py
├── database.py
├── suno_api.py
│   └── captcha_solver.py (lazy)
├── suno_router.py
│   └── suno_models.py
├── audio_analyzer.py
└── translations.py
```
