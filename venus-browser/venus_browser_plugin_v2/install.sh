#!/bin/sh
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install_dir=${VENUS_INSTALL_DIR:-"$HOME/.local/share/venus-mcp"}
download_source=${VENUS_DOWNLOAD_SOURCE:-china}
case "$download_source" in
  china)
    uv_installer_url=${VENUS_UV_INSTALLER_URL:-https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease/uv-installer.sh}
    UV_DOWNLOAD_URL=${UV_DOWNLOAD_URL:-https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease}
    UV_PYTHON_INSTALL_MIRROR=${UV_PYTHON_INSTALL_MIRROR:-https://mirrors.ustc.edu.cn/github-release/astral-sh/python-build-standalone}
    if [ -z "${UV_DEFAULT_INDEX:-}" ] && [ -z "${UV_INDEX_URL:-}" ]; then
      UV_DEFAULT_INDEX=https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple
      export UV_DEFAULT_INDEX
    fi
    export UV_DOWNLOAD_URL UV_PYTHON_INSTALL_MIRROR
    ;;
  official)
    uv_installer_url=${VENUS_UV_INSTALLER_URL:-https://astral.sh/uv/0.9.5/install.sh}
    ;;
  *) printf 'Unknown VENUS_DOWNLOAD_SOURCE: %s (use china or official)\n' "$download_source" >&2; exit 1 ;;
esac
printf 'Download source / 下载源: %s (explicit mirror environment variables take precedence)\n' "$download_source"
mkdir -p "$install_dir/bin"
uv_bootstrapped=0
install_uv() {
  installer=$(mktemp)
  trap 'rm -f "$installer"' EXIT HUP INT TERM
  curl --proto '=https' --tlsv1.2 --retry 2 --connect-timeout 15 --max-time 180 -LsSf "$uv_installer_url" -o "$installer"
  UV_INSTALL_DIR="$install_dir/bin" UV_NO_MODIFY_PATH=1 sh "$installer"
  uv_bin="$install_dir/bin/uv"
  uv_bootstrapped=1
}
if [ -x "$install_dir/bin/uv" ]; then
  uv_bin="$install_dir/bin/uv"
elif command -v uv >/dev/null 2>&1; then
  uv_bin=$(command -v uv)
else
  install_uv
fi
# USTC retains only the latest Python build. Old uv metadata can point at a
# removed build, so refresh our private uv before a first Python download.
if ! "$uv_bin" python find --managed-python --no-python-downloads 3.12 >/dev/null 2>&1; then
  if [ "$download_source" = china ] && [ "$uv_bootstrapped" = 0 ]; then
    printf 'Refreshing installer metadata from the mirror before downloading Python.\n'
    install_uv
  fi
  "$uv_bin" python install 3.12
fi
"$uv_bin" --version
if [ -x "$install_dir/venv/bin/venus-mcp-service" ]; then
  "$install_dir/venv/bin/venus-mcp-service" stop --install-dir "$install_dir"
fi
"$uv_bin" venv --python 3.12 --allow-existing "$install_dir/venv"
"$uv_bin" pip install --reinstall-package venus-local-mcp --python "$install_dir/venv/bin/python" "$source_dir/local-mcp"
"$install_dir/venv/bin/python" -m venus_mcp.installation "$source_dir" "$install_dir"
cat > "$install_dir/start.sh" <<'START'
#!/bin/sh
set -eu
install_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$install_dir/venv/bin/venus-mcp" "$@"
START
cat > "$install_dir/service.sh" <<'SERVICE'
#!/bin/sh
set -eu
install_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
exec "$install_dir/venv/bin/venus-mcp-service" "$@" --install-dir "$install_dir"
SERVICE
chmod +x "$install_dir/start.sh" "$install_dir/service.sh"
printf '\nInstalled. Load the extension folder in chrome://extensions (Developer mode).\nExtension: %s/extension\nRegistering background autostart; connection details follow after readiness is verified.\n\n' "$install_dir"
"$install_dir/service.sh" install "$@"
"$install_dir/venv/bin/python" - "$install_dir/service.sh" <<'HELP'
import shlex
import sys

service = shlex.quote(sys.argv[1])
print(f"""
MCP 已在后台运行，可以关闭此终端。服务管理命令 / Manage background service:

关闭 MCP（本次登录期间停止，下次登录仍会自启动） / Stop:
  {service} stop
开启或重启 MCP（后台运行） / Start or restart:
  {service} restart
查看运行状态、地址和连接密钥 / Status:
  {service} status
关闭 MCP 并取消登录自启动（保留用户文件） / Disable autostart:
  {service} uninstall

取消自启动后，也可使用上面的 restart 命令重新开启并恢复登录自启动。
""")
HELP
