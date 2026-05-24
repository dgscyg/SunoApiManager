# API 端点参考

> 完整 API 文档见 [API.md](../../API.md)

## 页面路由

| 路径 | 方法 | 功能 |
|------|------|------|
| `/` | GET | 仪表盘 |
| `/upload` | GET | 批量上传 |
| `/songs` | GET | 歌曲管理 |
| `/settings` | GET | 设置 |
| `/history` | GET | Suno 历史 |
| `/docs-page` | GET | API 文档页面 |

## Manager API (`/api/*`)

### 上传与歌曲

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/upload-excel` | POST | 上传 Excel/CSV |
| `/api/save-songs` | POST | 保存歌曲到数据库 |
| `/api/sample-excel` | GET | 下载示例模板 |
| `/api/song/{id}` | GET | 获取歌曲详情 |
| `/api/song/{id}` | DELETE | 删除歌曲 |
| `/api/delete-batch` | POST | 批量删除 |
| `/api/song-row/{id}` | GET | 获取歌曲行 HTML |

### 生成

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/start-generation` | POST | 启动批量生成 |
| `/api/poll-status` | POST | 轮询状态 |
| `/api/retry/{id}` | POST | 重试失败 |
| `/api/retry-all-failed` | POST | 重试所有失败 |
| `/api/failed-song-ids` | GET | 获取失败 ID |

### 下载

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/download-completed` | POST | 下载已完成 |
| `/api/download-single/{suno_id}` | POST | 下载单个 |
| `/api/repair-downloaded-metadata` | POST | 批量补写本地 MP3 的封面/歌词标签 |
| `/api/download-from-history` | POST | 从历史下载 |
| `/api/download-from-history/batch` | POST | 批量从历史下载 |
| `/api/redownload/{suno_id}` | POST | 重新下载 |
| `/api/download-progress/{suno_id}` | GET | SSE 进度流 |
| `/api/serve-file/{suno_id}` | GET | 下载文件 |

### 静音分析

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/reanalyze-silence/{suno_id}` | POST | 重新分析 |
| `/api/silence-details/{suno_id}` | GET | 获取详情 |

### 设置

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/stats` | GET | 统计数据 |
| `/api/credits` | GET | Suno 积分 |
| `/api/settings` | POST | 保存设置 |
| `/api/test-connection` | POST | 测试连接 |
| `/api/cookie` | GET | 读取 cookie |
| `/api/cookie` | POST | 更新 cookie |

### CAPTCHA

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/captcha/status` | GET | 状态检查 |
| `/api/captcha/solve` | POST | 触发求解 |
| `/api/captcha/invalidate` | POST | 清除 token |

### 其他

| 端点 | 方法 | 功能 |
|------|------|------|
| `/api/suno-history` | GET | Suno 历史分页 |
| `/api/lang` | POST | 设置语言 |

## Suno API (`/suno/*`)

| 端点 | 方法 | 功能 |
|------|------|------|
| `/suno/generate` | POST | 简单生成 |
| `/suno/custom-generate` | POST | 自定义生成 |
| `/suno/extend` | POST | 延伸音频 |
| `/suno/concat` | POST | 拼接片段 |
| `/suno/lyrics` | POST | 生成歌词 |
| `/suno/feed` | GET | 查询片段 |
| `/suno/clip/{id}` | GET | 单个片段 |
| `/suno/credits` | GET | 积分信息 |
| `/suno/models` | GET | 模型列表 |
| `/suno/billing-info` | GET | 计费信息 |
| `/suno/convert-wav` | POST | WAV 转换 |
| `/suno/wav-url` | GET | WAV URL |

## OpenAI-Compatible API (`/v1/*`)

| 端点 | 方法 | 功能 |
|------|------|------|
| `/v1/models` | GET | 返回 OpenAI 风格模型列表 |
| `/v1/chat/completions` | POST | 接收 OpenAI 风格 `messages[]` 请求并映射到 Suno 音乐生成 |

## WebSocket

| 路径 | 功能 |
|------|------|
| `/ws` | 实时更新推送 |

### 事件

| 事件 | 数据 |
|------|------|
| `progress` | `{suno_id, status, progress, message}` |
| `generation_update` | `{song_id, status, suno_id?}` |
| `generation_batch` | `{batch, total_batches, waiting}` |
| `captcha_update` | `{status, message}` |
| `toast` | `{message, type}` |

## 静态文件

| 路径 | 目录 |
|------|------|
| `/static/*` | `./static` |
| `/downloads/*` | `./downloads` |
