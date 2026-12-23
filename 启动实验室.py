#!/usr/bin/env python3
"""Standalone SPIN LAB launcher. Python 3.9+ preview, 3.12+ physics.

Examples:
  python3 启动实验室.py --preview-only
  python3 启动实验室.py --setup
  python3 启动实验室.py --no-browser --port 5188
  python3 启动实验室.py --self-test
"""
from __future__ import annotations

import argparse
import functools
from http.client import HTTPConnection, HTTPException
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shlex
import socket
import subprocess
import sys
import tempfile
import threading
import time
import webbrowser


ROOT = Path(__file__).resolve().parent
APP = ROOT / "陀螺实验室"
DIST = APP / "dist"
ENVIRONMENT = ROOT / ".runtime-venv"
BACKEND_PORT = 5187
PROTOCOL = "spin-lab-native-v1"

# Run in the candidate interpreter: do not import native packages in the launcher.
# These numeric comparisons cover every requirement in requirements-native.txt.
RUNTIME_PROBE = r'''
import importlib, importlib.metadata, json, pathlib, re, sys
errors = []
if sys.version_info < (3, 12):
    errors.append("需要 Python 3.12 或以上")
for line in pathlib.Path(sys.argv[1]).read_text(encoding="utf-8").splitlines():
    line = line.split("#", 1)[0].strip()
    if not line:
        continue
    match = re.fullmatch(r"([A-Za-z0-9_.-]+)\s*([<>=!0-9., ]*)", line)
    if not match:
        errors.append("无法检查依赖条目：" + line)
        continue
    name, conditions = match.groups()
    try:
        importlib.import_module(name.replace("-", "_"))
        installed = importlib.metadata.version(name)
        numeric = re.fullmatch(r"\d+(?:\.\d+)*", installed)
        if not numeric:
            raise ValueError("请使用 requirements 中的稳定版本，当前为 " + installed)
        def key(version):
            values = tuple(int(v) for v in version.split("."))
            return values + (0,) * max(0, 8 - len(values))
        actual = key(installed)
        for condition in filter(None, conditions.replace(" ", "").split(",")):
            op, expected = re.fullmatch(r"(==|!=|>=|<=|>|<)([0-9.]+)", condition).groups()
            target = key(expected)
            valid = {"==": actual == target, "!=": actual != target,
                     ">=": actual >= target, "<=": actual <= target,
                     ">": actual > target, "<": actual < target}[op]
            if not valid:
                errors.append(f"{name} 当前 {installed}，需要 {conditions}")
                break
    except Exception as exc:
        errors.append(f"{name}: {exc}")
print(json.dumps({"ok": not errors, "errors": errors}, ensure_ascii=False))
'''


class LauncherError(Exception):
    pass


class OwnedProcesses:
    """Only Popen objects created by this launcher may be stopped."""

    def __init__(self):
        self.children: list[subprocess.Popen] = []

    def start(self, command, **kwargs):
        child = subprocess.Popen(command, **kwargs)
        self.children.append(child)
        return child

    def close(self):
        for child in reversed(self.children):
            if child.poll() is not None:
                continue
            try:
                child.terminate()
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait(timeout=5)
            except OSError:
                pass


class StaticHandler(SimpleHTTPRequestHandler):
    extensions_map = {
        **SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript",
        ".mjs": "text/javascript",
        ".wasm": "application/wasm",
        ".json": "application/json",
        ".step": "application/octet-stream",
        ".stp": "application/octet-stream",
    }

    def log_message(self, format, *args):
        pass

    def end_headers(self):
        self.send_header("Cache-Control", "no-cache")
        super().end_headers()

    def list_directory(self, path):
        self.send_error(404, "Directory listing is disabled")
        return None

    def send_head(self):
        target = Path(self.translate_path(self.path)).resolve()
        if not target.is_relative_to(Path(self.directory).resolve()):
            self.send_error(403, "Outside document root")
            return None
        return super().send_head()


class StaticServer(ThreadingHTTPServer):
    daemon_threads = True
    # Windows SO_REUSEADDR permits a second process to bind an occupied port.
    # Keep ordinary quick restarts on POSIX, and require exclusive ownership on
    # Windows so the browser can never be served by two competing laboratories.
    allow_reuse_address = os.name != "nt"

    def server_bind(self):
        if os.name == "nt":
            self.socket.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        super().server_bind()


