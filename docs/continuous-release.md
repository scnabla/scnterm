# 自动构建与发布

## 触发与发布范围

向 `personal` 分支推送提交后，GitHub Actions 执行 `scnterm 自动构建与发布` 工作流。代码、配置和文档的提交都会触发；仅在本地创建提交不会触发。

| 平台 | CPU 架构 | 执行内容 |
| --- | --- | --- |
| Windows | x86_64 | 编译、测试、打包并发布 |
| Ubuntu 26.04 | x86_64 | 编译、测试、打包并发布 |
| Ubuntu 22.04 | x86_64 | 编译与测试 |
| Ubuntu 24.04 | x86_64 | 编译与测试 |

各平台复用 `ci/generate-workflows.py` 中的上游构建步骤。Windows 与 Ubuntu 26.04 各自在自身编译、测试和打包成功后更新对应附件，不等待其他平台。Ubuntu 22.04、24.04 仅做兼容性检查，其失败或取消不阻挡 Windows 和 Ubuntu 26.04 发布。

macOS 不参与当前自动编译、测试和发布，也不作为 Release 更新的前置条件。

编译检查验证平台代码能否编译、链接，自动测试验证已有测试覆盖的功能。窗口显示、输入法、字体和快捷键等桌面行为需要对应系统的实机验证。

## 按时间下载

每次工作流运行独立创建发布页。默认标题使用 `ScnTerm YYYY-MM-DD HH:MM:SS 北京时间`，标签使用 `YYYYMMDD-HHMMSS`。时间取自工作流首次创建的时刻。重新运行失败任务时，同一次运行的两个平台继续使用原页面。

[最新发布](https://github.com/scnabla/scnterm/releases/latest) 提供最近一次成功发布的下载。若所需平台仍在构建或构建失败，可从 [发布历史](https://github.com/scnabla/scnterm/releases) 选择包含该平台的较早记录。原 `latest` 标签对应的页面作为历史记录保留。

自动推送使用时间标识。仅仓库所有者在 GitHub Actions 手动启动工作流并明确填写 `version` 时，标题和标签才使用指定版本号。版本号可带 `v` 前缀，包含两至四段数字和可选的预发布后缀。已被其他发布使用的标签不能重复指定。

| 文件 | 用途 |
| --- | --- |
| `scnterm-windows-x64.zip` | Windows 便携包 |
| `scnterm-windows-x64-setup.exe` | Windows 安装程序 |
| `scnterm-ubuntu26.04-amd64.deb` | Ubuntu 26.04 安装包 |
| `scnterm-ubuntu26.04-amd64.tar.xz` | Ubuntu 26.04 文件归档 |
| `scnterm-ubuntu26.04-x64.AppImage` | Linux AppImage |
| `scnterm-ubuntu26.04-x64.AppImage.zsync` | AppImage 更新所需的校验数据 |
| `scnterm-src.tar.gz` | 随 Ubuntu 26.04 更新的源码包，包含上游脚本收集的子模块 |
| `SHA256SUMS` | 安装包与构建信息的 SHA-256 校验值 |
| `build-info.json` | 各平台的源码提交、工作流运行地址及安装包校验值 |

下载文件和解压后的外层目录使用 scnterm 名称。命令名称、系统安装包标识以及配置路径沿用 WezTerm。应用标识与安装路径的调整按独立任务处理。

在 `build-info.json` 中，`commit` 和 `run_url` 分别指向本次源码提交和工作流记录。`platform_builds` 列出已发布的平台，同一页的安装包来自同一次构建。

## 发布条件

- 构建和测试任务只有仓库读取权限。发布任务可以读取运行时间并写入发布页。
- 首个平台通过编译、测试和打包后，发布任务创建草稿，上传并核对附件大小和 SHA-256 校验值，校验完成后公开。
- 后续平台通过后，将附件补到同一页，同时更新 `build-info.json` 和 `SHA256SUMS`。各平台的发布任务依次执行，编译和测试并行执行。
- 如果旧构建的某个平台较晚完成，其附件归入对应的历史页面。最新下载入口继续指向较新的构建。
- GitHub 逐个上传附件。上传中断时，可在原工作流中重跑失败任务，重新校验该平台的产物并补全清单。

## 修改平台列表

编辑 `ci/generate-scnterm-workflow.py`：

```python
ENABLED_PLATFORMS = ('ubuntu26.04', 'windows')
CHECK_ONLY_PLATFORMS = ('ubuntu22.04', 'ubuntu24.04')
```

`ENABLED_PLATFORMS` 指定发布安装包的平台；`CHECK_ONLY_PLATFORMS` 指定只编译与测试的平台。同一平台不能同时出现在两个列表中。

现有生成器可选择 `ubuntu22.04`、`ubuntu24.04`、`ubuntu26.04`、`debian12`、`centos9`、`fedora41`、`macos`、`windows`。例如，需要发布 Ubuntu 24.04 安装包时，将 `ubuntu24.04` 从仅检查列表移到发布列表。

修改后重新生成工作流并检查发布脚本：

```bash
PYTHONDONTWRITEBYTECODE=1 python3 ci/generate-scnterm-workflow.py
PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s ci/tests -p 'test_scnterm_*.py' -v
git diff --check
```

将生成器和 `.github/workflows/scnterm-release.yml` 一起提交并推送到 `personal`。日常功能修改不需要重新生成工作流。

若重新启用 macOS，生成器使用 `macos-15-intel` 构建 Intel 和 Apple Silicon 通用包，测试运行于 Intel 目标，不使用 Apple 签名和公证凭据。

## 手动重跑与上游同步

在 GitHub 仓库的 Actions 页面打开 `scnterm 自动构建与发布`，选择 `Run workflow`，分支选择 `personal`。也可在失败的运行记录中选择重新运行失败任务。

`personal` 分支的 `.github/workflows/` 只保留 `scnterm-release.yml`。上游原始工作流保留在 `main` 分支，平台构建步骤继续从 `ci/generate-workflows.py` 复用。

同步上游后重新运行 `ci/generate-scnterm-workflow.py`，检查构建环境、工具版本与产物文件名的变化。上游新增平台需要同时检查发布脚本中的产物清单。
