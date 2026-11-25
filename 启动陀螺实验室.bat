@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"

where py >nul 2>&1
if not errorlevel 1 (
  py -3.12 -c "import sys; raise SystemExit(sys.version_info.__lt__((3,12)))" >nul 2>&1
  if not errorlevel 1 goto run_py312
  py -3 -c "import sys; raise SystemExit(sys.version_info.__lt__((3,12)))" >nul 2>&1
  if not errorlevel 1 goto run_py
)
where python >nul 2>&1
if not errorlevel 1 (
  python -c "import sys; raise SystemExit(sys.version_info.__lt__((3,12)))" >nul 2>&1
  if not errorlevel 1 goto run_python
)
echo 请先安装 Python 3.12 或以上，并启用 Python Launcher 或加入 PATH。
pause
exit /b 1

:run_py312
py -3.12 "%~dp0启动实验室.py" %*
goto finished
:run_py
py -3 "%~dp0启动实验室.py" %*
goto finished
:run_python
python "%~dp0启动实验室.py" %*

:finished
set task_status=%ERRORLEVEL%
if not "%task_status%"=="0" pause
exit /b %task_status%
