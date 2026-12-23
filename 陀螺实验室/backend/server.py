"""Loopback-only HTTP health endpoint and per-WebSocket native simulation."""
from __future__ import annotations

import argparse
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import time
import threading
from urllib.parse import urlparse

from aiohttp import web, WSMsgType
import mujoco

from .engine import NativeBattle, finite_number
from .energy_audit import EnergyAuditHistory, AuditCancelled
from .spin_trials import simulate, validate_trial

PUBLIC_ROOT = Path(__file__).resolve().parents[1] / 'public'
PROTOCOL = 'spin-lab-native-v1'


def local_origin(request: web.Request) -> bool:
    origin = request.headers.get('Origin')
    if not origin:
        return True
    parsed = urlparse(origin)
    return parsed.scheme in ('http', 'https') and parsed.hostname in ('127.0.0.1', 'localhost', '::1')


def encode_json(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(',', ':'))


class Session:
    def __init__(self, ws: web.WebSocketResponse, public_root: Path):
        self.ws = ws
        self.public_root = public_root
        self.engine: NativeBattle | None = None
        self.running = False
        self.request_id = 0
        self.time_scale = .25
        self.generation = 0
        self.failed = False
        self.lock = asyncio.Lock()
        self.task: asyncio.Task | None = None
        self.audit_history = EnergyAuditHistory()
        self.audit_task: asyncio.Task | None = None
        self.audit_cancel: threading.Event | None = None
        self.audit_id: str | None = None

    @staticmethod
    async def close_engine(engine):
        if engine is None:
            return
        # Cancelling to_thread does not stop native work. The engine's own lock
        # waits for that work before removing its process-global callback route.
        closer = asyncio.create_task(asyncio.to_thread(engine.close))
        cancelled = False
        while not closer.done():
            try:
                await asyncio.shield(closer)
            except asyncio.CancelledError:
                cancelled = True
        closer.result()
        if cancelled:
            raise asyncio.CancelledError

    async def send(self, kind='frame', state=None):
        if self.engine is None or self.ws.closed:
            return
        if self.engine.result is not None:
            self.running = False
        # advance() already returns an observational snapshot from its worker.
        # Reuse it so the asyncio thread neither repeats pose/energy work nor
        # blocks command handling on that work for every streamed frame.
        if state is None:
            state = self.engine.snapshot()
        if isinstance(self.engine, NativeBattle):
            state = {**state, 'energyAudit': self.audit_history.availability(self.engine)}
        await self.ws.send_str(encode_json({'type': kind, 'requestId': self.request_id, 'running': self.running, 'timeScale': self.time_scale, **state}))

    async def error(self, message: str, request_id=None):
        if not self.ws.closed:
            await self.ws.send_str(encode_json({'type': 'error', 'requestId': self.request_id if request_id is None else request_id, 'message': message}))

    async def command(self, message: dict):
        command = message.get('command')
        if command == 'energy-audit':
            audit_id = message.get('auditId')
            try:
                if not isinstance(audit_id, str) or not 1 <= len(audit_id) <= 120:
                    raise ValueError('auditId 必须是 1–120 字符的字符串。')
                if self.running:
                    raise ValueError('请先暂停模拟，再分析原局碰撞窗口。')
                if self.engine is None:
                    raise ValueError('当前没有可以分析的物理会话。')
                accuracy = message.get('accuracy', 'converged')
                if accuracy not in ('quick', 'converged'):
                    raise ValueError('accuracy 必须为 quick 或 converged。')
                await self.cancel_audit()
                self.audit_cancel = threading.Event()
                self.audit_id = audit_id
                self.audit_task = asyncio.create_task(self.run_audit(dict(message), self.engine, self.audit_history,
                    self.request_id, self.generation, self.audit_cancel))
            except Exception as error:
                if not self.ws.closed:
                    await self.ws.send_str(encode_json({'type': 'energy-audit-error', 'requestId': self.request_id, 'auditId': audit_id, 'message': str(error)}))
            return
        if command == 'energy-audit-cancel':
            if message.get('auditId') == self.audit_id:
                await self.cancel_audit()
            return
        if command == 'reset':
            request_id = message.get('requestId')
            if not isinstance(request_id, int) or isinstance(request_id, bool):
                raise ValueError('reset.requestId 必须是整数。')
            await self.cancel_audit()
            self.generation += 1
            generation = self.generation
            self.running = False
            self.request_id = request_id
            self.time_scale = finite_number(message.get('timeScale'), .25, .01, 2)
            # Cancel delivery of the old run before building another independent
            # model. An already executing native chunk owns only its old engine.
            if self.task:
                self.task.cancel()
                with suppress(asyncio.CancelledError):
                    await self.task
                self.task = None
            old_engine, self.engine = self.engine, None
            await self.close_engine(old_engine)
            building = asyncio.create_task(asyncio.to_thread(NativeBattle.from_payload, message, self.public_root))
            try:
                engine = await asyncio.shield(building)
            except asyncio.CancelledError:
                # Retain ownership of a constructor still running in a thread.
                while not building.done():
                    with suppress(asyncio.CancelledError):
                        await asyncio.shield(building)
                if not building.cancelled() and building.exception() is None:
                    await self.close_engine(building.result())
                raise
            if generation != self.generation or self.ws.closed:
                await self.close_engine(engine)
                return
            async with self.lock:
                self.engine = engine
                self.audit_history = EnergyAuditHistory()
                self.failed = False
                await self.send('ready')
            self.task = asyncio.create_task(self.loop(generation))
            return
        if self.engine is None:
            raise ValueError('请先 reset 加载装配；当前没有三维物理会话。')
        if command == 'start':
            await self.cancel_audit()
            if self.failed:
                raise ValueError('上一次三维求解已失败，请重置装配后重新启动。')
            if self.engine.result is not None:
                raise ValueError('对战已经结束，请重置后开始新一轮。')
            self.running = True
        elif command in ('pause', 'stop'):
            self.running = False
        elif command in ('speed', 'config'):
            self.time_scale = finite_number(message.get('value', message.get('timeScale')), .25, .01, 2)
        elif command == 'step':
            await self.cancel_audit()
            if self.running:
                raise ValueError('单步推进前请先暂停。')
            if self.engine.result is not None:
                raise ValueError('对战已经结束，请重置后开始新一轮。')
            duration = finite_number(message.get('seconds'), 1 / 60, 0, .1)
            async with self.lock:
                try:
                    state = await asyncio.to_thread(self.advance_with_history, duration)
                except Exception:
                    self.failed = True
                    self.running = False
                    raise
                await self.send(state=state)
            return
        else:
            raise ValueError(f'未知命令：{command}')
        async with self.lock:
            await self.send()

    async def loop(self, generation: int):
        try:
            while not self.ws.closed and generation == self.generation:
                start = time.perf_counter()
                if self.running and self.engine:
                    async with self.lock:
                        state = await asyncio.to_thread(self.advance_with_history, self.time_scale / 30)
                        if generation == self.generation and not self.ws.closed:
                            await self.send(state=state)
                await asyncio.sleep(max(.001, 1 / 30 - (time.perf_counter() - start)))
        except asyncio.CancelledError:
            raise
        except Exception as error:
            self.running = False
            self.failed = True
            await self.error(f'本机三维模拟已停止：{error}')

    def advance_with_history(self, duration):
        if isinstance(self.engine, NativeBattle):
            return self.audit_history.advance(self.engine, duration)
        return self.engine.advance(duration)

    async def cancel_audit(self):
        task = self.audit_task
        if self.audit_cancel is not None:
            self.audit_cancel.set()
        if task is not None and task is not asyncio.current_task():
            cancelled = False
            while not task.done():
                try:
                    await asyncio.shield(task)
                except asyncio.CancelledError:
                    cancelled = True
            task.result()
            if cancelled:
                raise asyncio.CancelledError

    async def run_audit(self, message, engine, history, request_id, generation, cancel):
        audit_id = message['auditId']
        event_loop = asyncio.get_running_loop()

        async def emit_progress(value):
            if not self.ws.closed and generation == self.generation and not cancel.is_set():
                try:
                    await self.ws.send_str(encode_json({'type': 'energy-audit-progress', 'requestId': request_id,
                        'auditId': audit_id, 'progress': value}))
                except (ConnectionError, RuntimeError):
                    cancel.set()

        def progress(value):
            if not cancel.is_set():
                try:
                    event_loop.call_soon_threadsafe(lambda: asyncio.create_task(emit_progress(value)))
                except RuntimeError:
                    cancel.set()

        try:
            args = (engine, message.get('bodyIndex'), message.get('eventTimeSec'), message.get('beforeMs', 20), message.get('afterMs', 80))
            if message.get('accuracy', 'converged') == 'quick':
                worker = asyncio.create_task(asyncio.to_thread(history.analyze, *args))
            else:
                worker = asyncio.create_task(asyncio.to_thread(history.analyze_converged, *args, message.get('maxRefinement', 64),
                    message.get('budgetSeconds', 120), cancel, progress))
            try:
                report = await asyncio.shield(worker)
            except asyncio.CancelledError:
                cancel.set()
                while not worker.done():
                    with suppress(asyncio.CancelledError):
                        await asyncio.shield(worker)
                with suppress(Exception):
                    worker.result()
                raise
            if cancel.is_set():
                raise AuditCancelled('碰撞能量分析已取消，原局状态保持不变。')
            if not self.ws.closed and generation == self.generation:
                await self.ws.send_str(encode_json({'type': 'energy-audit', 'requestId': request_id, 'auditId': audit_id, 'report': report}))
        except Exception as error:
            if not self.ws.closed and generation == self.generation:
                await self.ws.send_str(encode_json({'type': 'energy-audit-error', 'requestId': request_id,
                    'auditId': audit_id, 'message': str(error), 'cancelled': isinstance(error, AuditCancelled)}))
        finally:
            if self.audit_cancel is cancel:
                self.audit_task = None; self.audit_cancel = None; self.audit_id = None

    async def close(self):
        self.running = False
        await self.cancel_audit()
        self.generation += 1
        if self.task:
            self.task.cancel()
            with suppress(asyncio.CancelledError):
                await self.task
        old_engine, self.engine = self.engine, None
        await self.close_engine(old_engine)


