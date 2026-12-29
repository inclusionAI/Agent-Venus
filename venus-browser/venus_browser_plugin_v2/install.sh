#!/bin/sh
set -eu
source_dir=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)
install_dir=${VENUS_INSTALL_DIR:-"$HOME/.local/share/venus-mcp"}
download_source=${VENUS_DOWNLOAD_SOURCE:-china}
document_tools=${VENUS_DOCUMENT_TOOLS:-skip}
case "$document_tools" in
  auto|required|skip) ;;
  *) printf 'Invalid VENUS_DOCUMENT_TOOLS: %s (use auto, required or skip)\n' "$document_tools" >&2; exit 1 ;;
esac
official_installer=https://astral.sh/uv/0.9.5/install.sh
auto_uv=0
auto_python=0
auto_index=0
case "$download_source" in
  china)
    if [ -z "${VENUS_UV_INSTALLER_URL:-}${UV_DOWNLOAD_URL:-}" ]; then auto_uv=1; fi
    if [ -z "${UV_PYTHON_INSTALL_MIRROR:-}" ]; then auto_python=1; fi
    uv_installer_url=${VENUS_UV_INSTALLER_URL:-https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease/uv-installer.sh}
    UV_DOWNLOAD_URL=${UV_DOWNLOAD_URL:-https://mirrors.ustc.edu.cn/github-release/astral-sh/uv/LatestRelease}
    UV_PYTHON_INSTALL_MIRROR=${UV_PYTHON_INSTALL_MIRROR:-https://mirrors.ustc.edu.cn/github-release/astral-sh/python-build-standalone}
    if [ -z "${UV_DEFAULT_INDEX:-}" ] && [ -z "${UV_INDEX_URL:-}" ]; then
      auto_index=1
      UV_DEFAULT_INDEX=https://mirrors.tuna.tsinghua.edu.cn/pypi/web/simple
      export UV_DEFAULT_INDEX
    fi
    export UV_DOWNLOAD_URL UV_PYTHON_INSTALL_MIRROR
    ;;
  official)
    uv_installer_url=${VENUS_UV_INSTALLER_URL:-$official_installer}
    ;;
  *) printf 'Unknown VENUS_DOWNLOAD_SOURCE: %s (use china or official)\n' "$download_source" >&2; exit 1 ;;
esac
printf 'Download source / 下载源: %s (explicit mirror environment variables take precedence)\n' "$download_source"
mkdir -p "$install_dir/bin"
uv_bootstrapped=0

fetch_uv() {
  curl --proto '=https' --tlsv1.2 --retry 2 --connect-timeout 15 --max-time 180 -LsSf "$1" -o "$2"
}

# A successful installer download does not imply its nested binary download
# succeeded. Only promote a newly staged executable after checking it runs.
uv_from_script() (
  if [ "$2" = official ]; then unset UV_DOWNLOAD_URL; fi
  fetch_uv "$1" "$uv_stage/installer.sh" || exit 1
  UV_INSTALL_DIR="$uv_stage/$2" UV_NO_MODIFY_PATH=1 sh "$uv_stage/installer.sh" || exit 1
  "$uv_stage/$2/uv" --version >/dev/null
)

