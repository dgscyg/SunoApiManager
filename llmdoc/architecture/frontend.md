# 前端架构

> 本文档基于 `.llmdoc-tmp/investigations/db-and-frontend.md` 调查结果。

## 概述

- **模板引擎**: Jinja2
- **CSS**: Tailwind CSS (CDN)
- **JavaScript**: Vanilla JS（无框架）
- **实时通信**: WebSocket + SSE

## 模板结构

```
templates/
├── base.html          # 基础布局
├── dashboard.html     # 仪表盘
├── songs.html         # 歌曲管理
├── _song_row.html     # 歌曲行组件 (partial)
├── upload.html        # 批量上传
├── settings.html      # 设置页面
├── history.html       # Suno 历史
└── docs.html          # API 文档
```

## base.html 结构

```
<!DOCTYPE html>
<html class="dark">
<head>
    - Tailwind CSS CDN (含 forms, container-queries 插件)
    - Google Fonts: Inter, Material Icons
    - 自定义 Tailwind 配置 (深色主题)
    - 自定义 CSS (滚动条、玻璃面板、进度条、动画)
</head>
<body>
    - 顶部导航栏 (sticky, 玻璃效果)
    - 主内容区 (flex-grow)
    - 底部操作栏 (block bottom_bar)
    - Toast 通知
    - 全局 JavaScript (WebSocket, 轮询)
</body>
</html>
```

## Tailwind CSS 主题

```javascript
tailwind.config = {
    darkMode: "class",
    theme: {
        extend: {
            colors: {
                "primary": "#6961ff",
                "primary-hover": "#564fd9",
                "background-light": "#f5f5f8",
                "background-dark": "#100f23",
                "surface-dark": "#1e1d32",
                "surface-hover": "#222142",
                "success": "#22c55e",
                "warning": "#eab308",
                "danger": "#ef4444",
            },
        },
    },
}
```

## 自定义 CSS

| 类名 | 功能 |
|------|------|
| `.glass-panel` | 玻璃效果面板 |
| `.custom-scrollbar` | 自定义滚动条 |
| `.download-progress-overlay` | 下载进度覆盖层 |
| `.circular-progress` | 圆形进度条 |
| `.song-row-fade-out` | 删除动画 |

## WebSocket 客户端

### 连接管理

```javascript
var ws = null;
var wsReconnectTimer = null;
var wsHandlers = {};  // event -> [callback, ...]

function wsOn(event, callback) {
    if (!wsHandlers[event]) wsHandlers[event] = [];
    wsHandlers[event].push(callback);
}

function wsConnect() {
    var protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    ws = new WebSocket(protocol + '//' + location.host + '/ws');
    // 自动重连 (3秒后)
    // 30秒心跳
}
```

### 全局轮询

```javascript
// 15秒轮询 Suno 状态
function globalPoll() {
    fetch('/api/poll-status', { method: 'POST' });
}

// 有未完成生成时自动启动
wsOn('generation_update', function(msg) {
    if (msg.status !== 'complete' && msg.status !== 'error') {
        startGlobalPoll();
    }
});
```

## 页面功能

### dashboard.html

- 统计卡片网格
- 最近活动表格
- 底部操作栏
- WebSocket 监听

### songs.html

- 搜索 + 状态筛选
- 批量操作按钮
- 歌曲列表（使用 _song_row.html）
- 分页导航
- AJAX 行刷新
- 下载进度覆盖层
- 波形可视化播放器

### _song_row.html

- 可展开详情行
- 状态徽章
- 静音指示器
- 操作按钮
- 波形播放器
- 元数据网格

### upload.html

- 拖拽上传
- 格式说明侧边栏
- 预览表格

### settings.html

- API 配置卡片
- CAPTCHA 状态卡片
- 生成设置卡片
- 下载设置卡片
- 本地 MP3 元数据补写按钮（调用 `/api/repair-downloaded-metadata`）

### history.html

- Suno 远程历史浏览
- 分页导航
- 多选批量下载
- 迷你播放器

## 翻译系统

### translations.py

```python
T = {
    "zh": {"app_title": "Suno管理器", ...},
    "en": {"app_title": "Suno Manager", ...},
}

def t(key: str, lang: str = "en") -> str:
    return T.get(lang, T["en"]).get(key, key)
```

### 模板集成

```python
templates.env.globals["t"] = _t
templates.env.globals["_get_lang"] = _get_lang

def _get_lang(request: Request) -> str:
    return request.cookies.get("lang", "zh")
```

### 模板使用

```html
<title>{{ t('app_title', _get_lang(request)) }}</title>
```

### 语言切换

`POST /api/lang` 设置 cookie

## 相关文件

- `templates/*.html` - 所有模板
- `translations.py` - 翻译字典
- `app.py` - 模板配置和自定义过滤器
