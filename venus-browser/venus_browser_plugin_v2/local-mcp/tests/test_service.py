import asyncio
import argparse
import contextlib
import io
import socket
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from playwright.async_api import Page
from websockets.asyncio.client import connect
from websockets.asyncio.server import serve
from venus_mcp.playwright_code import execute_python
from venus_mcp.server import Peer, Service, file_path, run_process, listen, start

class ServiceTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.service = Service(self.root, 'unit-test-token')
        self.server = await serve(self.service.handle, '127.0.0.1', 0, max_size=32*1024*1024)
        self.url = f'ws://127.0.0.1:{self.server.sockets[0].getsockname()[1]}/mcp'

    async def asyncTearDown(self):
        self.server.close()
        await self.server.wait_closed()
        self.temp.cleanup()

    async def rpc(self, ws, method, params=None, ident=1):
        await ws.send(json.dumps({'jsonrpc':'2.0','id':ident,'method':method,'params':params or {}}))
        return json.loads(await ws.recv())

    async def initialize(self, ws):
        result = await self.rpc(ws, 'initialize', {'protocolVersion':'2025-11-25','_meta':{'venus/token':'unit-test-token'}})
        self.assertEqual(result['result']['protocolVersion'],'2025-11-25')
        await ws.send(json.dumps({'jsonrpc':'2.0','method':'notifications/initialized'}))

    async def test_auth_lifecycle_and_tools(self):
        async with connect(self.url,proxy=None) as ws:
            self.assertIn('error',await self.rpc(ws,'tools/list'))
            self.assertIn('error',await self.rpc(ws,'initialize',{'_meta':{'venus/token':'wrong'}}))
            await self.initialize(ws)
            tools = (await self.rpc(ws,'tools/list'))['result']['tools']
            self.assertEqual({t['name'] for t in tools},{'command','browser_code'})
            result=await self.rpc(ws,'tools/call',{'name':'command','arguments':{'cmd':'echo hello'},'_meta':{'conversationId':'one'}})
            self.assertFalse(result['result']['isError'])
            self.assertIn('hello',result['result']['structuredContent']['stdout'])
            result=await self.rpc(ws,'tools/call',{'name':'command','arguments':{'cmd':'exit 7'},'_meta':{'conversationId':'one'}})
            self.assertTrue(result['result']['isError'])
            self.assertEqual(result['result']['structuredContent']['exit_code'],7)

    async def test_origin_and_cdp_capability(self):
        async with connect(self.url,proxy=None,origin='https://evil.example') as ws:
            await ws.wait_closed()
            self.assertEqual(ws.close_code,1008)
        async with connect(self.url.replace('/mcp','/cdp/guess'),proxy=None) as ws:
            await ws.wait_closed()
            self.assertEqual(ws.close_code,1008)

    async def test_artifact_operations_are_authenticated_and_bound_to_original_workspace(self):
        async with connect(self.url,proxy=None) as ws:
            params={'operation':'artifact_inventory','conversationId':'one'}
            self.assertIn('error',await self.rpc(ws,'venus/workspace',params))
            await self.initialize(ws)
            directory=self.root/'task-one';directory.mkdir(exist_ok=True)
            (directory/'report.docx').write_text('artifact')
            result=(await self.rpc(ws,'venus/workspace',params))['result']
            self.assertEqual(result['files'][0]['path'],'report.docx')
            self.assertTrue(result['complete'])
            params.update(operation='open_folder',path='report.docx',expectedWorkspace='/different')
            with patch('venus_mcp.server.open_folder',new=AsyncMock(return_value={'requested':True})) as launch:
                self.assertIn('error',await self.rpc(ws,'venus/workspace',params))
                launch.assert_not_called()
                params['expectedWorkspace']=str(directory)
                self.assertTrue((await self.rpc(ws,'venus/workspace',params))['result']['requested'])
                launch.assert_awaited_once_with(directory,'report.docx')
    async def test_workspace_isolation_and_paths(self):
        async with connect(self.url,proxy=None) as ws:
            await self.initialize(ws)
            def args(operation,conversation='one',**kwargs):
                return {'operation':operation,'conversationId':conversation,**kwargs}
            first=(await self.rpc(ws,'venus/workspace',args('info')))['result']['path']
            other=(await self.rpc(ws,'venus/workspace',args('info','two')))['result']['path']
            self.assertNotEqual(first,other)
            self.assertIn('error',await self.rpc(ws,'venus/workspace',args('read',path='../secret')))
            await self.rpc(ws,'venus/workspace',args('write',path='a.txt',data='aGk='))
            self.assertEqual((await self.rpc(ws,'venus/workspace',args('read',path='a.txt')))['result']['data'],'aGk=')
            saved=(await self.rpc(ws,'venus/workspace',args('saveDownload',path='a.txt',data='Yg==')))['result']
            self.assertEqual(saved['path'],'a (1).txt')
            self.assertIn('error',await self.rpc(ws,'venus/workspace',args('read','two',path='a.txt')))

    async def test_timeout_and_cancel_kill_process(self):
        path=self.root/'late.txt'
        command=[sys.executable,'-c',f'import time;time.sleep(1);open({str(path)!r},"w").write("bad")']
        with self.assertRaisesRegex(ValueError,'timed out'):
            await run_process(command,self.root,timeout=.1)
        task=asyncio.create_task(run_process(command,self.root))
        await asyncio.sleep(.1)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):await task
        await asyncio.sleep(1.1)
        self.assertFalse(path.exists())

    async def test_command_expires_after_three_seconds_and_browser_code_after_six(self):
        async def command():
            with self.assertRaisesRegex(ValueError, 'timed out after 3s'):
                await run_process('python -c "import time; time.sleep(15)"', self.root, shell=True)

        async def snippet():
            page = AsyncMock(spec=Page)
            async def slow_title():
                await asyncio.sleep(15)
            page.title.side_effect = slow_title
            with patch('venus_mcp.playwright_code._as_async_target', return_value=page):
                with self.assertRaisesRegex(TimeoutError, 'deadline exceeded after 6s'):
                    await execute_python('return await page.title()', page)
                with self.assertRaisesRegex(TimeoutError, 'custom timeout'):
                    await execute_python("raise TimeoutError('custom timeout')", page)

        await asyncio.wait_for(asyncio.gather(command(), snippet()), timeout=9)

    async def test_browser_worker_has_nine_second_hard_limit(self):
        peer = Peer(self.service, None)
        peer.ready = True
        peer.reverse = AsyncMock()
        with patch('venus_mcp.server.run_process', new_callable=AsyncMock) as run:
            run.return_value = {'exit_code': 0, 'stdout': '{"value": 1}', 'stderr': ''}
            result = await peer.dispatch('tools/call', {'name': 'browser_code',
                'arguments': {'code': 'return 1'}, '_meta': {'conversationId': 'one', 'targetId': 'tab'}})
            self.assertFalse(result['isError'], result)
            self.assertEqual(run.await_args.kwargs['timeout'], 9)

    async def test_mcp_cancellation_does_not_break_connection(self):
        async with connect(self.url,proxy=None) as ws:
            await self.initialize(ws)
            await ws.send(json.dumps({'jsonrpc':'2.0','id':42,'method':'tools/call','params':{'name':'command','arguments':{'cmd':'python -c "import time; time.sleep(30)"'},'_meta':{'conversationId':'one'}}}))
            await asyncio.sleep(.1)
            await ws.send(json.dumps({'jsonrpc':'2.0','method':'notifications/cancelled','params':{'requestId':42}}))
            result=json.loads(await ws.recv())
            self.assertEqual(result['error']['code'],-32800)
            self.assertEqual((await self.rpc(ws,'ping'))['result'],{})

    async def test_disconnect_stops_command(self):
        ws=await connect(self.url,proxy=None)
        await self.initialize(ws)
        await ws.send(json.dumps({'jsonrpc':'2.0','id':42,'method':'tools/call','params':{'name':'command','arguments':{'cmd':'python -c "import time; from pathlib import Path; time.sleep(1); Path(\'late.txt\').write_text(\'bad\')"'},'_meta':{'conversationId':'one'}}}))
        await asyncio.sleep(.1)
        await ws.close()
        await asyncio.sleep(1.1)
        self.assertFalse((self.root/'task-one'/'late.txt').exists())

    async def test_symlinks_do_not_escape_workspace(self):
        if os.name!='posix':self.skipTest('POSIX symlink fixture')
        outside=self.root.parent/'outside.txt'
        (self.root/'link').symlink_to(outside)
        with self.assertRaises(ValueError):file_path(self.root,'link')

