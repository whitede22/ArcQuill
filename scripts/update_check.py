"""Updater regression suite. All files, HTTP responses and installations are isolated."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch
from types import SimpleNamespace
import zipfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core import self_update as su
from app.core import update


class UpdateTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="arcquill_updater_")
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name)
        self.install = self.base / "应用 with spaces"
        self.install.mkdir()
        (self.install / "ArcQuill.exe").write_bytes(b'old-exe')
        (self.install / "_internal").mkdir()
        (self.install / "_internal/python313.dll").write_bytes(b'old-runtime')
        (self.install / "personal.txt").write_bytes(b'preserve-me')
        self.new = self.base / 'new'
        self.new.mkdir()
        (self.new / "ArcQuill.exe").write_bytes(b'new-exe')
        (self.new / "_internal").mkdir()
        (self.new / "_internal/python313.dll").write_bytes(b'new-runtime')
        su.create_manifest(self.new, '9.9.9')
        self.package = self.base / 'update.zip'
        self.pack()

    def pack(self):
        with zipfile.ZipFile(self.package, 'w', zipfile.ZIP_DEFLATED) as archive:
            for path in self.new.rglob('*'):
                if path.is_file():
                    archive.write(path, path.relative_to(self.new).as_posix())

    def job(self):
        return su.prepare(self.package, '9.9.9', self.install, os.getpid())

    def info(self, **overrides):
        values = dict(version='9.9.9', url='https://github.com/whitede22/ArcQuill/releases/tag/v9.9.9',
                      asset_url='https://github.com/whitede22/ArcQuill/releases/download/v9.9.9/ArcQuill-v9.9.9-win64.zip',
                      size=self.package.stat().st_size, sha256=su.digest(self.package))
        values.update(overrides)
        return update.ReleaseInfo(**values)

    def test_github_latest_endpoint(self):
        self.assertEqual(update.RELEASES_API, 'https://api.github.com/repos/whitede22/ArcQuill/releases/latest')

    def test_manifest_exact_files_and_digests(self):
        self.assertEqual(su.validate_archive(self.package, '9.9.9')['version'], '9.9.9')
        with zipfile.ZipFile(self.package, 'a') as archive:
            archive.writestr('_internal/extra.dll', b'not-in-manifest')
        with self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '9.9.9')

    def test_corrupt_payload_rejected(self):
        (self.new / 'ArcQuill.exe').write_bytes(b'corrupt')
        self.pack()
        with self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '9.9.9')

    def test_version_and_architecture_rejected(self):
        with self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '8.8.8')
        manifest = json.loads((self.new / su.MANIFEST).read_text(encoding="utf-8"))
        manifest['platform'] = 'win-arm64'
        su.write_json(self.new / su.MANIFEST, manifest)
        self.pack()
        with self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '9.9.9')

    def test_missing_manifest_and_bootstrap_rejected(self):
        (self.new / su.MANIFEST).unlink()
        self.pack()
        with self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '9.9.9')
        (self.new / '_internal/python313.dll').unlink()
        su.create_manifest(self.new, '9.9.9')
        self.pack()
        with self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '9.9.9')

    def test_windows_paths_rejected(self):
        for name in ('../outside', '_internal/../../escape', '/root', '_internal/a:stream',
                     '_internal/CON.txt', '_internal/a.', '_internal/a ', '_internal\\a',
                     'personal.txt', '_internal//x', '_internal/./x'):
            with self.subTest(name=name), self.assertRaises(su.UpdateError):
                su.safe_name(name)

    def test_duplicate_case_and_symlink_rejected(self):
        for name, symlink in (('_internal/PYTHON313.DLL', False), ('_internal/link', True)):
            self.pack()
            with zipfile.ZipFile(self.package, 'a') as archive:
                item = zipfile.ZipInfo(name)
                if symlink:
                    item.external_attr = 0o120777 << 16
                archive.writestr(item, b'bad')
            with self.assertRaises(su.UpdateError):
                su.validate_archive(self.package, '9.9.9')

    def test_archive_size_limit(self):
        with patch.object(su, 'MAX_UNPACKED', 1), self.assertRaises(su.UpdateError):
            su.validate_archive(self.package, '9.9.9')

    def test_success_preserves_unowned_and_old_version(self):
        job = self.job()
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')
        self.assertTrue(su.apply_job(job, check=lambda *args: None, wait=lambda pid: None, restart=False))
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'new-exe')
        self.assertEqual((self.install / 'personal.txt').read_bytes(), b'preserve-me')
        self.assertEqual((job / 'backup/ArcQuill.exe').read_bytes(), b'old-exe')
        with self.assertRaises(su.UpdateError):
            su.apply_job(job, restart=False)
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'new-exe')

    def test_probe_failure_restores_byte_exact_old_version(self):
        job = self.job()
        def broken(*args):
            raise RuntimeError('new runtime failed')
        self.assertFalse(su.apply_job(job, check=broken, wait=lambda pid: None, restart=False))
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')
        self.assertEqual((self.install / '_internal/python313.dll').read_bytes(), b'old-runtime')
        self.assertFalse((self.install / su.MANIFEST).exists())
        self.assertEqual(json.loads((job / 'job.json').read_text(encoding="utf-8"))['state'], 'rolled_back')

    def test_rename_denied_restores_previous_files(self):
        job = self.job()
        original = Path.rename
        def rename(path, target):
            if path == job / 'stage/_internal':
                raise PermissionError('runtime locked')
            return original(path, target)
        with patch.object(Path, 'rename', rename):
            self.assertFalse(su.apply_job(job, wait=lambda pid: None, restart=False))
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')
        self.assertEqual((self.install / '_internal/python313.dll').read_bytes(), b'old-runtime')

    def test_interrupted_transaction_recovers(self):
        job = self.job()
        data = json.loads((job / 'job.json').read_text(encoding="utf-8"))
        (job / 'backup').mkdir()
        (self.install / 'ArcQuill.exe').rename(job / 'backup/ArcQuill.exe')
        (job / 'stage/ArcQuill.exe').rename(self.install / 'ArcQuill.exe')
        data.update(state='installing', moved=['ArcQuill.exe'], installed=['ArcQuill.exe'])
        su.write_json(job / 'job.json', data)
        self.assertFalse(su.apply_job(job, wait=lambda pid: None, restart=False))
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')

    def test_staging_tamper_rejected_before_replacement(self):
        job = self.job()
        (job / 'stage/ArcQuill.exe').write_bytes(b'bad')
        self.assertFalse(su.apply_job(job, wait=lambda pid: None, restart=False))
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')

    def test_recovery_after_partial_rollback_is_idempotent(self):
        job = self.job()
        data = json.loads((job / 'job.json').read_text(encoding='utf-8'))
        # EXE already restored by an interrupted rollback; runtime still in backup.
        (job / 'backup').mkdir()
        (self.install / '_internal').rename(job / 'backup/_internal')
        (job / 'stage/ArcQuill.exe').unlink()
        data.update(state='recovery_required', moved=['ArcQuill.exe', '_internal'],
                    installed=['ArcQuill.exe', '_internal'])
        su.write_json(job / 'job.json', data)
        self.assertFalse(su.apply_job(job, wait=lambda pid: None, restart=False))
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')
        self.assertEqual((self.install / '_internal/python313.dll').read_bytes(), b'old-runtime')

    def test_preparation_rechecks_release_hash(self):
        with self.assertRaises(su.UpdateError):
            su.prepare(self.package, '9.9.9', self.install, os.getpid(), expected_sha='0' * 64)
        self.assertFalse(list(self.base.glob('.ArcQuill-update-*')))

    def test_bootstrap_finds_only_its_interrupted_job(self):
        job = self.job()
        with patch.object(su, 'launch') as launch:
            self.assertFalse(su.recover_interrupted(self.install))
            launch.assert_not_called()
            data = json.loads((job / 'job.json').read_text(encoding='utf-8'))
            data['state'] = 'installing'
            su.write_json(job / 'job.json', data)
            self.assertTrue(su.recover_interrupted(self.install))
            launch.assert_called_once_with(job)

    def test_update_dialog_states_and_skip(self):
        from PySide6.QtWidgets import QApplication, QWidget, QLabel
        from app.ui.update_dialog import UpdateDialog
        app = QApplication.instance() or QApplication([])
        owner = QWidget()
        owner.config = {}
        owner.update_label = QLabel(owner)
        owner.update_label.show()
        try:
            with patch.object(sys, 'frozen', True, create=True):
                dialog = UpdateDialog(owner, self.info())
                self.assertTrue(dialog.action.isEnabled())
                self.assertEqual(dialog.action.objectName(), 'primary')
                self.assertEqual(len(dialog.menu.actions()), 4)
                self.assertTrue(dialog.bar.isHidden())
                dialog._progress(50, 100)
                self.assertEqual(dialog.bar.value(), 50)
                self.assertFalse(dialog.bar.isHidden())
                self.assertIn('50%', dialog.status.text())
                dialog._downloaded(self.package)
                self.assertEqual(dialog.action.text(), '重启并更新')
                self.assertEqual(dialog.package, self.package)
                self.assertTrue(dialog.bar.isHidden())
                dialog._error('network failed', 'network')
                self.assertTrue(dialog.action.isEnabled())
                with patch('app.config.save_config') as save:
                    dialog._skip()
                    self.assertEqual(owner.config['skip_update_version'], '9.9.9')
                    save.assert_called_once()
                dialog.deleteLater()
            current = UpdateDialog(owner, self.info(version=update.APP_VERSION))
            self.assertEqual(current.title.text(), '已是最新版本')
            self.assertEqual(current.action.text(), '重新检查')
            self.assertTrue(current.action.isEnabled())
            with patch('app.ui.update_dialog.submit') as checker:
                current._action()
                self.assertEqual(checker.call_args.args[0], update.check)
            current.busy = False
            current.deleteLater()
            with patch('app.ui.update_dialog.submit'):
                manual = UpdateDialog(owner)
                manual._error('service unavailable', 'network')
                self.assertEqual(manual.action.text(), '重新检查')
                self.assertTrue(manual.action.isEnabled())
                manual.deleteLater()
        finally:
            owner.deleteLater()
            app.processEvents()

    def test_parent_timeout_keeps_old_program(self):
        job = self.job()
        def timeout(pid):
            raise TimeoutError('still running')
        with self.assertRaises(TimeoutError):
            su.apply_job(job, wait=timeout, restart=False)
        self.assertEqual(json.loads((job / 'job.json').read_text(encoding='utf-8'))['state'], 'prepared')
        self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')

    def test_staging_manifest_and_extra_files_rejected(self):
        for tamper in ('manifest', 'extra'):
            with self.subTest(tamper=tamper):
                job = self.job()
                if tamper == 'manifest':
                    (job / 'stage' / su.MANIFEST).write_bytes(b'{}')
                else:
                    (job / 'stage/_internal/unlisted.dll').write_bytes(b'bad')
                self.assertFalse(su.apply_job(job, wait=lambda pid: None, restart=False))
                self.assertEqual((self.install / 'ArcQuill.exe').read_bytes(), b'old-exe')

    def test_concurrent_helper_rejected(self):
        job = self.job()
        def nested_wait(pid):
            with self.assertRaises(su.UpdateError):
                su.apply_job(job, wait=lambda pid: None, restart=False)
        self.assertTrue(su.apply_job(job, wait=nested_wait, check=lambda *a: None, restart=False))

    def test_system_proxy_configuration(self):
        with patch('urllib.request.getproxies', return_value={'https': '127.0.0.1:12000'}):
            self.assertEqual(update.proxy_options(), {'proxy': 'http://127.0.0.1:12000'})
        with patch('urllib.request.getproxies', return_value={}):
            self.assertEqual(update.proxy_options(), {})

    def test_install_guard_blocks_tasks_and_unsaved_edits(self):
        from app.ui.main_window import MainWindow
        from app.ui import workers

        owner = SimpleNamespace(btn_query=SimpleNamespace(isEnabled=lambda: True),
                                btn_export=SimpleNamespace(isEnabled=lambda: True),
                                _import_progress=None, _refresh_progress=None,
                                _session_dead=False, _flush_edits=lambda: True)
        with patch.object(workers, '_ACTIVE', set()):
            self.assertTrue(MainWindow._can_install_update(owner))
            owner._import_progress = object()
            self.assertFalse(MainWindow._can_install_update(owner))
            owner._import_progress = None
            owner._flush_edits = lambda: False
            self.assertFalse(MainWindow._can_install_update(owner))
        owner._flush_edits = lambda: True
        worker = SimpleNamespace(_fn=lambda: None)
        with patch.object(workers, '_ACTIVE', [worker]):
            self.assertFalse(MainWindow._can_install_update(owner))

    def test_skipped_version_is_persisted_by_config_validation(self):
        from app import config

        home = self.base / 'config-home'
        home.mkdir()
        with patch.object(config, 'APP_DIR', home), patch.object(config, 'CONFIG_PATH', home / 'config.json'):
            settings = config.load_config()
            settings['skip_update_version'] = '9.9.9'
            config.save_config(settings)
            self.assertEqual(config.load_config()['skip_update_version'], '9.9.9')

    def test_download_size_hash_cancellation_and_retry(self):
        import httpx
        content = self.package.read_bytes()
        transport = httpx.MockTransport(lambda request: httpx.Response(200, content=content))
        factory = httpx.Client
        cache = self.base / 'cache'
        with patch.object(httpx, 'Client', lambda **kw: factory(transport=transport, **kw)):
            progress = []
            path = su.download(self.info(), cache, threading.Event(), lambda *p: progress.append(p))
            self.assertEqual(su.digest(path), su.digest(self.package))
            self.assertTrue(progress)
            for info in (self.info(sha256='0' * 64), self.info(size=len(content) - 1)):
                with self.assertRaises(su.UpdateError):
                    su.download(info, cache, threading.Event(), lambda *p: None)
                self.assertFalse(list(cache.glob('*.part')))
            cancel = threading.Event()
            cancel.set()
            with self.assertRaises(su.UpdateError):
                su.download(self.info(), cache, cancel, lambda *p: None)
            self.assertFalse(list(cache.glob('*.part')))

    def test_foreign_asset_url_rejected(self):
        for url in ('https://evil.example/update.zip', 'http://github.com/update.zip'):
            with self.assertRaises(su.UpdateError):
                su.download(self.info(asset_url=url), self.base / 'cache', threading.Event(), lambda *p: None)

    def test_release_metadata_and_manual_errors(self):
        import httpx
        factory = httpx.Client
        data = dict(tag_name='v9.9.9', html_url='https://github.com', body='notes', assets=[{
            'name': 'ArcQuill-v9.9.9-win64.zip', 'size': 100, 'digest': 'sha256:' + 'a' * 64,
            'browser_download_url': self.info().asset_url,
        }])
        transport = httpx.MockTransport(lambda request: httpx.Response(200, json=data))
        with patch.object(httpx, 'Client', lambda **kw: factory(transport=transport, **kw)):
            info = update.check(strict=True)
            self.assertEqual(info.sha256, 'a' * 64)
            self.assertEqual(info.notes, 'notes')
        transport = httpx.MockTransport(lambda request: httpx.Response(503))
        with patch.object(httpx, 'Client', lambda **kw: factory(transport=transport, **kw)):
            self.assertIsNone(update.check())
            with self.assertRaises(RuntimeError):
                update.check(strict=True)


if __name__ == '__main__':
    unittest.main(verbosity=2)