# PyPI uv 0.9.5 contains standalone executables. Pin both the package path
# and its SHA-256 from https://pypi.org/pypi/uv/0.9.5/json, independent of the mirror.
uv_from_wheel() {
  command -v unzip >/dev/null 2>&1 || return 1
  case "$(uname -s)-$(uname -m)" in
    Darwin-arm64|Darwin-aarch64)
      wheel=b2/26/bd6438cf6d84a6b0b608bcbe9f353d8e424f8fe3b1b73a768984a76bf80b/uv-0.9.5-py3-none-macosx_11_0_arm64.whl
      expected=8603bb902e578463c50c3ddd4ee376ba4172ccdf4979787f8948747d1bb0e18b ;;
    Darwin-x86_64)
      wheel=4e/6c/3508d67f80aac0ddb5806680a6735ff6cb5a14e9b697e5ae145b01050880/uv-0.9.5-py3-none-macosx_10_12_x86_64.whl
      expected=922cd784cce36bbdc7754b590d28c276698c85791c18cd4c6a7e917db4480440 ;;
    Linux-aarch64|Linux-arm64)
      wheel=48/8a/a990d9a39094d4d47bd11edff17573247f3791c33a19626e92c995498e68/uv-0.9.5-py3-none-manylinux_2_17_aarch64.manylinux2014_aarch64.musllinux_1_1_aarch64.whl
      expected=48a3542835d37882ff57d1ff91b757085525d98756712fa61cf9941d3dda8ebf ;;
    Linux-x86_64)
      if [ -e /lib/ld-musl-x86_64.so.1 ]; then
        wheel=eb/fd/d1317e982a8b004339ca372fbf4d1807be5d765420970bde17bbd621cbf9/uv-0.9.5-py3-none-musllinux_1_1_x86_64.whl
        expected=3a4ecbfdcbd3dae4190428874762c791e05d2c97ff2872bf6c0a30ed5c4ea9ca
      else
        wheel=9b/83/a0bdf4abf86ede79b427778fe27e2b4a022c98a7a8ea1745dcd6c6561f17/uv-0.9.5-py3-none-manylinux_2_17_x86_64.manylinux2014_x86_64.whl
        expected=6507bbbcd788553ec4ad5a96fa19364dc0f58b023e31d79868773559a83ec181
      fi ;;
    *) return 1 ;;
  esac
  archive="$uv_stage/uv.whl"
  fetch_uv "https://mirrors.tuna.tsinghua.edu.cn/pypi/web/packages/$wheel" "$archive" || return 1
  if command -v sha256sum >/dev/null 2>&1; then
    actual=$(sha256sum < "$archive") || return 1
  else
    actual=$(shasum -a 256 < "$archive") || return 1
  fi
  if [ "${actual%% *}" != "$expected" ]; then
    printf 'uv SHA-256 校验失败，已拒绝使用该安装包。\n' >&2
    return 1
  fi
  mkdir -p "$uv_stage/wheel" || return 1
  for tool in uv uvx; do
    unzip -p "$archive" "uv-0.9.5.data/scripts/$tool" > "$uv_stage/wheel/$tool" || return 1
    chmod +x "$uv_stage/wheel/$tool" || return 1
  done
  "$uv_stage/wheel/uv" --version >/dev/null
}

install_uv() {
  uv_stage=$(mktemp -d "$install_dir/bin/.uv-stage.XXXXXXXX")
  trap 'rm -rf "$uv_stage"' EXIT
  trap 'exit 1' HUP INT TERM
  if uv_from_script "$uv_installer_url" primary; then
    selected=primary
  elif [ "$auto_uv" = 1 ]; then
    printf '中科大 uv 下载或安装失败，正在尝试清华 PyPI 镜像…\n' >&2
    if uv_from_wheel; then
      selected=wheel
    else
      printf '清华 uv 安装包不可用，正在尝试 uv 官方源…\n' >&2
      if ! uv_from_script "$official_installer" official; then
        printf 'uv 安装失败，请检查网络或指定 VENUS_UV_INSTALLER_URL 和 UV_DOWNLOAD_URL。\n' >&2
        exit 1
      fi
      selected=official
    fi
  else
    printf 'uv 安装失败，请检查所选下载源和网络连接。\n' >&2
    exit 1
  fi
  uv_bin="$install_dir/bin/uv"
  mv -f "$uv_stage/$selected/uv" "$uv_bin"
  if [ -f "$uv_stage/$selected/uvx" ]; then
    mv -f "$uv_stage/$selected/uvx" "$install_dir/bin/uvx"
  fi
  uv_bootstrapped=1
}
venv_dir="$install_dir/venv"
venv_python="$venv_dir/bin/python"

# Never install packages into the caller's Python, including an active Conda env.
venv_is_compatible() {
  "$venv_python" -I -c 'import os, sys
sys.exit(sys.version_info < (3, 11) or sys.prefix == sys.base_prefix or not os.path.samefile(sys.prefix, sys.argv[1]))' "$venv_dir" >/dev/null 2>&1
}

