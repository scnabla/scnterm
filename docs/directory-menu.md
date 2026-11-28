# 本地与 SSH 常用目录

ScnTerm 的常用目录菜单支持本地终端和内置 SSH 会话。本地标签页和分屏共享本地收藏，每个 SSH 连接单独保存远端收藏。菜单只显示当前会话对应的列表。

## 配置快捷键

在主 Lua 的现有 `config.keys` 表中增加：

```lua
{ key = 'p', mods = 'ALT', action = wezterm.action.ShowDirectoryMenu },
```

如果需要同时兼容未包含目录菜单的旧版本，可以在 `config.keys` 定义后、`return config` 前添加：

```lua
local supported, action = pcall(function()
  return wezterm.action.ShowDirectoryMenu
end)
if supported then
  table.insert(config.keys, { key = 'p', mods = 'ALT', action = action })
end
```

## 菜单操作

在本地 Shell 提示符按 `Alt+P`。使用内置 SSH 时，通过 `Alt+L` 建立连接，再在远端 Shell 提示符按 `Alt+P`。

| 操作 | 行为 |
| --- | --- |
| `↑`、`↓` | 移动当前选择 |
| 选中“添加当前目录”后按回车 | 读取当前 Shell 的目录并保存，重复添加不产生重复记录 |
| 选中已保存的路径后按回车 | 在当前窗格切换目录，关闭菜单 |
| `-` | 删除选中的目录记录，菜单继续显示；磁盘上的目录和文件不受影响 |
| `Esc` | 关闭菜单 |

选中项使用亮橘黄色文字、加粗及箭头标记。列表超过窗口高度时随选择滚动。删除最后一条记录后仍保留“添加当前目录”。

连接名称、实际主机、端口和用户名共同区分列表。相同连接的新标签页和分屏共享已保存目录；更换连接目标或用户名后使用另一份列表。

## 本地 Shell

在本地选择目录后，当前窗格保留正在编辑的命令和光标位置。例如输入 `git status` 后按 `Alt+P` 选中项目目录，回到提示符后按回车才会执行 `git status`。“添加当前目录”读取同一 Shell 的工作目录；按 `Esc` 取消选择会保留当前目录和输入。

Bash 在编辑同一行时可能继续显示切换前的提示符，实际工作目录已切换，当前输入仍需按回车才会执行。执行后，Bash 会重新显示提示符。

| 本地 Shell | 启用方式 |
| --- | --- |
| Linux、macOS 上的 Bash | 新开交互式窗格时通过 `PROMPT_COMMAND` 注册按键。若启动配置覆盖了该变量，可在提示符执行下方命令 |
| Linux、macOS 上的 Zsh | 在当前提示符执行下方命令，或将它加入个人 `.zshrc`，使新窗格自动启用 |
| PowerShell 7、Windows PowerShell | 直接启动交互式 PowerShell 时通过 PSReadLine 注册按键，支持文件系统目录、Windows 盘符和共享路径 |

Bash 和 Zsh 的启用命令：

```sh
[[ -z ${SCNTERM_DIRECTORY_REQUEST:-} ]] || source <("$WEZTERM_EXECUTABLE_DIR/wezterm" directory-shell-integration)
```

本地菜单通过 Shell 行编辑器的 `Ctrl+X`、`Ctrl+G` 组合键处理请求，路径按原文传递，支持中文、空格、引号及 Shell 特殊字符。Bash 和 Zsh 需要 `base64` 和 `tr`。未适配的 Shell、正在运行的其他前台程序或尚未启用目录按键的会话，会在菜单中提示原因。串口、WSL 域和自定义 Exec 域不使用本地收藏。

## SSH 添加与切换目录

通过 `Alt+L` 新建内置 SSH 连接后，在远端 Bash 或 Zsh 提示符按 `Alt+P`。即使已经输入半行命令，也可以添加当前目录或进入收藏目录。原命令和光标留在当前窗格，按回车才会执行。直接按 `Esc` 关闭菜单会保留原目录和输入。

远端支持 Bash 4.4 及以上版本的 Readline 和 Zsh 的 ZLE 行编辑器。ScnTerm 在连接启动时为当前 Shell 注册按键。若提示“当前 SSH 会话未就绪”，先退出正在运行的程序并回到主提示符；升级前已打开的连接需要重新建立。其他 Shell、禁用行编辑或启动配置覆盖相关设置时，只能浏览、删除本机收藏。在本地窗格手动执行 `ssh` 命令不属于内置 SSH 会话。

