import asyncio
import contextlib
import io
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from venus_mcp.background import (Manager, launch_agent, probe, service_command,
                                  systemd_unit, windows_install)
from venus_mcp.installation import copy_extension


class RegistrationTests(unittest.TestCase):
    def test_mac_unchanged_plist_needs_no_write_or_chmod(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            manager=Manager(root,root/'config.json',system='Darwin',home=root)
            command=service_command(root,manager.config,manager.workspace,None)
            manager.prepare_launch_agent(command)
            original=manager.plist.read_bytes()
            with patch.object(Path,'write_bytes',side_effect=PermissionError('write blocked')) as write, \
                 patch.object(Path,'chmod',side_effect=PermissionError('chmod blocked')) as chmod:
                manager.prepare_launch_agent(command)
                write.assert_not_called()
                chmod.assert_not_called()
            self.assertEqual(manager.plist.read_bytes(),original)

    def test_mac_changed_definition_is_updated_and_permissions_repaired(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            manager=Manager(root,root/'config.json',system='Darwin',home=root)
            command=service_command(root,manager.config,manager.workspace,None)
            manager.prepare_launch_agent(command)
            manager.plist.chmod(0o644)
            changed=service_command(root,manager.config,manager.workspace,38766)
            manager.prepare_launch_agent(changed)
            self.assertEqual(plistlib.loads(manager.plist.read_bytes())['ProgramArguments'],changed)
            self.assertEqual(manager.plist.stat().st_mode&0o777,0o600)
            manager.plist.chmod(0o644)
            manager.prepare_launch_agent(changed)
            self.assertEqual(manager.plist.stat().st_mode&0o777,0o600)

    def test_mac_plist_failure_identifies_the_operation_and_preserves_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            manager=Manager(root,root/'config.json',system='Darwin',home=root)
            command=service_command(root,manager.config,manager.workspace,None)
            manager.prepare_launch_agent(command)
            original=manager.plist.read_bytes()
            denied=PermissionError(1,'Operation not permitted',str(manager.plist))
            with patch.object(Path,'write_bytes',side_effect=denied):
                with self.assertRaisesRegex(RuntimeError,'write LaunchAgent plist') as caught:
                    manager.prepare_launch_agent(command+['--port','38766'])
            self.assertIs(caught.exception.__cause__,denied)
            self.assertEqual(manager.plist.read_bytes(),original)
            manager.plist.chmod(0o644)
            with patch.object(Path,'chmod',side_effect=denied):
                with self.assertRaisesRegex(RuntimeError,'set LaunchAgent permissions'):
                    manager.prepare_launch_agent(command)

    def test_mac_registration_uses_literal_arguments_and_user_launch_agent(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/"spaces and 'quotes' $dollar"
            python=root/'venv/bin/python';python.parent.mkdir(parents=True);python.touch()
            config=root/'config/config.json'
            manager=Manager(root,config,root/'Task Files',system='Darwin',home=root/'home')
            commands=[]
            def run(args,check=True):
                commands.append(args)
                return subprocess.CompletedProcess(args,1 if args[1]=='print' else 0,'','')
            ready={'endpoint':'ws://127.0.0.1:12345/mcp','token':'test'}
            with patch('venus_mcp.background.run',side_effect=run), patch('venus_mcp.background.probe',new=AsyncMock(side_effect=[None,ready])),contextlib.redirect_stdout(io.StringIO()):
                manager.install()
            data=plistlib.loads(manager.plist.read_bytes())
            self.assertEqual(data['ProgramArguments'][0],str(python))
            self.assertIn(str(root/'Task Files'),data['ProgramArguments'])
            self.assertTrue(data['RunAtLoad']);self.assertTrue(data['KeepAlive'])
            self.assertIn(['launchctl','bootstrap',manager.domain,str(manager.plist)],commands)
            self.assertEqual(json.loads((root/'service-config.json').read_text())['config'],str(config))

    def test_stop_unloads_mac_keepalive_and_uninstall_removes_autostart_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=root/'config.json';config.write_text('{}')
            manager=Manager(root,config,system='Darwin',home=root)
            manager.plist.parent.mkdir(parents=True);manager.plist.write_bytes(b'fixture')
            with patch('venus_mcp.background.run',return_value=subprocess.CompletedProcess([],0,'','')) as run:
                manager.uninstall()
            self.assertIn((['launchctl','bootout',f'{manager.domain}/com.venus.local-mcp'],),[c.args for c in run.call_args_list])
            self.assertFalse(manager.plist.exists());self.assertTrue(config.exists())

    def test_existing_foreground_service_is_not_killed_or_registered_twice(self):
        with tempfile.TemporaryDirectory() as tmp:
            manager=Manager(tmp,Path(tmp)/'config.json',system='Darwin')
            with patch.object(manager,'stop'),patch('venus_mcp.background.probe',new=AsyncMock(return_value={'endpoint':'ws://127.0.0.1:1/mcp'})),patch('venus_mcp.background.time.sleep'),patch('venus_mcp.background.run') as run:
                with self.assertRaisesRegex(RuntimeError,'Ctrl\\+C'):manager.install()
                run.assert_not_called()

    def test_linux_and_windows_definitions_restart_and_quote_paths(self):
        command=['/tmp/space dir/python','-m','venus_mcp.server','--workspace','/tmp/%n/$HOME/"quoted"']
        unit=systemd_unit(command)
        self.assertIn('Restart=always',unit);self.assertIn('WantedBy=default.target',unit)
        self.assertIn('%%n/$$HOME/',unit);self.assertIn('"/tmp/space dir/python"',unit)
        script=windows_install([r"C:\Users\O'Brien\Local Files\pythonw.exe",'-m','venus_mcp.server'])
        self.assertIn("O''Brien",script)
        self.assertIn('-AtLogOn',script);self.assertIn('-RestartCount',script)
        self.assertIn('-ExecutionTimeLimit ([TimeSpan]::Zero)',script)
        self.assertIn('-RunLevel Limited',script)

    def test_source_and_release_installs_copy_extension_without_local_credentials(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)/'source';root.mkdir()
            for name in ['manifest.json','service-worker.js','sidepanel.html','sidepanel.js','sidepanel.css','page-assistant.js']:(root/name).write_text('{}')
            (root/'config').mkdir();(root/'config/model-defaults.local.json').write_text('secret')
            (root/'config/model-defaults.example.json').write_text('{}')
            target=copy_extension(root,Path(tmp)/'installed/extension')
            self.assertTrue((target/'manifest.json').exists())
            self.assertFalse((target/'config/model-defaults.local.json').exists())
            release=Path(tmp)/'release';release.mkdir();root.rename(release/'extension')
            target=copy_extension(release,Path(tmp)/'another/extension')
            self.assertTrue((target/'config/model-defaults.example.json').exists())


class BackgroundProcessTests(unittest.IsolatedAsyncioTestCase):
    async def test_detached_service_readiness_logs_and_restart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp);config=root/'config.json';log=root/'service.log'
            async def boot():
                process=await asyncio.create_subprocess_exec(sys.executable,'-m','venus_mcp.server','--background',
                    '--config',str(config),'--workspace',str(root/'workspace'),'--log-file',str(log),
                    stdin=asyncio.subprocess.DEVNULL,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,
                    **({'start_new_session':True} if os.name=='posix' else {}))
                try:
                    for _ in range(200):
                        if process.returncode is not None:self.fail('Background process exited before ready: '+log.read_text())
                        saved=await probe(config,managed=True)
                        if saved:return process,saved
                        await asyncio.sleep(.02)
                    self.fail('Background startup timed out')
                except BaseException:
                    if process.returncode is None:process.kill()
                    await process.wait();raise
            first=None;second=None
            try:
                first,saved=await boot()
                self.assertIn(saved['endpoint'],log.read_text())
                self.assertNotIn(saved['token'],log.read_text())
                first.terminate();await asyncio.wait_for(first.wait(),10)
                self.assertIsNone(await probe(config,managed=True))
                second,again=await boot()
                self.assertEqual(saved['port'],again['port']);self.assertEqual(saved['token'],again['token'])
                self.assertNotEqual(saved['instance_id'],again['instance_id'])
            finally:
                for process in [first,second]:
                    if process and process.returncode is None:
                        process.terminate();await asyncio.wait_for(process.wait(),10)

if __name__=='__main__':unittest.main()