def static_server(directory: Path, port: int):
    handler = functools.partial(StaticHandler, directory=str(directory))
    return StaticServer(("127.0.0.1", port), handler)


def environment_python():
    return ENVIRONMENT / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def command_text(*arguments):
    values = [str(value) for value in arguments]
    return subprocess.list2cmdline(values) if os.name == "nt" else shlex.join(values)


def setup_command():
    return command_text(sys.executable, ROOT / "启动实验室.py", "--setup")


def probe_runtime(interpreter: Path):
    try:
        result = subprocess.run(
            [str(interpreter), "-c", RUNTIME_PROBE, str(APP / "requirements-native.txt")],
            capture_output=True, text=True, encoding="utf-8", errors="replace",
            timeout=30, env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONDONTWRITEBYTECODE": "1"},
        )
        if result.returncode:
            return ["依赖检查失败：" + (result.stderr.strip() or str(result.returncode))[-1000:]]
        report = json.loads(result.stdout.strip().splitlines()[-1])
        return report["errors"]
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as exc:
        return [f"无法检查 Python 环境：{exc}"]


def find_runtime():
    candidates = [environment_python(), Path(sys.executable)]
    checked = set()
    failures = []
    for interpreter in candidates:
        # Preserve the venv executable path: resolving its symlink loses the venv.
        identity = os.path.normcase(os.path.abspath(interpreter))
        if identity in checked or not interpreter.is_file():
            continue
        checked.add(identity)
        errors = probe_runtime(interpreter)
        if not errors:
            return interpreter, []
        failures.append((interpreter, errors))
    return None, failures


def ensure_files():
    if not (DIST / "index.html").is_file() and (APP / "package.json").is_file():
        change_directory = command_text("cd", "/d", APP) if os.name == "nt" else command_text("cd", APP)
        preview_command = command_text(sys.executable, ROOT / "启动实验室.py", "--preview-only")
        raise LauncherError(
            "检测到源码目录，尚未构建网页：陀螺实验室/dist/index.html。\n"
            "请先安装 Node.js 22.13 或以上与 pnpm，再在终端执行：\n"
            f"  {change_directory}\n"
            "  pnpm install --frozen-lockfile\n"
            "  pnpm build\n"
            "构建完成后，运行以下命令启动预览：\n"
            f"  {preview_command}\n"
            "需要战斗模拟时先执行根启动器的 --setup，再不带 --preview-only 启动。\n"
            "也可从 GitHub Releases 下载已构建的独立 ZIP，预览无需 Node.js。"
        )
    required = [DIST / name for name in (
        "index.html", "catalog.json", "step-worker.js", "data/spin-4800.json",
        "vendor/occt-import-js.js", "vendor/occt-import-js.wasm",
    )]
    missing = [str(path.relative_to(ROOT)) for path in required if not path.is_file()]
    if missing:
        raise LauncherError("程序包缺少文件，请完整解压ZIP：\n  " + "\n  ".join(missing))
    try:
        catalog = json.loads((DIST / "catalog.json").read_text(encoding="utf-8"))
        parts = catalog["parts"]
        if not {"body", "ring", "cap", "tip", "lock", "weight"}.issubset({p["role"] for p in parts}):
            raise ValueError("零件目录缺少装配所需的配件类型")
        for part in parts:
            for key in ("meshUrl", "stepUrl", "previewUrl"):
                if not part.get(key):
                    continue
                asset = (DIST / part[key].lstrip("/")).resolve()
                if not asset.is_relative_to(DIST.resolve()) or not asset.is_file():
                    raise ValueError(f"{part['id']} 的 {key} 文件缺失")
    except (KeyError, TypeError, ValueError) as exc:
        raise LauncherError(f"程序包零件目录不完整：{exc}") from exc


def port_occupied(port: int):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as connection:
        connection.settimeout(.5)
        return connection.connect_ex(("127.0.0.1", port)) == 0


