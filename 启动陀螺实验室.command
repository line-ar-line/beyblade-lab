#!/bin/zsh
cd -- "${0:A:h}" || exit 1

task_python=''
for task_candidate in "$PWD/.runtime-venv/bin/python" python3.12 python3.13 python3.14 python3 python; do
  if command -v "$task_candidate" >/dev/null 2>&1 && "$task_candidate" -c 'import sys; raise SystemExit(sys.version_info < (3,9))' >/dev/null 2>&1; then
    task_python="$(command -v "$task_candidate")"
    break
  fi
done

if [[ -z "$task_python" ]]; then
  print '未找到可用的 Python。请安装 Python 3.9 或以上，再重新打开本文件。'
  read -r '?按回车关闭。'
  exit 1
fi

"$task_python" "$PWD/启动实验室.py" "$@"
task_status=$?
if (( task_status != 0 )); then
  read -r '?请查看上方提示；按回车关闭。'
fi
exit "$task_status"
