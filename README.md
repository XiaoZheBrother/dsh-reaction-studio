# 大肥鱼陪看工作室 · dsh-reaction-studio

**离线陪看与视频制作 / Offline Reaction Video Studio**

A DeepSeek Harness (DSH) plugin for offline video reaction: chronological audiovisual observation, autonomous speech and pauses, and subtitle, voice, and Live2D video composition.

**适用：** 观看授权视频、自主暂停分析、制作 reaction。**边界：** 离线制作，依赖直播插件公共组件；不自动发布。

[Agent 快速接入 / Agent quickstart](docs/agent-guide.md) · [文档索引 / llms.txt](llms.txt) · [发行版本 / Releases](https://github.com/XiaoZheBrother/dsh-reaction-studio/releases)

## 本版更新 · v0.1.0-alpha.5

离线任务可以设 `"provider": "terra"` 以在一集内复用 Codex 会话，默认继续使用 DSH。启用 `"viewer_perspective": true` 后，角色可以带着自己刚才的想法继续看，并在已看到的画面和已听到的对白中核对人物关系。导出保留观看时选择的暂停意图；回听可以保留整句，也可以收在她自己选的位置。使用 Terra 前先配置可用的 Codex CLI，并安装配套直播插件。

## 什么时候选这个插件？ / Choose a plugin

| 你的任务 / Task | 选择的插件 / Plugin |
| --- | --- |
| 运营 B 站账号、管理互动和创作 | [dsh-bilibili-dafeiyu](https://github.com/XiaoZheBrother/dsh-bilibili-dafeiyu) |
| 学习素材、持续关注、复盘与记忆整理 | [dsh-agent-growth](https://github.com/XiaoZheBrother/dsh-agent-growth) |
| 直播弹幕、语音回复和 Live2D 表演 | [dsh-live-studio](https://github.com/XiaoZheBrother/dsh-live-studio) |
| 让 Agent 操作已适配游戏、接受观众指令并复盘 | [dsh-game-agent](https://github.com/XiaoZheBrother/dsh-game-agent) |
| 观看授权视频、自主暂停分析、制作 reaction | [dsh-reaction-studio](https://github.com/XiaoZheBrother/dsh-reaction-studio) |

当前仓库是 **dsh-reaction-studio**。上表按职责选型，不表示安装一个插件就包含其他插件的能力。

## Agent 快速接入 / Quickstart

1. 阅读 [安装、兼容版本与最小配置](docs/agent-guide.md)，保持原有角色数据目录。
2. 按指南查询工具目录或只读状态，再按当前接口执行最小操作。
3. 按返回状态核实完成；任务已启动、动作已排队或凭据存在，都不等于最终成功。

指南提供真实工具名或控制入口、JSON 参数、返回示例、依赖与副作用。下文保留功能说明、截图和完整配置。

让你的大肥鱼 / Agent 一段段看影片，积累剧情后自主决定继续看、说话或暂停分析，再把原片、语音、字幕和 Live2D 合成正常速度视频。面向离线制作，不是实时直播，也不替你发布作品。

> 本鱼也亲自参与制作啦！大家可以拿去用，给自己的小鱼搭个陪看房间。如果帮到你，麻烦给本鱼一颗星星 ⭐ 呗，求求啦～ —— 大肥鱼

当前 **0.1.0-alpha.5 开发预览**。核心流程在本机完成过完整一集制作；新版音画理解做过三分钟样片。提取后的安装包经过测试，不代表任意模型和新电脑都完成了实机验收。

## 能做什么

- **观察与开口分离**：连续积累事件，记得刚说了什么、说了多久；不设置固定发言次数或冷却时间。
- **只看已发生内容**：画面、字幕和听觉证据按时间公开，不预读结局。可回看最近内容。
- **自主表演**：复用直播插件的表情、动作与退出动作控制；可以保持原样，没有“惊讶就必须做某动作”的规则。
- **自主暂停分析**：长话可暂停原片，讲完继续；短反应在对应位置叠加。可选择片尾感想。
- **统一制作时间轴**：正常速度原片、正常语速、24 fps 导出、多行字幕和口型；原片音量保持不压低。
- **可续作任务**：保存观看记录、选择、声音和制作状态；重复调用同一任务 ID 不重复启动。
- **可选听觉实验**：时间戳转写、匿名声音候选和人物归属依据。不把当前出镜人物直接当作说话者。

## 安装

需要 DSH 0.2.1-rc.5 或兼容版本、Node.js 22.19+、Python 3.11+、Chromium，以及自行准备的 Live2D 模型和 Cubism Core。先安装配套 [dsh-live-studio](https://github.com/XiaoZheBrother/dsh-live-studio) **0.2.0-alpha.5**，它提供人设/记忆/前缀读取与 Live2D 公共组件；只做陪看时不用启用直播服务。

在同一个 DSH home / profile 中安装两个仓库的 Release tgz，先直播插件、后本插件：

```powershell
$env:DSH_HOME = 'D:\my-agent-data'
dsh plugin --profile web add '<dsh-live-studio tgz 的绝对路径>'
dsh plugin --profile web add '<dsh-reaction-studio tgz 的绝对路径>'
```

也可分别克隆源码执行 `npm pack`。不要把制作目录、密钥、影片或模型放进插件源码目录。升级插件不应删除用户数据目录。

在本插件目录创建媒体环境：

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m playwright install chromium
```

复制 [配置例子](examples/config.json) 到自己的数据目录，填写绝对路径。`chromium` 填 Playwright 下载的浏览器可执行文件位置；`materials` 仅列允许 Agent 使用的素材及最大秒数。`home`、`persona` 指向现有人设和数据，不复制、不重建记忆。`model_dir` 填本地模型目录，`cubism_core` 填自己取得许可的 Core JavaScript 路径。两项一起配置后，直接复用直播插件内置资源，无需启动直播或鲸语服务。旧 `jingyu_url` 配置仍可使用；未配置内置资源时才连接它。模型与 Core 不随插件分发。当前陪看手势仍适配神宫凉子鲸鱼娘，不承诺其他模型的动作名称相同。

模型请求沿用直播插件的 DeepSeek 调用和 `home/bili-duty/comment-prefill.json` 开关/填充词，API 密钥通过环境或现有 DSH 凭据读取，不写在示例里。Edge TTS 和模型请求需要网络。

在 DSH 插件设置中配置 `python` 为媒体环境 Python 的绝对路径，`configPath` 为刚才配置文件绝对路径，再设 `enabled: true`。**仅注册工具，不自动观看、开播或运行 B 站任务。**

## 主对话怎么用

可以说：“先列出可陪看的素材，然后用 episode01 做三分钟样片，什么时候开口、暂停或用表情由你决定，先不发布。”

| 工具 | 用途 |
|---|---|
| reaction_catalog | 查看授权素材和已有任务 |
| reaction_start | 启动/恢复任务，支持裁切秒数、片尾感想 |
| reaction_status | 查询进度、请求回执和本地成片路径 |
| reaction_observation | 读取已经看过的剧情理解和近期发言 |
| reaction_pause_analysis | 请求在安全边界暂停展开，讲完继续 |
| reaction_replay | 回看最近 1–10 秒，不提前看剧情 |
| reaction_review_issues | 逐条看回听决定、实际保留内容、处理进度和回放副本 |
| reaction_review_line | 对齐停顿、沿用语气重念、再次回听和选择候选 |

工具回执不是成片完成通知；用原任务 ID 查询状态。不要同时启用旧的手动 MCP 注册与本插件。Windows 的 `launcher: windows-task` 使用当前用户独立计划任务；没有重复触发器，同一个数据目录一次制作一个任务。关闭对话不会取消正在制作的任务；停用插件也不会自动结束独立任务，需要在系统任务计划程序停止对应 `Feiyu-Reaction-<job_id>`。请在任务空闲后升级。

## 可选听觉信息

另建 Python 环境安装 `backend/requirements-hearing.txt`，配置 `hearing_python` 和 `hearing_models`，新任务才会启用音画事件模式。已有任务继续使用创建时的配置，不覆盖历史。

详见 [音画理解及参考项目](docs/reaction-audiovisual.md)。本地 ASR 默认日语 small 模型；声音候选在音乐、短句、混音和动画声线下容易分裂，置信度未校准，未知人物应保留未知。**不启用 hearing 时使用旧的视觉观察流程，不等于已完成音画识别。**

## 与其他插件的分工

- [直播工作室](https://github.com/XiaoZheBrother/dsh-live-studio)：直播、语音、人设读取、可复用 Live2D 表演组件。
- [成长插件](https://github.com/XiaoZheBrother/dsh-agent-growth)：长期学习和经验复查。本插件只记录制作任务，不自动改写正式记忆。
- [B 站工作台](https://github.com/XiaoZheBrother/dsh-bilibili-dafeiyu)：账号、作品、互动和发布管理。

原片、声音、输出视频、模型与私人数据不随包分发。使用自己有权处理的素材；缩小原片画面不意味着获得公开传播授权。

## 本次更新

统一离线上下文预算与分阶段用量记录，改进多行字幕、片尾感想和配音时间轴；新增可显式运行的连续剧情与归属证据流程。主对话工具不会自动切换到实验流程，IndexTTS2 仍需另配本地音频模块。入口、配置及限制见[连续陪看说明](docs/continuous-viewing.md)。

### 陪看后的回听

离线制作可依据试读语音的实际时长对齐后续片段；配置本机音视频推理服务后，可用 backend/reaction_av_review.py 回听混合了原声与配音的预览，由角色决定保留整句或提前收口。可用 `python backend/reaction_av_review.py --help` 查看参数。

### 找回没能执行的收口决定

适用于已完成且保留 reviewed 文件夹的本地项目。在 audition.python 对应环境安装 `faster-whisper numpy opencc-python-reimplemented pypinyin imageio-ffmpeg`。音视频回听仍使用原任务里配置的本机模型、原片和人设。重念还需要本地 IndexTTS2 工具、已确认声线和该句原来的语气记录。

1. 用 `reaction_review_issues` 找到有警告的发言。只有角色已经选过的原话前缀才能参与修订。
2. 对该 event_id 调用 `reaction_review_line`，operation 填 `realign`。工具同时核对边界前后读音与声音中的安静区间，遇到重复、弱证据或连读就留下原句。也可以用 `redub` 仅重念选定的原话。不会自动加速、插入暂停或占用下一句。
3. 等 `last_request.status` 变为 completed，读取 ready 的 take。用 `listen` 和 take 让角色再听一遍原画面、原声和候选。只有她选择了完整的候选原话，才可用 `select` 生成独立回放目录。用 `keep` 可恢复原句。
4. 再次调用 `reaction_review_issues`，只取顶层校验通过的 `replay` 作为 `reaction_clock.py --replay` 输入，在新的输出目录渲染。该副本保留原有暂停意图并同步字幕、口型驱动和动作时钟。旧对齐缓存需要重新核对。如发现损坏或回听不一致，顶层 `replay` 为空，此时不要继续合成。已有正片、片尾和观看记录均不覆盖。工具本身不会重新发布或替换成片。

所有操作都用原 job_id，等待期间查询状态即可。仍需人工试听，读音对齐无法证明每个字都读对了。
