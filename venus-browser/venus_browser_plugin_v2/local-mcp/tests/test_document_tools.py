import os
from subprocess import CompletedProcess
import unittest
from unittest.mock import patch

from venus_mcp import document_tools as tools


class DocumentToolTests(unittest.TestCase):
    def test_default_mac_install_only_checks_and_installs_poppler(self):
        with patch.object(tools, 'find_tool', side_effect=[None, '/opt/homebrew/bin/brew', 'a', 'b', 'c']) as find, \
             patch.object(tools.platform, 'system', return_value='Darwin'), \
             patch.object(tools, 'run', return_value=True) as run:
            self.assertEqual(tools.main('china'), 0)
            self.assertEqual(run.call_args.args[0], ['/opt/homebrew/bin/brew', 'install', 'poppler'])
            run.assert_called_once()
            self.assertEqual([call.args[0] for call in find.call_args_list], ['pdfinfo', 'brew', *tools.POPPLER])

    def test_full_install_includes_office_and_ocr(self):
        missing = {'LibreOffice', 'Tesseract', 'eng', 'chi_sim'}
        with patch.object(tools, 'missing_tools', side_effect=[missing, set()]) as check, \
             patch.object(tools.platform, 'system', return_value='Darwin'), \
             patch.object(tools, 'install_mac') as install:
            self.assertEqual(tools.main('china', 'required'), 0)
            check.assert_called_with(full=True)
            install.assert_called_once_with(missing, 'china')

    def test_mac_launch_agent_finds_brew_and_standalone_app(self):
        with patch.object(tools.platform, 'system', return_value='Darwin'), \
             patch.dict(os.environ, {'PATH': '/usr/bin:/bin'}), \
             patch.object(tools.shutil, 'which', return_value=None) as which:
            tools.find_tool('pdfinfo')
            folders = which.call_args_list[0].kwargs['path'].split(os.pathsep)
            self.assertIn('/opt/homebrew/bin', folders)
            self.assertIn('/usr/local/bin', folders)
            which.reset_mock()
            tools.find_tool('soffice')
            self.assertIn('/Applications/LibreOffice.app/Contents/MacOS', which.call_args_list[0].kwargs['path'])

    def test_mac_missing_brew_installs_then_rechecks_and_honors_custom_mirrors(self):
        with patch.dict(os.environ, {'HOMEBREW_API_DOMAIN': 'https://example.test/api'}), \
             patch.object(tools, 'find_tool', side_effect=[None, '/opt/homebrew/bin/brew']), \
             patch.object(tools, 'install_homebrew', return_value=True) as bootstrap, \
             patch.object(tools, 'run', return_value=True) as run:
            tools.install_mac({'LibreOffice','Poppler','Tesseract','eng','chi_sim'}, 'china')
            bootstrap.assert_called_once()
            self.assertEqual([call.args[0][1:] for call in run.call_args_list], [
                ['install', '--cask', 'libreoffice'], ['install', 'poppler'],
                ['install', 'tesseract'], ['install', 'tesseract-lang']])
            self.assertEqual(run.call_args.args[1]['HOMEBREW_API_DOMAIN'], 'https://example.test/api')

    def test_mac_installs_only_missing_ocr_language(self):
        with patch.object(tools, 'find_tool', return_value='/usr/local/bin/brew'), \
             patch.object(tools.subprocess, 'run', return_value=CompletedProcess([], 0, 'eng\nosd\n', '')), \
             patch.object(tools, 'run', return_value=True) as run:
            missing = tools.missing_tools(full=True)
            self.assertEqual(missing, {'chi_sim'})
            tools.install_mac(missing, 'official')
            run.assert_called_once()
            self.assertEqual(run.call_args.args[0], ['/usr/local/bin/brew','install','tesseract-lang'])

    def test_no_install_when_already_available(self):
        with patch.object(tools, 'missing_tools', return_value=set()), patch.object(tools, 'run') as run:
            self.assertEqual(tools.main('china'), 0)
            run.assert_not_called()
