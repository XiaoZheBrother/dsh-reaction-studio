# 配置陪看工作室

## 准备环境

需要 DSH 0.2.1-rc.5 或兼容版本、Node.js 22.19+、Python 3.11+、Chromium，以及自行准备的 Live2D 模型和 Cubism Core。先安装配套 [dsh-live-studio](https://github.com/XiaoZheBrother/dsh-live-studio) **0.2.0-alpha.7**，它提供人设/记忆/前缀读取与 Live2D 公共组件。只做陪看时不用启用直播服务。

在同一个 DSH home / profile 中安装两个 npm 包，先直播插件、后本插件：

```powershell
$env:DSH_HOME = 'D:\my-agent-data'
dsh plugin --profile web add "@xiaozhebrother/dsh-live-studio@0.2.0-alpha.7"
dsh plugin --profile web add "@xiaozhebrother/dsh-reaction-studio@0.1.0-alpha.7"
```

升级沿用已有数据目录。以下示例在插件目录运行，虚拟环境放在安装目录外。使用已有 Python 环境时请复用它。

```powershell
$media = Join-Path $env:DSH_HOME 'reaction-venv'
py -3.11 -m venv $media
& "$media/Scripts/python.exe" -m pip install -r requirements.txt
& "$media/Scripts/python.exe" -m playwright install chromium
```

复制 [配置例子](../examples/config.json) 到自己的数据目录，填写绝对路径。`chromium` 填 Playwright 下载的浏览器可执行文件位置。`materials` 仅列允许 Agent 使用的素材及最大秒数。`home`、`persona` 指向现有人设和数据，不复制、不重建记忆。`model_dir` 填本地模型目录，`cubism_core` 填自己取得许可的 Core JavaScript 路径。两项一起配置后，直接复用直播插件内置资源，无需启动直播或鲸语服务。旧 `jingyu_url` 配置仍可使用。未配置内置资源时才连接它。模型与 Core 不随插件分发。当前陪看手势仍适配神宫凉子鲸鱼娘，不承诺其他模型的动作名称相同。

在 DSH 插件设置中配置 `python` 为媒体环境 Python 的绝对路径，`configPath` 为刚才配置文件绝对路径，再设 `enabled: true`。**仅注册工具，不自动观看、开播或运行 B 站任务。**

## 第一次观看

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

工具回执不是成片完成通知。用原任务 ID 查询状态。不要同时启用旧的手动 MCP 注册与本插件。Windows 的 `launcher: windows-task` 使用当前用户独立计划任务。没有重复触发器，同一个数据目录一次制作一个任务。关闭对话不会取消正在制作的任务。停用插件也不会自动结束独立任务，需要在系统任务计划程序停止对应 `Feiyu-Reaction-<job_id>`。请在任务空闲后升级。

要让一集使用同一个 Terra 会话，在支持的离线任务中设置 `"provider": "terra"`。默认使用 DSH。启用 `viewer_perspective` 后，角色结合已看到的剧情和自己的想法决定是否开口。使用 Terra 需要配置好 Codex CLI。模型请求和 Edge TTS 可能需要网络，沿用现有凭据，不要把密钥放在示例文件中。

## 可选听觉信息

另建 Python 环境安装 `backend/requirements-hearing.txt`，配置 `hearing_python` 和 `hearing_models`，新任务才会启用音画事件模式。已有任务继续使用创建时的配置，不覆盖历史。

详见 [音画理解及参考项目](reaction-audiovisual.md)。本地 ASR 默认日语 small 模型。声音候选在音乐、短句、混音和动画声线下容易分裂，置信度未校准，未知人物应保留未知。**不启用 hearing 时使用旧的视觉观察流程，不等于已完成音画识别。**

[连续陪看](continuous-viewing.md)介绍了上下文、分阶段用量和人物归属证据。IndexTTS2 需要另外配置本地语音环境。使用前请确认素材和软件授权，导出画中画不会改变原片的授权范围。

## 回听与局部修订

离线制作可依据试读语音的实际时长对齐后续片段。配置本机音视频推理服务后，可用 backend/reaction_av_review.py 回听混合了原声与配音的预览，由角色决定保留整句或提前收口。可用 `python backend/reaction_av_review.py --help` 查看参数。

适用于已完成且保留 reviewed 文件夹的本地项目。在 audition.python 对应环境安装 `faster-whisper numpy opencc-python-reimplemented pypinyin imageio-ffmpeg`。音视频回听仍使用原任务里配置的本机模型、原片和人设。重念还需要本地 IndexTTS2 工具、已确认声线和该句原来的语气记录。

1. 用 `reaction_review_issues` 找到有警告的发言。只有角色已经选过的原话前缀才能参与修订。
2. 对该 event_id 调用 `reaction_review_line`，operation 填 `realign`。工具同时核对边界前后读音与声音中的安静区间，遇到重复、弱证据或连读就留下原句。也可以用 `redub` 仅重念选定的原话。不会自动加速、插入暂停或占用下一句。
3. 等 `last_request.status` 变为 completed，读取 ready 的 take。用 `listen` 和 take 让角色再听一遍原画面、原声和候选。只有她选择了完整的候选原话，才可用 `select` 生成独立回放目录。用 `keep` 可恢复原句。
4. 再次调用 `reaction_review_issues`，只取顶层校验通过的 `replay` 作为 `reaction_clock.py --replay` 输入，在新的输出目录渲染。该副本保留原有暂停意图并同步字幕、口型驱动和动作时钟。旧对齐缓存需要重新核对。如发现损坏或回听不一致，顶层 `replay` 为空，此时不要继续合成。已有正片、片尾和观看记录均不覆盖。工具本身不会重新发布或替换成片。

所有操作都用原 job_id，等待期间查询状态即可。仍需人工试听，读音对齐无法证明每个字都读对了。