def install_runtime(owned: OwnedProcesses):
    requirements = APP / "requirements-native.txt"
    if not requirements.is_file():
        raise LauncherError(f"缺少依赖清单：{requirements}")
    print(f"将依赖安装到包内环境：{ENVIRONMENT}")
    print("此操作会访问软件包下载源；不会安装或修改系统 Python 软件包。", flush=True)
    interpreter = environment_python()
    if not interpreter.is_file():
        child = owned.start([sys.executable, "-m", "venv", str(ENVIRONMENT)])
        if child.wait():
            raise LauncherError("建立虚拟环境失败，请使用包含 venv/ensurepip 的 Python 3.12 或以上版本。")
    child = owned.start([
        str(interpreter), "-c", "import sys; raise SystemExit(sys.version_info < (3, 12))",
    ])
    if child.wait():
        raise LauncherError("包内.runtime-venv需要Python 3.12或以上。请移走旧环境后重新执行 --setup。")
    child = owned.start([
        str(interpreter), "-m", "pip", "install", "--disable-pip-version-check",
        "-r", str(requirements),
    ])
    if child.wait():
        raise LauncherError("依赖安装未完成。检查上方下载信息后，可重新执行同一条 --setup 命令。")
    errors = probe_runtime(interpreter)
    if errors:
        raise LauncherError("依赖环境检查未通过：\n  " + "\n  ".join(errors))
    print("战斗依赖已准备好。重新运行启动器即可进入完整模式；本次安装操作结束。")


def wait_backend(child):
    deadline = time.monotonic() + 20
    last_error = "尚未返回健康状态"
    while time.monotonic() < deadline:
        if child.poll() is not None:
            raise LauncherError(f"物理后端启动失败，退出代码 {child.returncode}。请查看上方后端输出。")
        connection = HTTPConnection("127.0.0.1", BACKEND_PORT, timeout=.5)
        try:
            # Direct loopback HTTP avoids inheriting an unrelated system proxy.
            connection.request("GET", "/health")
            response = connection.getresponse()
            report = json.loads(response.read())
            if report.get("ok") is True and report.get("protocol") == PROTOCOL:
                return
            last_error = "5187端口返回了不同的服务"
        except (HTTPException, OSError, ValueError) as exc:
            last_error = str(exc)
        finally:
            connection.close()
        time.sleep(.1)
    raise LauncherError(f"物理后端未及时就绪：{last_error}")


