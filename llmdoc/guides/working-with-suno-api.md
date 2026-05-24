# 如何调用 Suno API

本文档描述如何在 Suno Manager 中调用 Suno API。

## 获取客户端

### 在 API 端点中

```python
from suno_api import get_client

@app.post("/api/my-endpoint")
async def my_endpoint():
    client = await get_client()
    # 使用 client
```

### 处理初始化失败

```python
from suno_api import get_client
from fastapi import HTTPException

async def _get_client_or_error():
    try:
        return await get_client()
    except Exception as e:
        raise HTTPException(status_code=503, detail=f"Suno API not available: {e}")
```

## 生成音乐

### 简单生成

```python
# 描述音乐风格，Suno 自动写词
result = await client.generate(
    prompt="A happy pop song about sunshine",
    make_instrumental=False,
    model="chirp-crow"
)
# 返回 list[dict]，通常 2 个片段
```

### 自定义生成

```python
# 提供完整歌词、风格标签、标题
result = await client.custom_generate(
    prompt="[Verse]\nHello world\n[Chorus]\nLa la la",
    tags="pop, upbeat, male vocals",
    title="Hello World",
    negative_tags="autotune, screaming",
    make_instrumental=False,
    model="chirp-crow"
)
```

### 扩展音频

```python
result = await client.extend_audio(
    audio_id="abc123-def456",
    prompt="[Verse 3]\nNew lyrics",
    continue_at=120.5,  # 从 120.5 秒开始
    tags="pop, upbeat",
    model="chirp-crow"
)
```

### 生成歌词

```python
result = await client.generate_lyrics(
    prompt="A love song about the ocean"
)
# 返回 {"id": "...", "text": "...", "title": "...", "status": "complete"}
```

## 查询

### 获取片段信息

```python
# 按 ID 列表
clips = await client.get_audio_info(ids=["abc123", "def456"])

# 分页获取
clips = await client.get_audio_info(page=0)

# 获取单个
clip = await client.get_clip(clip_id="abc123")
```

### 获取积分

```python
credits = await client.get_credits()
# 返回 {"credits_left": 9475, "period": "monthly", ...}
```

### 获取模型列表

```python
models = await client.get_models()
# 返回 [{"external_key": "chirp-crow", "name": "v5", ...}, ...]
```

## 下载

### MP3 下载

```python
# 直接从 audio_url 下载
await client.download_file(
    url=audio_url,
    file_path="./downloads/song.mp3",
    progress_callback=lambda p, m: print(f"{p*100:.0f}%: {m}")
)
```

Manager 下载流程在保存音频后还会写入：

- `cover.*` 封面文件
- `info.txt` 歌词/标签摘要
- `metadata.json` 完整元数据
- MP3 ID3 标签：标题、艺术家、专辑、歌词、封面

## OpenAI 风格请求兼容

项目提供一个轻量兼容层：

- `GET /v1/models`
- `POST /v1/chat/completions`

其目标是兼容类似 `gcui-art/suno-api` 的 Agent / GPT 工具接入方式，而不是完整复制 OpenAI 全部聊天语义。

`/v1/chat/completions` 当前行为：

- 从 `messages[]` 中提取最后一个 `role=user` 的文本内容
- 如请求包含 `tags` / `title` / `negative_tags`，映射到自定义生成
- 否则映射到普通 `generate`
- 返回 OpenAI 风格响应壳，真正可消费内容在：
  - `choices[0].message.content`

限制：

- 不支持 `stream=true`
- 不返回真正的 token 级 usage 统计
- 返回内容是歌曲摘要 markdown，而不是通用聊天回答

### WAV 下载

```python
# 完整 WAV 下载流程
file_path = await client.download_wav(
    clip_id="abc123",
    file_path="./downloads/song.wav",
    progress_callback=my_callback
)
```

### WAV 转换流程

```python
# 1. 触发转换
await client.convert_wav(clip_id="abc123")

# 2. 轮询获取 URL
url = None
for _ in range(30):  # 最多 60 秒
    url = await client.get_wav_url(clip_id="abc123")
    if url:
        break
    await asyncio.sleep(2)

# 3. 下载
if url:
    await client.download_file(url, file_path)
```

## CAPTCHA 处理

### 自动处理（推荐）

生成方法自动处理 CAPTCHA：

```python
# 内部会自动检查和求解 CAPTCHA
result = await client.generate(prompt="...")
```

### 手动检查

```python
# 检查是否需要 CAPTCHA
solver = client.captcha_solver
required = await solver.check_captcha_required()

if required:
    # 获取 token（会自动求解或使用缓存）
    token = await solver.get_token()
    # 提交
    await client.submit_user_check(token)

# 然后生成
result = await client.generate(...)
```

## 错误处理

### 重试策略

客户端自动重试：
- 401/403/422: 刷新 token 后重试
- 429: 等待 Retry-After 后重试

### 手动捕获

```python
try:
    result = await client.generate(...)
except Exception as e:
    if "429" in str(e):
        # 速率限制
        await asyncio.sleep(60)
        result = await client.generate(...)
    elif "422" in str(e) and "token" in str(e).lower():
        # CAPTCHA 问题
        client.captcha_solver.invalidate_token()
        result = await client.generate(...)
    else:
        raise
```

## 代理使用

客户端自动使用配置的代理：

```yaml
# config.yaml
suno_api:
  proxy_url: "http://p1:8080,http://p2:8080"
```

运行时切换：

```python
client._set_proxy("http://new-proxy:8080")
```

### Botright 显式浏览器路径

如果你在 Windows 上使用便携版 Ungoogled Chromium，而 Botright 没有自动识别到 `chromium`，可以显式指定浏览器路径：

```yaml
suno_api:
  botright_browser_path: "D:\\Browsers\\ungoogled-chromium\\chrome.exe"
```

或：

```env
SUNO_BOTRIGHT_BROWSER_PATH=D:\Browsers\ungoogled-chromium\chrome.exe
```

这样 Botright 会优先使用你指定的 Chromium-family 浏览器进行 CAPTCHA 求解，而不是回退到 Google Chrome。

## 重置客户端

当 cookie 更新后：

```python
from suno_api import reset_client

reset_client()  # 清除单例
client = await get_client()  # 重新初始化
```

## 最佳实践

1. **使用 get_client()**: 不要直接创建 SunoClient 实例
2. **处理 503**: API 端点中检查客户端初始化
3. **进度回调**: 下载时提供进度回调
4. **自动重试**: 大多数错误会自动重试，无需手动处理
5. **CAPTCHA**: 让客户端自动处理，除非有特殊需求
6. **旧文件补写**: 对历史已下载 MP3，可调用 `/api/repair-downloaded-metadata` 用本地 `metadata.json + cover.*` 重新补写歌词与封面，无需重下音频
7. **Agent 兼容接入**: 如果上游客户端只会发送 OpenAI 风格 `messages[]` 请求，可先接 `/v1/chat/completions`，再逐步迁移到原生 `/suno/*` 端点