def create_app(public_root=PUBLIC_ROOT) -> web.Application:
    app = web.Application(client_max_size=128 * 1024 * 1024)
    started = time.perf_counter()
    trial_slot = asyncio.Semaphore(1)

    def local_headers(request):
        if not local_origin(request):
            raise web.HTTPForbidden(text='Only loopback browser origins may access this local engine.')
        headers = {}
        if request.headers.get('Origin'):
            headers['Access-Control-Allow-Origin'] = request.headers['Origin']
            headers['Vary'] = 'Origin'
        return headers

    async def spin_trial(request):
        headers = local_headers(request)
        body, tip = request.query.get('body', ''), request.query.get('tip', '')
        speed = request.query.get('rpm', '')
        rpm = int(speed) if speed.isdecimal() and len(speed) <= 5 else 0
        try:
            validate_trial(body, tip, rpm)
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error), headers=headers) from error
        response = web.StreamResponse(headers={**headers, 'Cache-Control': 'no-store',
                                               'Content-Type': 'application/x-ndjson; charset=utf-8'})
        await response.prepare(request)
        async with trial_slot:
            packets = simulate(Path(public_root), body, tip, rpm)
            try:
                while request.transport is not None and not request.transport.is_closing():
                    packet = await asyncio.to_thread(next, packets, None)
                    if packet is None:
                        break
                    await response.write((encode_json(packet) + '\n').encode())
            except ConnectionError:
                pass  # Closing the page or stopping a run also stops native work.
            except Exception as error:
                await response.write((encode_json({'type': 'error', 'message': str(error)}) + '\n').encode())
            finally:
                if not packets.gi_running:
                    packets.close()
        return response

    async def health(request):
        headers = local_headers(request)
        return web.json_response({'ok': True, 'native': True, 'engine': 'MuJoCo', 'version': mujoco.__version__, 'protocol': PROTOCOL, 'host': '127.0.0.1', 'port': 5187, 'uptimeSeconds': time.perf_counter() - started,'capabilities':{'collisionMethods':['convex','coacd','cad-loft'],'precisionPresets':['preview','study'],'integrators':['implicitfast','RK4'],'multiCCD':[False,True],'nativeCCD':[True,False],'diagnosticsLevels':['none','contacts','full'],'requiresCadProfileFor':['cad-loft'],'massOverridesByPartId':True,'assemblyAirDragOverrides':True,'internalRingContactFilter':True,'energyAudit':True}}, headers=headers)

    async def socket(request):
        if not local_origin(request):
            raise web.HTTPForbidden(text='Only loopback browser origins may open this local simulation.')
        ws = web.WebSocketResponse(heartbeat=20, max_msg_size=128 * 1024 * 1024)
        await ws.prepare(request)
        session = Session(ws, Path(public_root))
        try:
            async for message in ws:
                if message.type == WSMsgType.TEXT:
                    payload = None
                    try:
                        payload = json.loads(message.data)
                        if not isinstance(payload, dict):
                            raise ValueError('WebSocket 命令必须是 JSON 对象。')
                        await session.command(payload)
                    except Exception as error:
                        await session.error(str(error), payload.get('requestId') if isinstance(payload, dict) else None)
                elif message.type == WSMsgType.ERROR:
                    break
        finally:
            await session.close()
        return ws

    app.router.add_get('/health', health)
    app.router.add_post('/spin-trial', spin_trial)
    app.router.add_get('/ws', socket)
    return app


def main():
    parser = argparse.ArgumentParser(description='陀螺实验室 MuJoCo 本机三维物理服务')
    parser.add_argument('--port', type=int, default=5187)
    parser.add_argument('--public-root', type=Path, default=PUBLIC_ROOT)
    args = parser.parse_args()
    web.run_app(create_app(args.public_root), host='127.0.0.1', port=args.port, print=lambda message: print(f'[native physics] {message}', flush=True))


if __name__ == '__main__':
    main()
