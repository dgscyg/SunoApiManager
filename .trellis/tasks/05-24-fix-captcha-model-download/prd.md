# Fix CAPTCHA solver import and model download flow

## Goal

修复 CAPTCHA 求解流程在当前依赖环境下的运行失败问题，使本地大模型/视觉模型下载与加载路径保持可用，并避免因为 `botright` 与 `hcaptcha_challenger` API 版本错配而在求解开始前直接崩溃。

## Requirements

- 保留现有 Botright + 本地模型求解路线，不移除大模型下载能力。
- 修复 `ModuleNotFoundError: No module named 'hcaptcha_challenger.agent'`。
- 兼容当前已安装依赖版本：`botright==0.5.1.post1`、`hcaptcha_challenger==0.10.1.post2`、`recognizer==1.4`。
- 尽量局部修复，避免大范围改动业务逻辑。
- 让错误日志能区分“导入兼容问题”和“模型下载/加载问题”。
- 验证修复后，CAPTCHA 求解入口不再因旧导入路径直接失败；如果模型下载仍需时间，应表现为下载/加载过程而非立即异常退出。

## Acceptance Criteria

- [ ] 运行 CAPTCHA 求解入口时，不再出现 `No module named 'hcaptcha_challenger.agent'`
- [ ] `page.solve_hcaptcha()` 的依赖链能在当前环境中正常导入
- [ ] 本地模型下载/加载路径仍被保留且不会被本次修复绕过
- [ ] 至少有一项本地验证证明修复生效（导入测试、最小运行测试或日志验证）

## Notes

- 用户已确认：大模型是必要的，问题重点在下载/运行链路而不是移除模型。
- 当前证据显示：`botright.modules.hcaptcha` 仍依赖旧 API `hcaptcha_challenger.agent`，而已安装的 `hcaptcha_challenger` 提供的是新版 `hcaptcha_challenger.agents.*`。
- 在 CAPTCHA 修复完成后，用户追加了下载体验需求：新下载与重下载的 MP3 需要内嵌封面图和歌词，且应支持对历史本地下载目录做无重下载的批量标签补写。
- 用户随后要求参考 `gcui-art/suno-api`，增加 OpenAI 风格请求兼容层，重点是接收 `/v1/chat/completions` 风格的 `messages[]` 输入，而不是完整复制 OpenAI 全协议行为。
