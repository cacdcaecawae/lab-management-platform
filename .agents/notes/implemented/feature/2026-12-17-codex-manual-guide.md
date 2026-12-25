# Agent Note: 在本地 Codex 页面引导成员手动配置

Status: implemented

## Problem

[本地 Codex](2026-12-16-codex-access.md)只显示一次完整密钥。学生手抄地址和模型容易填错。Mac 上从程序坞打开的应用与终端还可能使用不同的环境变量。成员希望保留原来的个人订阅。

## Decision

2026-12-25 起，Mac 的临时启动命令、手动添加和演示视频由[一条配置命令](2026-12-24-codex-images.md)取代，下文相关内容保留为历史。Windows 手动步骤仍有效。

[按系统切换配置步骤](2026-12-19-codex-setup-page.md)后，成员在桌面版内置的「添加」菜单填写接口地址和密钥变量名，无需编辑配置文件。两项分别复制。连续复制时合并相同提示，避免挡住手机上的步骤。Mac 使用自带的 zsh 隐藏输入，先运行提示命令，再粘贴密钥。成员可以在桌面版切回个人提供商，再新建对话。

## Alternatives considered

专用 Mac 安装程序需要另行分发和维护。带密钥的命令可能留下终端历史。自动写入个人默认配置会改变用户已有会话的使用习惯。

## Consequences

[新版桌面应用](https://help.openai.com/en/articles/20001276-moving-to-the-new-chatgpt-desktop-app)叫 ChatGPT，Codex 是其中一个视图。[网关表单](https://learn.chatgpt.com/docs/enterprise/connect-to-a-gateway?gateway-auth=api-key)只收密钥的环境变量名。已能读取变量的成员可以直接跟着动画点选，无需运行命令。Mac 临时启动命令收在「查看 Mac 配置步骤」，在子 shell 中读取变量，避免后续无关程序继承它。

用本站视频和浏览器的播放控件演示鼠标点击及局部放大。成员点播放后才加载。画面使用示意界面，避免录入真实桌面、地址和个人信息。客户端的界面变动时需一并核对演示与文字步骤。

使用临时启动方式时，完全退出应用后要重新设置临时变量。刷新密钥后，所有旧设备都要更新。配置步骤和排错见[Mac 使用说明](../../../../docs/codex-mac.md)。

浏览器检查了两种布局与键盘复制。用 Linux 上的 zsh 验证了实际复制出来的命令，输入未回显，命令历史不包含模拟密钥，子进程能读取变量。合并后的复核把第 3 步改成 `printf` 加 `read -rs`：原来的 `read -rs '变量?提示'` 只有 zsh 认，从 bash 迁移来的 Mac 账号、Linux 和 Git Bash 会直接报错。新命令在 bash 和 zsh 下都验证过。页面上的说明同时删短，完整步骤留在 Mac 使用说明里。Windows 桌面版随附的 App Server 在两个模拟接口上并发完成了个人和课题组对话，重启后再次验证了请求去向。Mac 桌面版的环境变量读取仍需真机确认。