“添加当前目录”由当前 Shell 直接读取 `$PWD`。选择收藏时，路径通过同一 SSH 连接的独立通道交给当前行编辑器，支持中文、空格、引号及 Shell 特殊字符。服务器需要 `sh`、`base64`、`tr`、`mktemp` 等常规命令、可写的 `/tmp` 及可用的 SSH 命令通道。临时文件仅供本次操作或会话使用，服务器上的个人启动配置保持原样。目录无法进入或通道不可用时，菜单显示错误。

## 本地保存

目录记录默认保存在主 Lua 所在目录下的 `scnterm-directory-bookmarks.json`，关闭菜单或重启程序后保留。第一次添加目录时创建文件。

主 Lua 可指定其他记录文件：

```lua
config.directory_bookmarks_file = 'data/scnterm-directory-bookmarks.json'
```

相对路径按主 Lua 所在目录计算，不随程序启动位置改变。Windows 绝对路径可写成：

```lua
config.directory_bookmarks_file = 'D:/ScnTerm-data/directories.json'
```

- 省略配置或设为 `nil`：使用主 Lua 同目录下的默认文件。
- 使用 `--config-file` 指定另一份主 Lua：默认文件及相对路径跟随该 Lua 所在目录。
- 没有加载主 Lua：默认使用 `~/.config/wezterm/scnterm-directory-bookmarks.json`。
- 路径必须包含文件名；空路径、控制字符和 Windows 的 `C:filename` 等不完整绝对路径不接受。
- 保存主 Lua 后，下次打开目录菜单读取新位置；已经打开的菜单继续使用打开时的文件。
- 修改位置不会自动搬动、合并或删除旧记录。需要保留已有列表时，先关闭目录菜单，把旧文件复制到新位置；新位置已有文件时先备份并核对内容。

早期版本使用 `%APPDATA%\wezterm\scnterm-directory-bookmarks.json`（Windows）或 `$XDG_DATA_HOME/wezterm/scnterm-directory-bookmarks.json`（Linux，未设置时为 `~/.local/share/wezterm/scnterm-directory-bookmarks.json`）。升级后可把旧文件复制到主 Lua 同目录，也可通过 `directory_bookmarks_file` 继续指定旧位置。

该文件属于使用记录，独立于主 Lua 配置，不包含 SSH 密码或私钥。它包含服务器标识和本地、远端目录路径，不应作为通用示例提交到配置仓库。

每个列表最多 128 个目录，最多保存 128 个列表；单条路径最多 4096 字节，整个文件最多 1 MiB。文件写入使用跨进程锁和临时文件替换。文件损坏或版本不受支持时保留原文件并提示错误。

## 代码组织

| 文件 | 职责 |
| --- | --- |
| `wezterm-gui/src/directory_menu/mod.rs` | 识别当前会话、菜单绘制、键盘交互、查询当前目录及发送切换命令 |
| `mux/src/local_directory/`、`mux/src/domain.rs` | 为原生本地 Shell 提供窗格专用请求路径和行编辑器脚本，在本地域启动 Shell 时接入 |
| `wezterm-gui/src/directory_menu/local.rs` | 核对前台 Shell 与窗格，传递本地目录请求，等待 Shell 确认 |
| `mux/src/ssh_directory/`、`mux/src/ssh.rs` | 在首次连接和新开 SSH 窗格时准备远端行编辑器，通过独立 SSH 通道传递所选目录 |
| `wezterm-gui/src/directory_menu/ssh.rs` | 核对远端 Shell 是否就绪，等待本次读取或切换的结果 |
| `wezterm-gui/src/directory_menu/storage.rs` | 连接隔离、路径校验、本地存储及并发控制 |
| `config/src/directory_menu.rs` | 记录文件路径校验、默认位置及相对路径解析 |
| `config/src/config.rs`、`config/src/lib.rs` | 注册配置字段，并在加载主 Lua 时解析路径 |
| `wezterm/src/main.rs` | 提供 `directory-shell-integration`，输出本版本内置的 Bash/Zsh 脚本 |
| `config/src/keyassignment.rs` | 注册 `ShowDirectoryMenu` 动作 |
| `wezterm-gui/src/commands.rs` | 提供命令面板名称和说明 |
| `wezterm-gui/src/main.rs` | 注册独立模块 |
| `wezterm-gui/src/termwindow/mod.rs` | 动作转发，复用现有覆盖层线程及关闭处理 |

文件读写和等待远端结果在覆盖层线程中执行，SSH 原窗格继续接收输出。
