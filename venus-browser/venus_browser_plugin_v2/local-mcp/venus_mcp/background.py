"""User-session service registration; no administrator privileges or shell eval."""
import argparse
import asyncio
import base64
import json
import os
from pathlib import Path
import platform
import plistlib
import stat
import subprocess
import sys
import time
from urllib.parse import urlsplit

from websockets.asyncio.client import connect

LABEL = 'com.venus.local-mcp'
UNIT = 'venus-mcp.service'
TASK = 'VenusLocalMcp'


def run(args, *, check=True):
    result = subprocess.run(args, capture_output=True, text=True)
    if check and result.returncode:
        raise RuntimeError((result.stderr or result.stdout).strip() or f'{args[0]} failed ({result.returncode})')
    return result


def ps(script):
    encoded = base64.b64encode(("$ErrorActionPreference='Stop';\n"+script).encode('utf-16le')).decode()
    return ['powershell.exe', '-NoProfile', '-NonInteractive', '-EncodedCommand', encoded]


def ps_quote(value):
    return "'" + str(value).replace("'", "''") + "'"


def systemd_quote(value):
    return '"' + str(value).replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('$','$$').replace('\n','\\n').replace('\r','\\r') + '"'


def service_command(install_dir, config, workspace, port):
    python = install_dir / ('venv/Scripts/pythonw.exe' if os.name == 'nt' else 'venv/bin/python')
    args = [str(python), '-m', 'venus_mcp.server', '--background', '--config', str(config),
            '--workspace', str(workspace), '--log-file', str(config.parent/'service.log')]
    if port is not None:
        args += ['--port', str(port)]
    return args


def launch_agent(command, log):
    return plistlib.dumps({'Label':LABEL, 'ProgramArguments':command, 'RunAtLoad':True,
                          'KeepAlive':True, 'ThrottleInterval':10,
                          'StandardOutPath':str(log), 'StandardErrorPath':str(log)})


def systemd_unit(command):
    return ('[Unit]\nDescription=Venus local MCP\nStartLimitIntervalSec=0\n\n'
            '[Service]\nType=simple\nExecStart='+' '.join(map(systemd_quote,command))+
            '\nRestart=always\nRestartSec=5\nTimeoutStopSec=15\nKillMode=control-group\n\n'
            '[Install]\nWantedBy=default.target\n')


def windows_install(command):
    # Task Scheduler runs Python directly (no shell parsing); subprocess performs
    # Windows argv quoting, including paths containing spaces and apostrophes.
    return (f'$user=[Security.Principal.WindowsIdentity]::GetCurrent().Name;\n'
            f'$action=New-ScheduledTaskAction -Execute {ps_quote(command[0])} '
            f'-Argument {ps_quote(subprocess.list2cmdline(command[1:]))};\n'
            '$trigger=New-ScheduledTaskTrigger -AtLogOn -User $user;\n'
            '$principal=New-ScheduledTaskPrincipal -UserId $user -LogonType Interactive -RunLevel Limited;\n'
            '$settings=New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) '
            '-RestartCount 999 -RestartInterval (New-TimeSpan -Minutes 1) '
            '-AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -StartWhenAvailable -MultipleInstances IgnoreNew;\n'
            f'Register-ScheduledTask -TaskName {ps_quote(TASK)} -Action $action -Trigger $trigger '
            '-Principal $principal -Settings $settings -Force | Out-Null;\n'
            f'Start-ScheduledTask -TaskName {ps_quote(TASK)}')