venv_has_pip() {
  "$venv_python" -I -m pip --version >/dev/null 2>&1
}

prepare_native_venv() {
  if [ -x "$venv_python" ]; then
    # Older uv-created environments usually have no pip. Bootstrap it offline.
    venv_is_compatible || return 1
    if venv_has_pip; then return 0; fi
    "$venv_python" -I -m ensurepip --upgrade && venv_has_pip
    return $?
  fi
  for candidate in python3 python3.12 python3.13 python3.11 python3.14 python3.15 python; do
    command -v "$candidate" >/dev/null 2>&1 || continue
    "$candidate" -I -c 'import sys, venv, ensurepip; sys.exit(sys.version_info < (3, 11))' >/dev/null 2>&1 || continue
    # Only clean up a partial environment if this attempt created the directory.
    mkdir "$venv_dir" || return 1
    if "$candidate" -I -m venv "$venv_dir" && venv_is_compatible && venv_has_pip; then return 0; fi
    rm -rf "$venv_dir" || return 1
  done
  return 1
}

if prepare_native_venv; then
  installer=pip
  runtime_python="$venv_python"
  printf '使用本机 Python 和独立虚拟环境 / Using local Python and venv: %s\n' "$venv_dir"
  "$runtime_python" -I --version
else
  installer=uv
  printf '未找到可用的 Python 3.11+ 和 venv/pip，使用 uv 准备 Python 3.12。\n'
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
    if ! "$uv_bin" python install 3.12; then
      if [ "$auto_python" != 1 ]; then exit 1; fi
      printf '中科大 Python 下载失败，正在尝试官方源…\n' >&2
      unset UV_PYTHON_INSTALL_MIRROR
      "$uv_bin" python install 3.12
    fi
  fi
  "$uv_bin" --version
  runtime_python=$("$uv_bin" python find --managed-python --no-python-downloads 3.12)
fi
# The extension bundles PDF.js and Office previews. System converters are opt-in.
document_status=skipped
if [ "$document_tools" != skip ]; then
  if "$runtime_python" -I "$source_dir/local-mcp/venus_mcp/document_tools.py" "$download_source" "$document_tools"; then
    document_status=ready
  elif [ "$document_tools" = required ]; then
    exit 1
  else
    document_status=incomplete
  fi
else
  printf 'Skipping document tools / 已跳过文档工具安装。\n'
fi
if [ -x "$install_dir/venv/bin/venus-mcp-service" ]; then
  "$install_dir/venv/bin/venus-mcp-service" stop --install-dir "$install_dir"
fi
if [ "$installer" = uv ]; then
  "$uv_bin" venv --python 3.12 --allow-existing "$venv_dir"
elif [ "$auto_index" = 1 ] && [ -n "${PIP_INDEX_URL:-}" ]; then
  # An explicitly configured pip mirror takes precedence over the default.
  UV_DEFAULT_INDEX=$PIP_INDEX_URL
  auto_index=0
fi
install_packages() (
  if [ "$installer" = uv ]; then
    "$uv_bin" pip install --reinstall-package venus-local-mcp --python "$venv_python" "$source_dir/local-mcp"
  else
    unset PIP_USER PIP_TARGET PIP_PREFIX
    index=${UV_DEFAULT_INDEX:-${UV_INDEX_URL:-}}
    if [ -n "$index" ]; then export PIP_INDEX_URL="$index"; fi
    "$venv_python" -I -m pip --disable-pip-version-check --require-virtualenv install --no-user "$source_dir/local-mcp"
  fi
)
if ! install_packages; then
  if [ "$auto_index" != 1 ]; then exit 1; fi
  printf '清华源安装依赖失败，正在尝试官方 PyPI…\n' >&2
  UV_DEFAULT_INDEX=https://pypi.org/simple
  install_packages
fi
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
if [ "$document_status" = incomplete ]; then
  printf '\nWarning: Document support incomplete / MCP 已启动，但部分文档工具缺失。请检查上方提示，补齐后重新运行 sh install.sh。\n' >&2
fi
