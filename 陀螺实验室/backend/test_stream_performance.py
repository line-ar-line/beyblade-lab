"""A streamed/stepped native state should be observed only once per advance."""
from pathlib import Path
import json
import unittest

from .server import Session


class SnapshotReuseTests(unittest.IsolatedAsyncioTestCase):
    class Socket:
        closed = False

        async def send_str(self, value):
            self.message = json.loads(value)
            self.closed = True

    class Engine:
        result = None

        def advance(self, seconds):
            self.duration = seconds
            return {'time': 1.25, 'stats': {'steps': 15000}}

        def snapshot(self):
            raise AssertionError('advance already created this frame snapshot')

        def close(self):
            pass

    async def test_stream_reuses_worker_snapshot(self):
        socket = self.Socket()
        session = Session(socket, Path('.'))
        session.engine = self.Engine()
        session.running = True
        await session.loop(session.generation)
        self.assertEqual(socket.message['time'], 1.25)
        self.assertEqual(socket.message['stats']['steps'], 15000)
        self.assertEqual(session.engine.duration, .25 / 30)

    async def test_single_step_reuses_worker_snapshot(self):
        socket = self.Socket()
        session = Session(socket, Path('.'))
        session.engine = self.Engine()
        await session.command({'command': 'step', 'seconds': .01})
        self.assertEqual(socket.message['time'], 1.25)
        self.assertFalse(socket.message['running'])
        self.assertEqual(session.engine.duration, .01)


if __name__ == '__main__':
    unittest.main()