class PortSelectionTests(unittest.IsolatedAsyncioTestCase):
    async def test_occupied_port_falls_back_and_accepts_mcp(self):
        with tempfile.TemporaryDirectory() as tmp, socket.socket() as occupied:
            occupied.bind(('127.0.0.1', 0))
            occupied.listen()
            requested=occupied.getsockname()[1]
            service=Service(Path(tmp), 'test-token')
            async with listen(service, requested) as server:
                self.assertNotEqual(service.port, requested)
                self.assertGreater(service.port, 0)
                self.assertEqual(service.port, server.sockets[0].getsockname()[1])
                async with connect(f'ws://127.0.0.1:{service.port}/mcp', proxy=None) as ws:
                    await ws.send(json.dumps({'jsonrpc':'2.0','id':1,'method':'initialize','params':{'_meta':{'venus/token':'test-token'}}}))
                    self.assertEqual(json.loads(await ws.recv())['result']['serverInfo']['name'],'venus-local-mcp')

    async def test_os_allocated_port_is_persisted_printed_and_reused(self):
        with tempfile.TemporaryDirectory() as tmp:
            config=Path(tmp)/'config.json'
            args=argparse.Namespace(config=str(config),workspace=str(Path(tmp)/'workspace'),port=0)
            async def boot():
                task=asyncio.create_task(start(args))
                for _ in range(200):
                    if task.done():await task
                    if config.exists():
                        data=json.loads(config.read_text())
                        if data.get('port'):return task,data
                    await asyncio.sleep(.01)
                task.cancel()
                await asyncio.gather(task,return_exceptions=True)
                self.fail('Server did not start')
            output=io.StringIO()
            with contextlib.redirect_stdout(output):
                task,saved=await boot()
                try:
                    self.assertIn(saved['endpoint'],output.getvalue())
                    self.assertIn('extension Settings',output.getvalue())
                    self.assertIn(saved['token'],output.getvalue())
                    self.assertGreater(saved['port'],0)
                    self.assertEqual(saved['endpoint'],f'ws://127.0.0.1:{saved["port"]}/mcp')
                    if os.name=='posix':self.assertEqual(config.stat().st_mode&0o777,0o600)
                finally:
                    task.cancel()
                    await asyncio.gather(task,return_exceptions=True)
                args.port=None
                # Keep the persisted config intact and wait for the second startup
                # message to verify that the saved port was actually rebound.
                restarted=asyncio.create_task(start(args))
                try:
                    for _ in range(200):
                        if restarted.done():await restarted
                        if output.getvalue().count('Venus MCP is ready.')==2:break
                        await asyncio.sleep(.01)
                    self.assertEqual(output.getvalue().count('Venus MCP is ready.'),2)
                    restarted_config=json.loads(config.read_text())
                    self.assertEqual(restarted_config['port'],saved['port'])
                    self.assertEqual(restarted_config['token'],saved['token'])
                    self.assertNotEqual(restarted_config['instance_id'],saved['instance_id'])
                finally:
                    restarted.cancel()
                    await asyncio.gather(restarted,return_exceptions=True)

    async def test_invalid_port_does_not_silently_fall_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            for port in [-1,65536,True]:
                with self.assertRaises(ValueError):
                    async with listen(Service(Path(tmp),'token'),port):pass

if __name__=='__main__':unittest.main()
