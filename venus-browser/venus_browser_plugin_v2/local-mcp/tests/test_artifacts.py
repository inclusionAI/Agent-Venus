import asyncio
from pathlib import Path
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from venus_mcp.artifacts import artifact_path, artifact_status, inventory, open_folder


class ArtifactTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def test_inventory_recurses_and_excludes_runtime_files_without_reading_contents(self):
        for name in ['report.docx', 'nested/slides.pptx', 'build.py', 'plan.json',
                     'trajectory/before.jpg', '.env', '.venv/lib/module.py', 'node_modules/module.js',
                     '__pycache__/module.pyc', 'download.crdownload', '~$report.docx']:
            path = self.root/name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text('test')
        first = inventory(self.root)
        self.assertTrue(first['complete'])
        self.assertEqual({file['path'] for file in first['files']}, {'report.docx', 'nested/slides.pptx', 'build.py'})
        old = next(file for file in first['files'] if file['path']=='report.docx')
        (self.root/'report.docx').write_text('changed')
        new = next(file for file in inventory(self.root)['files'] if file['path']=='report.docx')
        self.assertNotEqual(old['fingerprint'], new['fingerprint'])
        self.assertEqual(new['size'], 7)
        self.assertFalse(inventory(self.root, max_entries=1)['complete'])

    def test_status_identifies_removed_files_and_rejects_escape(self):
        (self.root/'report.docx').write_text('test')
        status = artifact_status(self.root, ['report.docx', 'missing.docx', '../outside', '/tmp/outside'])
        self.assertTrue(status[0]['exists'])
        self.assertFalse(status[1]['exists'])
        self.assertIn('移动或删除', status[1]['reason'])
        self.assertFalse(status[2]['exists'])
        self.assertFalse(status[3]['exists'])
        for value in ['', '..', './report.docx', '../outside', 'nested/../../outside', 'a\\b', '/tmp/outside']:
            with self.assertRaises(ValueError): artifact_path(self.root, value)

    def test_symlinks_and_symlinked_parents_are_never_listed_or_opened(self):
        with tempfile.TemporaryDirectory() as outside:
            outside = Path(outside)
            (outside/'secret.docx').write_text('secret')
            try:
                (self.root/'link.docx').symlink_to(outside/'secret.docx')
                (self.root/'linked-dir').symlink_to(outside, target_is_directory=True)
            except OSError:
                self.skipTest('Symlinks unavailable')
            self.assertEqual(inventory(self.root)['files'], [])
            for name in ['link.docx', 'linked-dir/secret.docx']:
                self.assertFalse(artifact_status(self.root, [name])[0]['exists'])
                with self.assertRaises(ValueError): artifact_path(self.root, name)

    async def test_folder_launch_uses_literal_parent_path_on_mac_and_linux(self):
        path = self.root/"folder with spaces; $(not-a-command)"/"中文'报告.docx"
        path.parent.mkdir()
        path.write_text('test')
        process = type('Process', (), {'wait': AsyncMock(return_value=0)})()
        for system, command in [('Darwin', ('open', '-R', str(path))), ('Linux', ('xdg-open', str(path.parent)))]:
            with patch('venus_mcp.artifacts.platform.system', return_value=system), \
                 patch('venus_mcp.artifacts.asyncio.create_subprocess_exec', new=AsyncMock(return_value=process)) as launch:
                result = await open_folder(self.root, path.relative_to(self.root).as_posix())
                self.assertEqual(launch.call_args.args, command)
                self.assertNotIn('shell', launch.call_args.kwargs)
                self.assertEqual(result, {'path':str(path.parent), 'requested':True})
                if system == 'Darwin':
                    await open_folder(self.root, '')
                    self.assertEqual(launch.call_args.args, ('open', '-a', 'Finder', str(self.root)))

    async def test_windows_opens_directory_only_and_missing_files_never_launch(self):
        path = self.root/'report.docx'
        path.write_text('test')
        with patch('venus_mcp.artifacts.platform.system', return_value='Windows'), \
             patch('venus_mcp.artifacts.os.startfile', create=True) as launch:
            await open_folder(self.root, path.name)
            launch.assert_called_once_with(str(self.root))
            launch.reset_mock()
            with self.assertRaisesRegex(ValueError, '移动或删除'):
                await open_folder(self.root, 'missing.docx')
            launch.assert_not_called()
        process = type('Process', (), {'wait': AsyncMock(return_value=3)})()
        with patch('venus_mcp.artifacts.platform.system', return_value='Linux'), \
             patch('venus_mcp.artifacts.asyncio.create_subprocess_exec', new=AsyncMock(return_value=process)):
            with self.assertRaisesRegex(RuntimeError, '图形桌面'):
                await open_folder(self.root, path.name)


if __name__ == '__main__':
    unittest.main()
