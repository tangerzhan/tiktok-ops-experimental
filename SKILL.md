---
name: tiktok-comment-workflow
description: Initialize a single local TikTok account workflow, find relevant videos, draft and publish authorized comments, and verify and log activity. Use for TikTok engagement operations; initialize the account purpose on first use.
---

# TikTok 回帖工作流

每人每台电脑负责一个账号。没有账号切换或多账号调度功能。

## 首次使用

在当前工作区读取 `.tiktok-ops/profile.json`。不存在或未完成确认时，读取 [ONBOARDING.md](ONBOARDING.md)，一次性询问必要信息，保存本机配置。不要继承仓库作者的行业、账号、达人库或发送授权。安装/下载文件不会自动执行代码；初始化在第一次调用时进行。

存在已确认配置时直接读取，仅在用户要求修改或核心信息缺失时补问。不把 Token 或浏览器登录资料写入配置。

## 执行

读取 [完整流程](WORKFLOW.md)，依照本机 profile 的主题、目标、语气、记录方式与节奏执行。检查当前浏览器实际账号与配置一致；不一致停止写入并说明，不能自行切换身份。

浏览器与记录工具需由本机环境提供。用户授权后才发送。未授权可调研和准备草稿。保持静音，提交前查重，单次提交，验证后记录，超时先核对而非重发。

默认没有后台任务；用户要求定时运行时才配置本机调度，并验证实际安装结果。不能声称安装 skill 就获得无人值守能力。

回帖结果必须有真实页面证据。按已发布、待核验、待同步分别汇报。重复跨视频互动失败时停止写入并诊断，尊重平台限制。

## 程序安装与更新

需要自动运行时读取 [INSTALL.md](INSTALL.md)。运行 initialize.py 前确认账号资料；初始化不启用发送。经用户授权才运行 runner.py arm 和安装本机任务。实际提交只通过 comment_action.py；读取不到 profile 时不得继承他人账号信息。安装目录是程序的 workspace，profile 位于该目录 .tiktok-ops/profile.json。更新保留 config.json、state.json、comments.sqlite3 与 logs/，不得删除账本以解决冲突。
