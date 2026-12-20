# 安装与运行（Windows，实验版）

每人每台电脑负责一个 TikTok 账号。需要 Python 3.11+、Node.js/npm、已安装并登录的 Codex CLI、Chrome，以及使用者自己的 Notion 集成。先按 ONBOARDING.md 确认身份、主题和授权。以下命令在解压后的仓库目录运行。

## 1. 安装依赖与初始化

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
codex login status
```

复制 account-profile.example.json 为 .tiktok-ops/profile.json，按 ONBOARDING.md 填写。确认后设置 confirmed_at；核心主题、真实账号、身份、运营目标及 Notion data source ID 必填。runtime 中的端口、时区、日上限与间隔可配置。一个安装目录固定负责一个账号。

```powershell
.\.venv\Scripts\python.exe initialize.py --profile .tiktok-ops/profile.json
```

初始化生成 config.json、state.json 和 logs/。重复运行会拒绝覆盖，保护已有状态。profile.enabled 仅是资料模板字段，实际发布开关是 config.json 的 armed，由 runner.py arm/disarm 管理。

## 2. 浏览器和 Codex

关闭本次准备使用的专用 Chrome 后，以独立 profile 启动（路径按本机安装位置填写）：

```powershell
Start-Process -FilePath 'C:\Program Files\Google\Chrome\Application\chrome.exe' -ArgumentList @('--remote-debugging-port=9333', ('--user-data-dir="' + (Join-Path $PWD 'chrome_profile') + '"'), '--mute-audio', 'https://www.tiktok.com/') -WindowStyle Hidden
```

首次登录需要自己打开专用浏览器窗口完成。不要使用日常浏览器 profile，不对外开放调试端口。运行 browser_runtime.py --prepare 检查连通与静音；检查成功仅代表页面可访问。

配置 Codex MCP 的 chrome-devtools 为 command="npx"。运行器会为此服务器传入 `-y chrome-devtools-mcp --browserUrl=<本机端口> --no-usage-statistics`。安装路径由使用者的 Codex 环境决定，需先在交互会话中确认浏览器工具可用。

```toml
[mcp_servers.chrome-devtools]
command = "npx"
args = ["-y", "chrome-devtools-mcp", "--browserUrl=http://127.0.0.1:9333", "--no-usage-statistics"]
```

首次运行在 Codex 中检查所需命令与浏览器工具是否获得授权。非交互 `codex exec` 无法代替使用者点击审批；不同发行版的权限选项可能不同。保留本机审批政策，程序不自动降低权限。若提示 workspace routing discovery failed 或服务 HTTP 403，检查本机 Codex 连接和服务状态；它不是 TikTok 的风控结论，不应切换视频反复尝试写入。

## 3. Notion

创建并分享给集成一个独立回帖数据库，将实际 **data source ID** 填入 profile。NOTION_TOKEN 放在本机环境变量或凭据管理器中，不写入 profile、仓库或聊天。后台任务也必须能读取此变量；更改用户环境变量后，重新启动运行环境使其生效。

数据库列（中文名需完全一致）：

| 列名 | 类型 |
|---|---|
| 记录标题 | Title |
| 序号、平台、板块 / 创作者、原帖标题、回帖内容、账号、备注、中文摘要、精确时间（上海时区） | Text |
| 原帖链接、回帖链接 | URL |
| 回帖时间 | Date |
| 回帖前评论数 | Number |
| 状态 | Select，包含“已发布” |

精确时间列沿用现有兼容名称；值按本机配置时区写入 `YYYY-MM-DD HH:mm:ss`，不加时区后缀。如果使用其他时区，请在数据库说明中标明，避免名称歧义。点赞结果不写入 Notion。

```powershell
.\.venv\Scripts\python.exe notion_social_log.py inspect
```

## 4. 验证、启用与后台运行

```powershell
.\.venv\Scripts\python.exe -m unittest discover -v
.\.venv\Scripts\python.exe browser_runtime.py --prepare
.\.venv\Scripts\python.exe runner.py status
# 仅在使用者明确授权发布后执行：
.\.venv\Scripts\python.exe runner.py arm
.\.venv\Scripts\python.exe runner.py run-once --platform tiktok
```

核对首条评论、Notion 及时间后，如用户需要后台运行，再执行 `./install-task.ps1`。它创建一个每 5 分钟检查一次的任务，用 pythonw 避免弹终端，发送仍遵守间隔和日上限。电脑必须开机、用户已登录、网络和专用 Chrome 可用；不保证睡眠或退出登录后运行。不要安装第二个同账号任务。

停止发送：`runner.py disarm`。暂停调度：任务计划程序中禁用 TikTok Comment Workflow。不要删除日志、锁或账本来强制继续。每个正常轮次最多一个提交；`--force` 也不绕过发布开关、最短间隔和日上限。

## 5. 故障恢复与更新

- `comment_action.py pending` 查看未完成操作。
- `comment_action.py reconcile --operation <id>` 只核验/补记，不重复提交。submitting 状态需先打开对应视频并能看到本人评论；不能确认时保留待核验。
- Notion POST 超时后保留创建标记，必须找到已创建记录或人工核对，程序不会盲目再次创建。
- 平台验证码、明确限制或重复互动失败时停止写入，按实际提示处理。
- 发布目录可 `git pull --ff-only` 更新代码；保留 `.tiktok-ops/`、config.json、state.json、comments.sqlite3、logs/ 和 chrome_profile/。更新前暂停调度并等待当前轮结束，更新测试后再恢复。

任务状态与 attention.json 是本地记录。尚无 Slack/邮件等主动通知适配器，不能把它当成已送达告警。