class Manager:
    def __init__(self, install_dir, config, workspace=None, port=None, *, system=None, home=None):
        self.install_dir = Path(install_dir).expanduser().absolute()
        self.config = Path(config).expanduser().absolute()
        self.workspace = Path(workspace or Path.home()/'VenusWorkspace').expanduser().absolute()
        self.port = port
        self.system = system or platform.system()
        self.home = Path(home or Path.home())
        self.plist = self.home/'Library/LaunchAgents'/f'{LABEL}.plist'
        self.unit = self.home/'.config/systemd/user'/UNIT
        self.domain = f'gui/{os.getuid()}' if hasattr(os, 'getuid') else ''
        self.registration = self.config.parent/'background.json'

    def stop(self):
        if self.system == 'Darwin':
            # bootout removes this job from the current login, preventing KeepAlive
            # from undoing an intentional stop. The plist remains for the next login.
            if run(['launchctl','print',f'{self.domain}/{LABEL}'],check=False).returncode == 0:
                run(['launchctl','bootout',f'{self.domain}/{LABEL}'])
        elif self.system == 'Linux':
            result=run(['systemctl','--user','show',UNIT,'--property=LoadState','--value'],check=False)
            if result.returncode==0 and result.stdout.strip() not in ('','not-found'):
                run(['systemctl','--user','stop',UNIT])
        elif self.system == 'Windows':
            run(ps(f'if(Get-ScheduledTask -TaskName {ps_quote(TASK)} -ErrorAction SilentlyContinue) {{ Stop-ScheduledTask -TaskName {ps_quote(TASK)} }}'))
        else:
            raise RuntimeError('Unsupported platform: '+self.system)

    def prepare_launch_agent(self, command):
        # Reinstall/restart usually reuses the same definition. Do not require
        # another write or chmod when the existing file is already correct.
        operation = 'create LaunchAgents directory / 创建自启动目录'
        try:
            self.plist.parent.mkdir(parents=True, exist_ok=True)
            expected = launch_agent(command, self.config.parent/'launcher.log')
            operation = 'read LaunchAgent plist / 读取自启动配置'
            try:
                existing = self.plist.read_bytes()
            except FileNotFoundError:
                existing = None
            if existing != expected:
                operation = 'write LaunchAgent plist / 写入自启动配置'
                self.plist.write_bytes(expected)
            operation = 'inspect LaunchAgent permissions / 检查自启动文件权限'
            if stat.S_IMODE(self.plist.stat().st_mode) != 0o600:
                operation = 'set LaunchAgent permissions / 设置自启动文件权限'
                self.plist.chmod(0o600)
        except OSError as error:
            raise RuntimeError(f'{operation} failed: {self.plist}\n{error}\n'
                               'Background registration did not complete / 后台服务注册未完成。') from error

    def install(self):
        self.config.parent.mkdir(parents=True,exist_ok=True)
        self.stop()
        # Wait for any previous managed listener to close; never kill an unrelated PID.
        for _ in range(30):
            if not asyncio.run(probe(self.config)):break
            time.sleep(.1)
        else:
            raise RuntimeError('A Venus service is already running. Stop the foreground terminal with Ctrl+C, then rerun the installer.')
        command=service_command(self.install_dir,self.config,self.workspace,self.port)
        if not Path(command[0]).is_file():
            raise RuntimeError('Installed Python is missing: '+command[0])
        if self.system == 'Darwin':
            self.prepare_launch_agent(command)
            run(['launchctl','enable',f'{self.domain}/{LABEL}'])
            run(['launchctl','bootstrap',self.domain,str(self.plist)])
        elif self.system == 'Linux':
            self.unit.parent.mkdir(parents=True,exist_ok=True)
            self.unit.write_text(systemd_unit(command))
            run(['systemctl','--user','daemon-reload'])
            run(['systemctl','--user','enable','--now',UNIT])
        elif self.system == 'Windows':
            run(ps(windows_install(command)))
        else:
            raise RuntimeError('Unsupported platform: '+self.system)
        from .server import save_config
        save_config(self.registration,{'install_dir':str(self.install_dir),'config':str(self.config),
                                      'workspace':str(self.workspace),'port':self.port})
        save_config(self.install_dir/'service-config.json',{'config':str(self.config)})
        for _ in range(100):
            ready=asyncio.run(probe(self.config,managed=True))
            if ready:
                show(ready, self.config)
                return
            time.sleep(.2)
        raise RuntimeError(f'Background service did not become ready. Check {self.config.parent / "service.log"} and the OS service manager.')

    def uninstall(self):
        self.stop()
        if self.system=='Darwin':
            self.plist.unlink(missing_ok=True)
        elif self.system=='Linux':
            run(['systemctl','--user','disable',UNIT],check=False)
            self.unit.unlink(missing_ok=True)
            run(['systemctl','--user','daemon-reload'])
        elif self.system=='Windows':
            run(ps(f'if(Get-ScheduledTask -TaskName {ps_quote(TASK)} -ErrorAction SilentlyContinue) {{ Unregister-ScheduledTask -TaskName {ps_quote(TASK)} -Confirm:$false }}'))
        self.registration.unlink(missing_ok=True)


