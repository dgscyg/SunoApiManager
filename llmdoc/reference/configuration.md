# 配置项参考

## config.yaml 结构

```yaml
# Suno API 连接
suno_api:
  cookie: "__client=eyJ..."   # 必需
  proxy_url: ""               # 可选：代理（支持轮换）
  botright_browser_path: ""   # 可选：显式指定 Botright 使用的 Chromium/ungoogled Chromium 可执行文件

# 生成设置
generation:
  default_model: "chirp-crow"
  min_duration_filter: 180    # 最小时长过滤（秒）
  polling_interval: 10        # 轮询间隔（秒）
  auto_download: true
  auto_analyze_silence: true
  batch_size: 5               # 批次大小
  batch_delay: 30             # 批次间隔（秒）

# 下载设置
download:
  directory: "./downloads"
  format: "wav"               # mp3 / wav / both

# 静音分析设置
silence_analysis:
  threshold: -40              # dBFS 阈值
  min_length: 1000            # 最短静音（ms）

# 服务器设置
server:
  host: "0.0.0.0"
  port: 8080
```

## 配置优先级

```
config.yaml > .env 环境变量 > 硬编码默认值 > 数据库 settings 表
```

## 环境变量映射

| 环境变量 | config.yaml 路径 |
|----------|------------------|
| `SUNO_COOKIE` | `suno_api.cookie` |
| `SUNO_PROXY_URL` | `suno_api.proxy_url` |
| `SUNO_BOTRIGHT_BROWSER_PATH` | `suno_api.botright_browser_path` |
| `DOWNLOAD_DIR` | `download.directory` |
| `DOWNLOAD_FORMAT` | `download.format` |
| `DEFAULT_MODEL` | `generation.default_model` |
| `MIN_DURATION_FILTER` | `generation.min_duration_filter` |
| `POLLING_INTERVAL` | `generation.polling_interval` |
| `AUTO_DOWNLOAD` | `generation.auto_download` |
| `AUTO_ANALYZE_SILENCE` | `generation.auto_analyze_silence` |
| `SILENCE_THRESHOLD` | `silence_analysis.threshold` |
| `MIN_SILENCE_LENGTH` | `silence_analysis.min_length` |
| `SUNO_DB_PATH` | 数据库路径 |

## 数据库 settings 键

| 键 | 说明 | 来源 |
|------|------|------|
| `download_dir` | 下载目录 | config.yaml / .env |
| `download_format` | 下载格式 | config.yaml / .env |
| `default_model` | 默认模型 | config.yaml / .env |
| `min_duration_filter` | 最小时长 | config.yaml / .env |
| `polling_interval` | 轮询间隔 | config.yaml / .env |
| `batch_size` | 批次大小 | config.yaml / .env |
| `batch_delay` | 批次间隔 | config.yaml / .env |
| `auto_download` | 自动下载 | config.yaml / .env |
| `auto_analyze_silence` | 自动分析 | config.yaml / .env |
| `silence_threshold` | 静音阈值 | config.yaml / .env |
| `min_silence_length` | 最短静音 | config.yaml / .env |

## 运行时更新

### Cookie 更新

`POST /api/cookie`

```json
{"cookie": "__client=eyJ..."}
```

修改 `config.yaml` 并重置 SunoClient。

### Botright 浏览器路径

当 Windows 上使用便携版 Ungoogled Chromium，且它没有注册到系统浏览器列表时，Botright 可能检测不到 `chromium`。  
此时可以显式配置：

```yaml
suno_api:
  botright_browser_path: "D:\\Browsers\\ungoogled-chromium\\chrome.exe"
```

或使用环境变量：

```env
SUNO_BOTRIGHT_BROWSER_PATH=D:\Browsers\ungoogled-chromium\chrome.exe
```

该配置只影响 CAPTCHA 浏览器层，不改变 Suno API 的 HTTP 客户端请求路径。

### 设置更新

`POST /api/settings`

```json
{
    "default_model": "chirp-crow",
    "min_duration_filter": "180",
    ...
}
```

更新数据库 settings 表。

## Suno 模型列表

| Key | Name | Tier |
|------|------|------|
| `chirp-crow` | v5 | Pro |
| `chirp-bluejay` | v4.5+ | Pro |
| `chirp-auk` | v4.5 | Pro |
| `chirp-auk-turbo` | v4.5-all | Free |
| `chirp-v4` | v4 | Pro |
| `chirp-v3-5` | v3.5 | Free |

完整列表从 `/suno/models` API 动态获取。
