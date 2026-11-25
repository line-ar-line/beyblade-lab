#!/bin/zsh
set -eu
cd "${0:A:h}"

task_runtime="$HOME/.cache/codex-runtimes/codex-primary-runtime/dependencies"
if command -v node >/dev/null 2>&1; then
  task_node="$(command -v node)"
elif [[ -x "$task_runtime/node/bin/node" ]]; then
  task_node="$task_runtime/node/bin/node"
else
  print '请先安装 Node.js 22 或以上，再重新打开此启动文件。'
  read -r '?按回车关闭。'
  exit 1
fi
export PATH="${task_node:h}:$PATH"

if [[ ! -f node_modules/vite/bin/vite.js ]]; then
  print '首次启动，正在安装网页程序依赖…'
  if command -v npm >/dev/null 2>&1; then
    npm install
  elif [[ -x "$task_runtime/bin/fallback/pnpm" ]]; then
    "$task_runtime/bin/fallback/pnpm" install --frozen-lockfile
  else
    print '未找到 npm/pnpm，请安装完整 Node.js 后重试。'
    read -r '?按回车关闭。'
    exit 1
  fi
fi

task_backend_pid=''
task_web_pid=''
task_cleanup() {
  [[ -z "$task_backend_pid" ]] || kill "$task_backend_pid" 2>/dev/null || true
  [[ -z "$task_web_pid" ]] || kill "$task_web_pid" 2>/dev/null || true
}
trap task_cleanup EXIT INT TERM

if ! curl --silent --fail --max-time 1 http://127.0.0.1:5187/health >/dev/null 2>&1; then
  if [[ -x "${PWD:h:h}/.cad-venv/bin/python" ]]; then
    task_python="${PWD:h:h}/.cad-venv/bin/python"
  elif [[ -x .physics-venv/bin/python ]]; then
    task_python="$PWD/.physics-venv/bin/python"
  else
    print '首次启动，正在建立本机物理引擎环境…'
    if command -v uv >/dev/null 2>&1; then
      uv venv --python 3.12 .physics-venv
    elif command -v python3 >/dev/null 2>&1; then
      python3 -m venv .physics-venv
    else
      print '请先安装 Python 3.12 或 uv，再重新启动。'
      read -r '?按回车关闭。'
      exit 1
    fi
    task_python="$PWD/.physics-venv/bin/python"
  fi
  if ! "$task_python" -c 'import mujoco, aiohttp, numpy' >/dev/null 2>&1; then
    print '正在安装 MuJoCo 本机刚体引擎…'
    if command -v uv >/dev/null 2>&1; then
      uv pip install --python "$task_python" -r requirements-native.txt
    else
      "$task_python" -m pip install -r requirements-native.txt
    fi
  fi
  "$task_python" -m backend &
  task_backend_pid=$!
  for task_attempt in {1..80}; do
    curl --silent --fail --max-time 1 http://127.0.0.1:5187/health >/dev/null 2>&1 && break
    kill -0 "$task_backend_pid" 2>/dev/null || { print '本机物理引擎启动失败。'; exit 1; }
    sleep 0.25
  done
fi

task_url='http://127.0.0.1:5186'
if ! curl --silent --fail --max-time 1 "$task_url/catalog.json" >/dev/null 2>&1; then
  "$task_node" scripts/copy-occt.mjs
  "$task_node" node_modules/vite/bin/vite.js --host 127.0.0.1 --port 5186 --strictPort &
  task_web_pid=$!
  for task_attempt in {1..80}; do
    curl --silent --fail --max-time 1 "$task_url/catalog.json" >/dev/null 2>&1 && break
    kill -0 "$task_web_pid" 2>/dev/null || { print '网页服务启动失败。'; exit 1; }
    sleep 0.25
  done
fi
curl --silent --fail --max-time 2 http://127.0.0.1:5187/health >/dev/null
curl --silent --fail --max-time 2 "$task_url/catalog.json" >/dev/null
open "$task_url"
if [[ -n "$task_backend_pid" || -n "$task_web_pid" ]]; then
  print '陀螺实验室已启动：网页 5186 / 本机三维物理 5187。'
  print '关闭此终端窗口将停止本窗口启动的服务。'
  while true; do
    [[ -z "$task_backend_pid" ]] || kill -0 "$task_backend_pid" 2>/dev/null || exit 1
    [[ -z "$task_web_pid" ]] || kill -0 "$task_web_pid" 2>/dev/null || exit 1
    sleep 1
  done
fi
