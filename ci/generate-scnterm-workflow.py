#!/usr/bin/env python3
"""复用上游构建步骤，生成 ScnTerm 按构建时间发布的工作流。"""

from copy import deepcopy
import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUTPUT = ROOT / '.github/workflows/scnterm-release.yml'
ENABLED_PLATFORMS = ('ubuntu26.04', 'windows')
CHECK_ONLY_PLATFORMS = ('ubuntu22.04', 'ubuntu24.04')
SPEC = importlib.util.spec_from_file_location('upstream_workflows', ROOT / 'ci/generate-workflows.py')
upstream = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(upstream)


def build_job(target, publish):
    if publish:
        job, _ = target.continuous()
    else:
        job = upstream.Job(
            runs_on=target.os,
            container=target.container,
            steps=target.prep_environment() + target.build_all_release() + target.test_all(),
            env=target.env,
        )
    target.global_env()
    job.env['CARGO_BUILD_JOBS'] = '3'
    if target.name == 'macos':
        # 使用 Intel 标准构建机器直接运行 x86_64 测试，仍编译双架构通用包。
        job.runs_on = 'macos-15-intel'
    # 容器内无需挂载 FUSE 即可执行 linuxdeploy。
    if target.app_image:
        job.env['APPIMAGE_EXTRACT_AND_RUN'] = '1'
        job.env['SCNTERM_RELEASE_TAG'] = 'latest'
        job.env['SCNTERM_APPIMAGE_NAME'] = 'scnterm-ubuntu26.04-x64.AppImage'
    steps = []
    for step in job.steps:
        # Rust 1.100 的产物路径使 Windows sccache 调用超过命令行长度限制。
        # 固定已使用的 1.99.1，升级工具链时须重新验证完整 Windows 构建。
        if target.name == 'windows' and isinstance(step, upstream.ActionStep) and step.action.startswith('dtolnay/rust-toolchain@'):
            step.action = 'dtolnay/rust-toolchain@1.99.1'
        if isinstance(step, upstream.RunStep):
            if step.name == 'Workaround git permissions issue':
                step.run = 'git config --global --add safe.directory "$GITHUB_WORKSPACE"'
            if step.name == 'Package':
                # 个人仓库不依赖上游的 Apple 签名凭据。
                step.env = None
            step.run = step.run.replace('cargo build ', 'cargo build --locked ')
            step.run = step.run.replace('cargo nextest run ', 'cargo nextest run --locked ')
        if isinstance(step, upstream.CheckoutStep):
            step.params['persist-credentials'] = False
        if isinstance(step, upstream.CacheStep):
            step.params['key'] = f"scnterm-{target.name}-${{{{ hashFiles('**/Cargo.lock') }}}}"
        if isinstance(step, upstream.ActionStep) and step.action.startswith('actions/upload-artifact@'):
            step.params['if-no-files-found'] = 'error'
            step.params['path'] = 'release-assets/*'
            python = 'python' if target.name == 'windows' else 'python3'
            steps.append(upstream.RunStep('整理下载文件', f'{python} ci/prepare-release-assets.py {target.name}'))
        steps.append(step)
    job.steps = steps
    return job


def generate():
    selected = ENABLED_PLATFORMS + CHECK_ONLY_PLATFORMS
    if len(set(selected)) != len(selected):
        raise ValueError('发布与仅检查的平台列表不能重复')
    targets = [deepcopy(t) for t in upstream.TARGETS if t.name in selected]
    if set(t.name for t in targets) != set(selected):
        raise ValueError('平台列表包含未知名称')
    with OUTPUT.open('w') as f:
        f.write('''# 由 ci/generate-scnterm-workflow.py 生成。
name: scnterm 自动构建与发布

on:
  push:
    branches: [personal]
  workflow_dispatch:
    inputs:
      version:
        description: "指定版本号（可选，仅仓库所有者可填写，留空按北京时间发布）"
        required: false
        type: string

permissions:
  contents: read

jobs:
  validate:
    name: 检查发布脚本与工作流
    if: github.repository == 'scnabla/scnterm' && github.ref == 'refs/heads/personal'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v5
        with:
          persist-credentials: false
      - run: python3 -B -m unittest discover -s ci/tests -p 'test_scnterm_*.py' -v
      - run: python3 -B ci/generate-scnterm-workflow.py
      - run: git diff --exit-code -- .github/workflows/scnterm-release.yml
''')
        for target in targets:
            name = target.name.replace('.', '_')
            job = build_job(target, target.name in ENABLED_PLATFORMS)
            f.write(f'  {name}:\n')
            f.write("    if: github.repository == 'scnabla/scnterm' && github.ref == 'refs/heads/personal'\n")
            f.write(f'    name: {target.name}\n')
            f.write('    needs: validate\n')
            f.write(f'    runs-on: {upstream.yaml_scalar(job.runs_on)}\n')
            f.write('    timeout-minutes: 120\n')
            if job.container:
                f.write(f'    container: {upstream.yaml_scalar(job.container)}\n')
            f.write('    env:\n')
            for key, value in job.env.items():
                f.write(f'      {key}: {upstream.yaml_scalar(value)}\n')
            job.render(f, 3)
            f.write('\n')
        for platform in ENABLED_PLATFORMS:
            name = platform.replace('.', '_')
            f.write(f'  publish_{name}:\n')
            f.write(f'    name: 更新 {platform} Release\n')
            f.write(f'    needs: {name}\n')
            f.write("    if: github.repository == 'scnabla/scnterm' && github.ref == 'refs/heads/personal'\n")
            f.write('''    runs-on: ubuntu-latest
    timeout-minutes: 30
    permissions:
      contents: write
      actions: read
    concurrency:
      group: scnterm-release-publish
      cancel-in-progress: false
    steps:
      - uses: actions/checkout@v5
        with:
          persist-credentials: false
      - uses: actions/download-artifact@v8
        with:
''')
            f.write(f'          name: {platform}\n')
            f.write(f'          path: release-artifacts/{platform}\n')
            f.write('''      - name: 校验产物并更新该平台的 Release 附件
        env:
          GH_TOKEN: ${{ github.token }}
          SCNTERM_VERSION: ${{ inputs.version }}
''')
            f.write(f'          EXPECTED_PLATFORMS: {platform}\n')
            f.write('          RELEASE_PLATFORMS: ' + ','.join(ENABLED_PLATFORMS) + '\n')
            f.write('        run: python3 ci/publish-scnterm-release.py release-artifacts\n')



if __name__ == '__main__':
    generate()
