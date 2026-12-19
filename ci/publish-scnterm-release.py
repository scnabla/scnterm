#!/usr/bin/env python3
"""按工作流创建时间发布 ScnTerm，各平台独立上传并校验产物。"""

from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from scnterm_release_assets import EXPECTED_FILES


def gh(*args, payload=None, missing_ok=False):
    command = ['gh', *args]
    if payload is not None:
        command += ['--input', '-']
    result = subprocess.run(command, input=json.dumps(payload) if payload is not None else None,
                            text=True, capture_output=True)
    if result.returncode:
        if missing_ok and '(HTTP 404)' in result.stderr:
            return None
        raise RuntimeError(result.stderr.strip() or result.stdout.strip())
    return json.loads(result.stdout) if result.stdout.strip() else None


def collect_assets(root, platforms):
    """拒绝缺少平台、空文件和重名产物，避免不完整发布。"""
    if not platforms or len(set(platforms)) != len(platforms):
        raise ValueError('发布平台列表为空或重复')
    files = {}
    for platform in platforms:
        required = EXPECTED_FILES[platform]
        directory = root / platform
        actual = {p.name: p for p in directory.iterdir() if p.is_file()}
        if set(actual) != set(required):
            raise ValueError(f'{platform} 产物不匹配：缺少 {set(required) - set(actual)}，多出 {set(actual) - set(required)}')
        for name, path in actual.items():
            if name in files or path.is_symlink() or path.stat().st_size == 0:
                raise ValueError(f'产物重名、为空或为符号链接：{path}')
            files[name] = path
    return files


def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def release_identity(created_at):
    # 工作流重跑沿用最初的创建时间，两个平台跨日完成也使用同一标签。
    created = datetime.fromisoformat(created_at.replace('Z', '+00:00'))
    local = created.astimezone(timezone(timedelta(hours=8)))
    version = os.environ.get('SCNTERM_VERSION', '').strip()
    if not version:
        return local.strftime('%Y%m%d-%H%M%S'), local.strftime('ScnTerm %Y-%m-%d %H:%M:%S 北京时间')
    if (os.environ.get('GITHUB_EVENT_NAME') != 'workflow_dispatch'
            or os.environ.get('GITHUB_ACTOR') != os.environ['GITHUB_REPOSITORY'].split('/')[0]):
        raise ValueError('仅仓库所有者手动发布时可指定版本号')
    if not re.fullmatch(r'v?[0-9]+(?:[.][0-9]+){1,3}(?:-[A-Za-z0-9]+(?:[.-][A-Za-z0-9]+)*)?', version):
        raise ValueError('版本号格式无效')
    return version, f'ScnTerm {version}'


def retained_platforms(release, active, updating, endpoint, commit, run_url):
    """从本次运行已经上传的附件恢复校验值，允许重试中断的清单上传。"""
    assets = {asset['name']: asset for asset in release['assets']}
    info = {}
    if 'build-info.json' in assets and assets['build-info.json']['state'] == 'uploaded':
        info = gh('api', '-H', 'Accept: application/octet-stream',
                  f'{endpoint}/releases/assets/{assets["build-info.json"]["id"]}')
        if info.get('commit') != commit or info.get('run_url') != run_url:
            raise ValueError('附件中的构建记录与本次发布不一致')
    platforms, hashes = [], {}
    for platform in active:
        if platform in updating:
            continue
        required = set(EXPECTED_FILES[platform])
        if not required <= assets.keys():
            continue
        for name in required:
            asset = assets[name]
            digest = asset.get('digest') or ''
            if asset['state'] != 'uploaded' or asset['size'] <= 0 or not re.fullmatch('sha256:[0-9a-f]{64}', digest):
                raise ValueError(f'{name} 原有产物不可用或校验值缺失')
            hashes[name] = digest.removeprefix('sha256:')
            if platform in info.get('platforms', []) and info.get('sha256', {}).get(name) != hashes[name]:
                raise ValueError(f'{name} 原有校验值不匹配')
        platforms.append(platform)
    return platforms, hashes


