# 大肥鱼陪看工作室

让大肥鱼或你的 Agent 边看边反应，把原片、配音、字幕和 Live2D 合成一条本地视频。她只看到当前进度之前的内容，可以沉默、回看，或暂停下来聊几句。

[npm 0.1.0-alpha.7](https://www.npmjs.com/package/@xiaozhebrother/dsh-reaction-studio) · [配置与回听](docs/setup.md) · [Agent 工具](docs/agent-guide.md) · [文档索引](llms.txt) · [授权说明](NOTICE.md)

> 从旧版迁移时，先等任务结束，停用并移除同一 profile 中的无作用域旧包。沿用原来的 `DSH_HOME` 和数据目录，避免重复加载。

```powershell
dsh plugin --profile web add "@xiaozhebrother/dsh-live-studio@0.2.0-alpha.7"
dsh plugin --profile web add "@xiaozhebrother/dsh-reaction-studio@0.1.0-alpha.7"
```

## 安装

开发预览版已在 Windows 上验证。准备 DSH、Node.js 22.19+、Python 3.11+、Chromium，以及有权使用的 Live2D 模型与 Cubism Core。

1. 在同一个 DSH `web` 环境先装 直播插件，再装陪看插件。只复用公共组件，无需开播。
2. 按[环境配置](docs/setup.md)安装依赖，把[配置模板](examples/config.json)复制到数据目录，填好人设、模型路径和允许观看的素材与时长。
3. 在 DSH 设置中指定 `python` 和 `configPath` 的绝对路径，启用插件。已有同名 MCP 工具时只保留一个入口。

## 试一段

> 先列出能看的素材。用 episode01 看前三分钟，什么时候说、要不要暂停由你决定。做完给我看样片。

从 `reaction_catalog` 选素材。用 `reaction_start` 指定任务号，`reaction_status` 查看进度和成片。中断后用原任务号和原参数再次调用 `reaction_start`。默认使用视觉观察，转写和声音线索需要[另行配置](docs/reaction-audiovisual.md)。

想改一句时，可以让她[结合画面和原声再听](docs/setup.md#回听与局部修订)，保留整句、重新对齐或重念。改动输出到独立副本，原片和观看记录保留。插件不代发视频。

> 本鱼也参与制作啦！如果陪看时刚好聊到你在想的事，给本鱼一颗星星 ⭐ 呗。