def launch(args, owned: OwnedProcesses):
    ensure_files()
    interpreter = None
    if not args.preview_only:
        if port_occupied(BACKEND_PORT):
            raise LauncherError(
                "物理端口5187已被其他服务占用。启动器不会停止或复用已有服务。\n"
                "请先自行关闭占用该端口的服务，再启动完整模式；也可使用 --preview-only 只启动网页。"
            )
        if not (APP / "backend" / "__main__.py").is_file():
            raise LauncherError("缺少陀螺实验室/backend源码，可使用 --preview-only 预览。")
        interpreter, failures = find_runtime()
        if interpreter is None:
            print("尚未找到完整战斗依赖，本次继续启动零件预览与装配。")
            for candidate, errors in failures:
                print(f"  环境 {candidate}：\n    " + "\n    ".join(errors))
            print("需要战斗模拟时，先明确执行以下安装命令，再重新启动：")
            print("  " + setup_command(), flush=True)
    try:
        server = static_server(DIST, args.port)
    except OSError as exc:
        raise LauncherError(
            f"无法使用网页端口{args.port}：{exc}\n"
            "启动器不会结束已有服务。可通过 --port 5188 指定其他网页端口。"
        ) from exc
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .2}, daemon=True)
    thread.start()
    backend = None
    try:
        if interpreter is not None:
            print("正在启动包内原生物理服务…", flush=True)
            backend = owned.start(
                [str(interpreter), "-m", "backend", "--port", str(BACKEND_PORT), "--public-root", str(DIST)],
                cwd=APP, env={**os.environ, "PYTHONUNBUFFERED": "1", "PYTHONIOENCODING": "utf-8"},
            )
            wait_backend(backend)
        url = f"http://127.0.0.1:{args.port}/"
        print(f"\n陀螺实验室：{url}")
        print("完整模式已启动，支持预览、装配、自转测试和战斗模拟。" if backend else "预览模式已启动，支持零件预览、组合装配和自转测试预计算回放。")
        print("按 Ctrl-C 退出；只会停止本启动器创建的服务。", flush=True)
        if not args.no_browser:
            try:
                opened = webbrowser.open(url)
            except (webbrowser.Error, OSError):
                opened = False
            if not opened:
                print("请复制上方网址到浏览器打开。", flush=True)
        while True:
            if backend is not None and backend.poll() is not None:
                raise LauncherError(f"物理后端已退出，代码 {backend.returncode}。请查看控制台信息后重新启动。")
            time.sleep(.25)
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def self_test():
    """No dependencies, internet or fixed ports; write only below this script."""
    with tempfile.TemporaryDirectory(prefix=".launcher-self-test-", dir=ROOT) as temporary:
        folder = Path(temporary)
        (folder / "index.html").write_text("<title>SPIN LAB SELF TEST</title>", encoding="utf-8")
        (folder / "catalog.json").write_text('{"parts":[]}', encoding="utf-8")
        (folder / "parser.wasm").write_bytes(b"\0asm\x01\0\0\0")
        (folder / "app.js").write_text("export const ok = true;", encoding="utf-8")
        server = static_server(folder, 0)
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .05}, daemon=True)
        thread.start()
        port = server.server_port
        try:
            checks = [("/", 200, "text/html"), ("/catalog.json", 200, "application/json"),
                      ("/parser.wasm", 200, "application/wasm"), ("/app.js", 200, "text/javascript"),
                      ("/missing.json", 404, "text/html"), ("/a-route-that-does-not-exist", 404, "text/html")]
            for path, expected_status, expected_type in checks:
                connection = HTTPConnection("127.0.0.1", port, timeout=2)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    payload = response.read()
                    if response.status != expected_status or not response.getheader("Content-Type", "").startswith(expected_type):
                        raise LauncherError(f"静态自测失败：{path} → {response.status}, {response.getheader('Content-Type')}")
                    if path == "/" and b"SPIN LAB SELF TEST" not in payload:
                        raise LauncherError("静态自测返回了错误的文档根")
                finally:
                    connection.close()
            if not port_occupied(port):
                raise LauncherError("端口占用检测自测失败")
            try:
                duplicate = static_server(folder, port)
            except OSError:
                pass
            else:
                duplicate.server_close()
                raise LauncherError("重复监听端口时没有报错")
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=2)
    owned = OwnedProcesses()
    try:
        child = owned.start([sys.executable, "-c", "import time; time.sleep(30)"])
    finally:
        owned.close()
    if child.poll() is None:
        raise LauncherError("己方子进程清理自测失败")
    print("自测通过：静态资源/MIME/404、端口占用检测、己方子进程清理。未使用5186/5187或访问互联网。")


def main():
    parser = argparse.ArgumentParser(description="陀螺实验室独立启动器；默认不联网安装任何依赖。")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--setup", action="store_true", help="明确创建包内.runtime-venv并联网安装战斗依赖；完成后退出")
    mode.add_argument("--preview-only", action="store_true", help="只启动静态预览与装配，不启动或检查物理后端")
    mode.add_argument("--self-test", action="store_true", help="仅用标准库检查启动器，不使用5186/5187端口")
    parser.add_argument("--no-browser", action="store_true", help="不自动打开浏览器")
    parser.add_argument("--port", type=int, default=5186, help="网页端口，默认5186；物理后端固定5187")
    args = parser.parse_args()
    if sys.version_info < (3, 9):
        parser.exit(1, "预览需要 Python 3.9 或以上。\n")
    if sys.version_info < (3, 12) and args.setup:
        parser.exit(1, "安装物理后端需要 Python 3.12 或以上。\n")
    if sys.version_info < (3, 12) and not args.self_test and not args.preview_only and not environment_python().is_file():
        print("当前使用预览模式。实时模拟请用 Python 3.12 或以上运行 启动实验室.py --setup。")
        args.preview_only = True
    if not 1 <= args.port <= 65535 or args.port == BACKEND_PORT:
        parser.error("网页端口必须在1–65535之间，且不能使用物理服务保留的5187。")
    owned = OwnedProcesses()
    try:
        if args.self_test:
            self_test()
        elif args.setup:
            install_runtime(owned)
        else:
            launch(args, owned)
        return 0
    except KeyboardInterrupt:
        print("\n已关闭本启动器创建的服务。", flush=True)
        return 0
    except (LauncherError, OSError) as exc:
        print(f"\n启动器提示：{exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        owned.close()


if __name__ == "__main__":
    raise SystemExit(main())