async def probe(config, managed=False):
    try:
        saved=json.loads(Path(config).read_text())
        url=urlsplit(saved['endpoint'])
        if url.scheme!='ws' or url.hostname!='127.0.0.1' or url.path!='/mcp':return None
        async with connect(saved['endpoint'],proxy=None,open_timeout=1,close_timeout=1) as ws:
            await ws.send(json.dumps({'jsonrpc':'2.0','id':1,'method':'initialize','params':{
                'protocolVersion':'2025-11-25','capabilities':{},'clientInfo':{'name':'venus-service-manager','version':'0.1.0'},'_meta':{'venus/token':saved['token']}}}))
            response=json.loads(await asyncio.wait_for(ws.recv(),1))
            result=response.get('result',{})
            if result.get('serverInfo',{}).get('name')!='venus-local-mcp':return None
            if managed:
                info=result.get('capabilities',{}).get('experimental',{}).get('venus/service',{})
                if not info.get('background') or info.get('instanceId')!=saved.get('instance_id'):return None
            return saved
    except (OSError,ValueError,KeyError,TimeoutError):
        return None
    except Exception:
        return None


def show(saved,config):
    print('Venus MCP is running in the background. You can close this terminal.\n'
          '后台服务已启动，可关闭终端；下次登录自动启动。\n'
          'Copy these values into extension Settings / 复制到插件设置：\n'
          f'  Local service URL / 本地服务地址: {saved["endpoint"]}\n'
          f'  Connection token / 本地服务连接密钥: {saved["token"]}\n'
          f'Logs / 日志: {config.parent / "service.log"}',flush=True)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action',choices=['install','restart','stop','status','uninstall'])
    parser.add_argument('--install-dir',type=Path)
    parser.add_argument('--config',type=Path)
    parser.add_argument('--workspace',type=Path)
    parser.add_argument('--port',type=int)
    args=parser.parse_args()
    try:
        installation=args.install_dir or Path(sys.executable).parent.parent.parent
        pointer=Path(installation)/'service-config.json'
        installed=json.loads(pointer.read_text()) if pointer.exists() else {}
        args.config=Path(args.config or installed.get('config') or Path.home()/'.venus-mcp/config.json').expanduser().absolute()
        if args.action=='status':
            saved=asyncio.run(probe(args.config,managed=True))
            if not saved:raise RuntimeError('Background service is not running. Run service.sh restart (Windows: service.cmd restart).')
            show(saved,args.config);return
        saved_path=args.config.parent/'background.json'
        previous=json.loads(saved_path.read_text()) if saved_path.exists() else {}
        # sys.executable keeps the venv path; resolving its symlink loses it on macOS.
        install_dir=args.install_dir or previous.get('install_dir') or Path(sys.executable).parent.parent.parent
        manager=Manager(install_dir,args.config,args.workspace or previous.get('workspace'),
                        args.port if args.port is not None else previous.get('port'))
        if args.action in ('install','restart'):manager.install()
        elif args.action=='stop':manager.stop();print('Background service stopped for this login session.')
        else:manager.uninstall();print('Autostart removed; task files and connection config are preserved.')
    except (OSError,ValueError,RuntimeError) as error:
        parser.exit(1,str(error)+'\n')


if __name__=='__main__':main()