def publish(root):
    repo = os.environ['GITHUB_REPOSITORY']
    commit = os.environ['GITHUB_SHA']
    if not re.fullmatch(r'[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+', repo):
        raise ValueError('仓库名称无效')
    if not re.fullmatch(r'[0-9a-f]{40}', commit):
        raise ValueError('提交编号无效')
    if os.environ['GITHUB_REF'] != 'refs/heads/personal':
        raise ValueError('仅允许 personal 分支发布')
    platforms = os.environ['EXPECTED_PLATFORMS'].split(',')
    active = os.environ.get('RELEASE_PLATFORMS', os.environ['EXPECTED_PLATFORMS']).split(',')
    if not active or len(set(active)) != len(active) or any(p not in EXPECTED_FILES for p in active):
        raise ValueError('启用的发布平台列表无效')
    if not set(platforms) <= set(active):
        raise ValueError('本次发布包含已停用的平台')
    files = collect_assets(root, platforms)
    endpoint = f'repos/{repo}'
    run_id = os.environ['GITHUB_RUN_ID']
    run = gh('api', f'{endpoint}/actions/runs/{run_id}')
    if run['head_sha'] != commit:
        raise ValueError('构建记录和源码提交不一致')
    tag, title = release_identity(run['created_at'])
    run_url = f'https://github.com/{repo}/actions/runs/{run_id}'
    marker = f'<!-- scnterm-run:{run_id} -->'
    release = gh('api', f'{endpoint}/releases/tags/{tag}', missing_ok=True)
    if release is None:
        # 按标签查询可能找不到上次上传中断留下的草稿。
        recent = gh('api', f'{endpoint}/releases?per_page=100')
        release = next((item for item in recent if item['tag_name'] == tag), None)
    ref = gh('api', f'{endpoint}/git/ref/tags/{tag}', missing_ok=True)
    if ref and ref['object']['sha'] != commit:
        raise ValueError('该标签已指向其他提交')
    if release is None:
        if ref:
            raise ValueError('该标签已被占用')
        release = gh('api', '--method', 'POST', f'{endpoint}/releases', payload={
            'tag_name': tag, 'target_commitish': commit, 'body': marker,
            'name': title, 'draft': True, 'prerelease': False,
        })
    elif (marker not in (release.get('body') or '') or release['target_commitish'] != commit
          or release.get('immutable')):
        raise ValueError('发布页已被其他构建使用或已锁定')
    release_id = release['id']
    retained, hashes = retained_platforms(release, active, platforms, endpoint, commit, run_url)
    builds = {name: {'commit': commit, 'run_url': run_url} for name in retained + platforms}
    hashes.update({name: sha256(path) for name, path in files.items()})
    with tempfile.TemporaryDirectory(prefix='scnterm-release-') as temp:
        temp = Path(temp)
        info = temp / 'build-info.json'
        info.write_text(json.dumps({
            'schema_version': 2,
            'repository': repo, 'commit': commit, 'platforms': sorted(builds),
            'run_url': run_url,
            'platform_builds': builds,
            'sha256': dict(sorted(hashes.items())),
        }, ensure_ascii=False, indent=2) + '\n')
        files[info.name] = info
        sums = temp / 'SHA256SUMS'
        checksum_hashes = {**hashes, info.name: sha256(info)}
        sums.write_text(''.join(f'{digest}  {name}\n' for name, digest in sorted(checksum_hashes.items())))
        files[sums.name] = sums
        subprocess.run(['gh', 'release', 'upload', tag, '--repo', repo, '--clobber',
                        *[str(path) for _, path in sorted(files.items())]], check=True)
        remote = gh('api', f'{endpoint}/releases/{release_id}')
        assets = {asset['name']: asset for asset in remote['assets']}
        for name, path in files.items():
            asset = assets.get(name)
            if asset is None or asset['state'] != 'uploaded' or asset['size'] != path.stat().st_size:
                raise RuntimeError(f'远程产物缺失或不完整：{name}')
            if asset.get('digest') and asset['digest'] != 'sha256:' + sha256(path):
                raise RuntimeError(f'远程产物校验失败：{name}')
        for name, digest in hashes.items():
            asset = assets.get(name)
            if not asset or asset['state'] != 'uploaded' or asset['size'] <= 0:
                raise RuntimeError(f'远程产物缺失或不完整：{name}')
            if asset.get('digest') and asset['digest'] != 'sha256:' + digest:
                raise RuntimeError(f'远程产物校验失败：{name}')
    # 较早构建的另一个平台可能稍后才完成，避免把最新下载入口切回旧页面。
    latest = gh('api', f'{endpoint}/releases/latest', missing_ok=True)
    previous = re.search(r'<!-- scnterm-run:([0-9]+) -->', (latest or {}).get('body') or '')
    make_latest = not previous or int(run_id) >= int(previous.group(1))
    body = (
        '已通过构建和测试的平台：' + '、'.join(sorted(builds)) + '。\n\n'
        f'[源码提交](https://github.com/{repo}/commit/{commit}) · [构建与测试记录]({run_url})\n\n'
        '文件校验值见 `SHA256SUMS`，构建信息见 `build-info.json`。\n\n' + marker
    )
    gh('api', '--method', 'PATCH', f'{endpoint}/releases/{release_id}', payload={
        'name': title, 'body': body, 'draft': False, 'prerelease': False,
        'make_latest': 'true' if make_latest else 'false',
    })
    print(f'已更新 https://github.com/{repo}/releases/tag/{tag}，提交 {commit}')
    return True


if __name__ == '__main__':
    publish(Path(sys.argv[1]))
