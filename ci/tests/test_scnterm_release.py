import hashlib
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
SPEC = importlib.util.spec_from_file_location('publish_release', Path(__file__).resolve().parents[1] / 'publish-scnterm-release.py')
publisher = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(publisher)
COMMIT = 'a' * 40


class PublishTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / 'windows').mkdir()
        for name in publisher.EXPECTED_FILES['windows']:
            (self.root / 'windows' / name).write_bytes(b'package data')
        self.current = COMMIT
        self.release = None
        self.mutations = []
        self.upload_count = 0
        self.fail_upload = False
        self.corrupt_upload = False
        self.tag_commit = None
        self.latest = None
        self.tag = '20261220-010203'
        self.metadata = None
        self.checksums = ''
        self.env = patch.dict(os.environ, {
            'GITHUB_REPOSITORY': 'scnabla/scnterm',
            'GITHUB_SHA': COMMIT,
            'GITHUB_REF': 'refs/heads/personal',
            'GITHUB_RUN_ID': '123',
            'SCNTERM_VERSION': '',
            'GITHUB_EVENT_NAME': 'push',
            'GITHUB_ACTOR': 'scnabla',
            'EXPECTED_PLATFORMS': 'windows',
            'RELEASE_PLATFORMS': 'windows',
        })
        self.env.start()
        self.addCleanup(self.env.stop)
        self.api_patch = patch.object(publisher, 'gh', side_effect=self.api)
        self.api_patch.start()
        self.addCleanup(self.api_patch.stop)
        self.upload_patch = patch.object(publisher.subprocess, 'run', side_effect=self.upload)
        self.upload_patch.start()
        self.addCleanup(self.upload_patch.stop)

    def api(self, *args, payload=None, **kwargs):
        endpoint = args[-1]
        method = args[args.index('--method') + 1] if '--method' in args else 'GET'
        if method != 'GET':
            self.mutations.append((method, endpoint, payload))
        if endpoint.endswith('/actions/runs/123'):
            return {'head_sha': self.current, 'created_at': '2026-12-19T17:02:03Z'}
        if endpoint.endswith('/releases/latest'):
            return self.latest
        if endpoint.endswith('/releases?per_page=100'):
            return [self.release] if self.release else []
        if endpoint.endswith('/releases/tags/' + self.tag):
            return self.release if self.release and not self.release['draft'] else None
        if endpoint.endswith('/git/ref/tags/' + self.tag):
            return {'object': {'sha': self.tag_commit}} if self.tag_commit else None
        if endpoint.endswith('/releases') and method == 'POST':
            self.release = {'id': 42, 'assets': [], **payload}
            return self.release
        if endpoint.endswith('/releases/42'):
            if method == 'PATCH':
                self.release.update(payload)
                if not self.release['draft']:
                    self.tag_commit = self.release['target_commitish']
            return self.release
        if '/releases/assets/' in endpoint and method == 'GET':
            return self.metadata
        raise AssertionError(args)

    def upload(self, args, **kwargs):
        self.assertEqual(args[:4], ['gh', 'release', 'upload', self.tag])
        self.upload_count += 1
        if self.fail_upload:
            raise subprocess.CalledProcessError(1, args)
        current = {a['name']: a for a in self.release['assets']}
        for path in map(Path, args[7:]):
            content = path.read_bytes()
            current[path.name] = {
                'id': len(current) + 100,
                'name': path.name,
                'state': 'uploaded',
                'size': len(content),
                'digest': 'sha256:' + ('0' * 64 if self.corrupt_upload else hashlib.sha256(content).hexdigest()),
            }
            if path.name == 'build-info.json':
                self.assertEqual(json.loads(content)['commit'], COMMIT)
                self.metadata = json.loads(content)
            if path.name == 'SHA256SUMS':
                self.checksums = content.decode()
        self.release['assets'] = list(current.values())
        return subprocess.CompletedProcess(args, 0)

    def test_first_release_is_published_after_upload_and_tag_update(self):
        self.assertTrue(publisher.publish(self.root))
        self.assertFalse(self.release['draft'])
        self.assertFalse(self.release['prerelease'])
        self.assertEqual(self.tag_commit, COMMIT)
        self.assertEqual(self.release['id'], 42)
        self.assertEqual(len(self.release['assets']), 4)
        self.assertTrue(self.mutations[0][2]['draft'])
        self.assertIn(COMMIT, self.release['body'])

    def test_default_title_uses_beijing_time_and_never_updates_old_release(self):
        self.latest = {'tag_name': 'latest', 'id': 7, 'body': '旧发布'}
        publisher.publish(self.root)
        self.assertEqual(self.release['name'], 'ScnTerm 2026-12-20 01:02:03 北京时间')
        self.assertEqual(self.release['tag_name'], self.tag)
        self.assertEqual(self.release['make_latest'], 'true')
        self.assertEqual(self.latest['body'], '旧发布')

    def test_only_manual_owner_dispatch_can_specify_version(self):
        with patch.dict(os.environ, {'SCNTERM_VERSION': 'v1.2.3'}):
            with self.assertRaises(ValueError):
                publisher.publish(self.root)
            with patch.dict(os.environ, {'GITHUB_EVENT_NAME': 'workflow_dispatch', 'GITHUB_ACTOR': 'other'}):
                with self.assertRaises(ValueError):
                    publisher.publish(self.root)
            self.assertEqual(self.mutations, [])
            self.tag = 'v1.2.3'
            with patch.dict(os.environ, {'GITHUB_EVENT_NAME': 'workflow_dispatch'}):
                publisher.publish(self.root)
            self.assertEqual(self.release['name'], 'ScnTerm v1.2.3')

    def test_late_platform_does_not_move_latest_backwards(self):
        self.latest = {'body': '<!-- scnterm-run:124 -->'}
        publisher.publish(self.root)
        self.assertEqual(self.release['make_latest'], 'false')

    def test_conflicting_release_or_tag_is_protected(self):
        self.tag_commit = 'b' * 40
        with self.assertRaises(ValueError):
            publisher.publish(self.root)
        self.tag_commit = COMMIT
        self.release = {'id': 7, 'draft': False, 'body': '<!-- scnterm-run:122 -->'}
        with self.assertRaises(ValueError):
            publisher.publish(self.root)
        self.assertEqual(self.mutations, [])

    def test_retry_uses_original_draft(self):
        self.fail_upload = True
        with self.assertRaises(subprocess.CalledProcessError):
            publisher.publish(self.root)
        self.fail_upload = False
        publisher.publish(self.root)
        self.assertEqual(sum(method == 'POST' for method, _, _ in self.mutations), 1)
        self.assertFalse(self.release['draft'])

    def test_first_platform_can_publish_before_the_other_exists(self):
        with patch.dict(os.environ, {'RELEASE_PLATFORMS': 'windows,ubuntu26.04'}):
            self.assertTrue(publisher.publish(self.root))
        self.assertEqual(self.metadata['platforms'], ['windows'])

    def test_sequential_platform_publications_merge_the_release(self):
        with patch.dict(os.environ, {'RELEASE_PLATFORMS': 'windows,ubuntu26.04'}):
            self.assertTrue(publisher.publish(self.root))
            (self.root / 'ubuntu26.04').mkdir()
            for name in publisher.EXPECTED_FILES['ubuntu26.04']:
                (self.root / 'ubuntu26.04' / name).write_bytes(b'ubuntu package')
            with patch.dict(os.environ, {'EXPECTED_PLATFORMS': 'ubuntu26.04'}):
                self.assertTrue(publisher.publish(self.root))
        expected = set(publisher.EXPECTED_FILES['windows']) | set(publisher.EXPECTED_FILES['ubuntu26.04'])
        self.assertEqual(set(self.metadata['sha256']), expected)
        self.assertEqual(set(self.metadata['platform_builds']), {'windows', 'ubuntu26.04'})
        self.assertEqual({a['name'] for a in self.release['assets']}, expected | {'build-info.json', 'SHA256SUMS'})

    def test_invalid_retained_checksum_stops_upload(self):
        publisher.publish(self.root)
        self.metadata['sha256'] = {}
        (self.root / 'ubuntu26.04').mkdir()
        for name in publisher.EXPECTED_FILES['ubuntu26.04']:
            (self.root / 'ubuntu26.04' / name).write_bytes(b'package')
        with patch.dict(os.environ, {'EXPECTED_PLATFORMS': 'ubuntu26.04',
                                     'RELEASE_PLATFORMS': 'windows,ubuntu26.04'}):
            with self.assertRaisesRegex(ValueError, '校验值不匹配'):
                publisher.publish(self.root)
        self.assertEqual(self.upload_count, 1)

    def test_inconsistent_commit_does_not_mutate_release(self):
        self.current = 'c' * 40
        with self.assertRaises(ValueError):
            publisher.publish(self.root)
        self.assertEqual(self.mutations, [])
        self.assertEqual(self.upload_count, 0)

    def test_missing_platform_asset_does_not_mutate_release(self):
        (self.root / 'windows' / publisher.EXPECTED_FILES['windows'][0]).unlink()
        with self.assertRaises(ValueError):
            publisher.publish(self.root)
        self.assertEqual(self.mutations, [])

    def test_upload_failure_does_not_advance_tag_or_publish_draft(self):
        self.fail_upload = True
        with self.assertRaises(subprocess.CalledProcessError):
            publisher.publish(self.root)
        self.assertIsNone(self.tag_commit)
        self.assertTrue(self.release['draft'])

    def test_wrong_remote_digest_does_not_advance_tag(self):
        self.corrupt_upload = True
        with self.assertRaisesRegex(RuntimeError, '校验失败'):
            publisher.publish(self.root)
        self.assertIsNone(self.tag_commit)
        self.assertTrue(self.release['draft'])

    def test_non_personal_branch_cannot_publish(self):
        with patch.dict(os.environ, {'GITHUB_REF': 'refs/heads/main'}):
            with self.assertRaises(ValueError):
                publisher.publish(self.root)
        self.assertEqual(self.mutations, [])


if __name__ == '__main__':
    unittest.main()
