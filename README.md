# Project EQ · 情感协处理器

Project EQ 是 Windows 桌面上的聊天辅助工具。框选聊天区域或粘贴文本后，可以校对发言人、查看有依据的情绪和需求推测，再从三种回复中挑选、修改和复制。Mock 是默认模式，无需账号或 API Key。

## Windows 快速开始

直接运行的话，可从 [GitHub Releases](https://github.com/yudanpi/ProjectEQ/releases/latest) 下载已打包的 64 位单文件版 `ProjectEQ.exe`，无需安装 Python。首次启动会显示使用协议。下文描述 `main` 分支中的功能，可能比已发布的安装包更新。

从源码运行：

1. 安装 64 位 Python 3.12。已有 Python 3.12 时可直接启动。
2. 解压整个项目，双击 `start-windows.cmd`。首次运行会创建虚拟环境并从 PyPI 安装依赖。
3. 点击 **载入示例 → 分析并生成**。在 **分析与回复** 页面查看结果，下滑查看三张可编辑的回复卡片。
4. 回到微信或 QQ，按 **Ctrl + Alt + G** 将聊天窗口设为当前来源并唤醒 Project EQ。快捷键也可从 **设置** 修改。关闭或隐藏后可通过系统托盘重新打开。鼠标左键按住顶部标题或旁边的空白可拖动，右下角可调整大小。

启动和打包脚本共用 Python 探测逻辑。脚本会检查已有虚拟环境，再依次查找 `PROJECT_EQ_PYTHON`、`py -3.12`、PATH、系统注册信息和常用安装目录。`PROJECT_EQ_PYTHON` 可设置为自定义安装的 `python.exe` 绝对路径。

如果提示找不到 64 位 Python 3.12，可从 [Python 官网](https://www.python.org/downloads/release/python-31210/) 下载 **Windows installer (64-bit)**。安装时可勾选 **Add python.exe to PATH**。安装完成后双击 `start-windows.cmd`。若提示已有 `.venv` 无法运行，先给该目录改名，再双击启动让项目重建虚拟环境。

## 工作流程

- **截图识别**。点 **截取聊天区域**，在悬浮窗口所在的显示器拖出聊天范围。预览中可继续拖动，给头像、昵称等打上实心遮盖。使用真实模型时，预览显示接收地址，点击 **发送并识别** 才会发送已遮盖后的截图。识别得到的我方、对方或未知发言可手动修正。也可直接粘贴聊天，建议标注「我：」及「对方：」。
- **分析和回复**。选择自然回复、情绪安慰、理性分析、矛盾化解、主动关心、幽默回复、措辞润色或自定义指令。后两种模式需要填写草稿或指令。使用线上模型时，点击 **分析并生成** 会直接提交聊天、草稿及本次勾选的记忆。可在设置里启用文本自动脱敏。生成时会显示动态进度，并可取消。完成后可重新生成。
- **快捷改写**。回复卡片上的 **短一点**、**更口语** 和 **更直接** 只改写选中的一条。如果用的是线上模型，点击后只发送这条回复。改写后可撤销。
- **编辑和填入**。在卡片直接编辑再复制。通过微信或 QQ 等已识别来源生成回复后，可点击 **填入输入框**。确认后有四秒手动聚焦原会话的输入框。程序核对前台窗口和剪贴板，再执行 Ctrl+V，发送由你在聊天软件里亲自完成。此操作会覆盖当前剪贴板，请在对应聊天窗口检查草稿。多个会话共用一个窗口时，需要自己确认会话对象。
- **联系人记忆**。用稳定的联系人别名分别维护关系背景、沟通习惯、情感需求、沟通禁忌、语言风格、确认过的重要事件和自定义规则。支持添加、编辑、删除、搜索和导出。AI 建议只有在弹窗确认保存后才会写入。只有勾选 **本次使用该联系人记忆** 后，请求才会包含对应条目。
- **清除数据**。在 **设置 → 使用协议与本地数据** 中，用 **清空本次会话** 清除当前截图、聊天和结果。**清空本地记忆和统计** 会删除 SQLite 中的全部记忆和用量。已经复制到系统剪贴板、手工导出的文件和已授权发出的请求由相应系统管理。每个模型地址的已存凭据可以在 **模型配置** 单独删除。

## 接入模型

| 字段 | 用法 |
|---|---|
| 接口 | 默认 Mock。优先选 Responses，兼容端点可选 Chat Completions。 |
| Base URL | 默认 `https://api.openai.com/v1`，填服务的 API 根地址。支持 HTTPS 或本机回环 HTTP。 |
| 模型 | 填服务提供的模型 ID。截图识别需要该模型和接口都支持图片输入。 |
| API Key | 保存后按 Base URL 存入 Windows 凭据管理器。留空会沿用该地址的已有凭据。 |
| 测试连接 | 发送固定测试字句，使用当前表单设置。保存模型后，聊天请求才会使用新配置。 |

可以保存多个模型，在聊天页选择本次使用的模型。启用备用模型后，主模型遇到符合条件的错误时，如果备用模型在线，窗口底部会先显示接收地址，点击 **发送给备用模型** 后才会发送。

请求采用流式传输，显示增量，结束后用 Pydantic 验证结果并渲染卡片。默认总超时 45 秒，暂时性网络错误、部分 5xx 和限流状态最多重试一次。接口返回用量时会累计输入和输出 Token，Mock 及省略用量的兼容服务不会生成虚构统计。Responses 请求使用 `store=false`，服务方的日志和保留策略依接收方而定。

## 隐私与实现

- 截图、识别结果、生成过程和原始聊天默认只在当前进程内存中保留。Qt 只在用户打开选区工具后抓取当前显示器，上传载荷使用已预览的裁剪图。
- 文本脱敏覆盖常见中国大陆手机号、邮箱、证件号与长号码。请在预览中检查姓名、地址、账号及其他可识别信息。截图中的敏感像素用手动遮盖处理。
- SQLite 文件由 Qt 的 AppLocalDataLocation 定位。通常为 `%LOCALAPPDATA%\ProjectEQ\project-eq.sqlite3`，包含设置、经确认的联系人记忆和模型用量。SQLite 与 JSON 导出为本地明文。
- 模型提示词约束事实与猜测的区分、歧义解释、以及避免施压和操控。输出仍可能漏读或误判，需要人工复核。
- 截图采用 Qt 屏幕 API，免去额外截图依赖，并复用 Qt 的显示器和 DPI 信息。Qt Essentials 包含本项目所需的 QtCore、QtGui、QtWidgets 和 QtTest。Windows 专属能力集中在 `windows.py` 和 `hotkey.py`，更换平台时可替换这两层。任务调度、模型、记忆、脱敏、提示词和结果模型各自独立。
- 磨砂背景尝试使用 Windows 11 DWM 系统背景。图形功能不可用时使用实色浅色或深色布局。

## 测试与打包

在项目路径运行：

```powershell
.\.venv\Scripts\python -m pip install -r requirements-dev.txt
.\.venv\Scripts\python -X utf8 -m pytest -q
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\build-windows.ps1
```

默认产物为 `dist\ProjectEQ\ProjectEQ.exe`，分发时保留整个文件夹。脚本加 `-OneFile` 可生成 `dist\ProjectEQ.exe`，首次打开通常需要等待解包。使用目标架构的 Windows 和 Python 运行打包。

相关文档：[OpenAI 流式响应](https://developers.openai.com/api/docs/guides/streaming-responses) · [Microsoft RegisterHotKey](https://learn.microsoft.com/windows/win32/api/winuser/nf-winuser-registerhotkey) · [PyInstaller 手册](https://pyinstaller.org/en/stable/)
