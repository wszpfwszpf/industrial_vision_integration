"""Loopback only. No hardware driver or motion control."""
import asyncio
import json
import numpy as np


def packet(data):
    return (json.dumps(data, allow_nan=False) + "\n").encode()


class VirtualRobot:
    def __init__(self):
        self.seen = set()
        self.executions = 0

    async def start(self, port):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", port)
        self.port = self.server.sockets[0].getsockname()[1]

    async def close(self):
        self.server.close()
        await self.server.wait_closed()

    async def handle(self, reader, writer):
        try:
            msg = json.loads(await asyncio.wait_for(reader.readline(), 1))
            part = msg["id"]
            matrix = np.asarray(msg["base_target_mm"], dtype=float)
            if (not isinstance(part, str) or not part or matrix.shape != (4, 4)
                    or not np.isfinite(matrix).all()
                    or not np.allclose(matrix[3], [0, 0, 0, 1])
                    or not np.allclose(matrix[:3, :3].T @ matrix[:3, :3], np.eye(3), atol=1e-6)
                    or not np.isclose(np.linalg.det(matrix[:3, :3]), 1)
                    or part in self.seen):
                raise ValueError("无效请求")
            self.seen.add(part)
            writer.write(packet([part, "ACK"]))
            await writer.drain()
            await asyncio.sleep(.025)
            self.executions += 1
            writer.write(packet([part, "DONE"]))
            await writer.drain()
        except (OSError, ValueError, KeyError, TypeError, asyncio.TimeoutError):
            pass
        finally:
            writer.close()

    async def send(self, part, matrix, simulate_loss=False):
        async def exchange():
            reader, writer = await asyncio.open_connection("127.0.0.1", self.port)
            try:
                if simulate_loss:
                    raise ConnectionError("模拟断线")
                else:
                    writer.write(packet(dict(id=part, base_target_mm=matrix)))
                await writer.drain()
                for state in ("ACK", "DONE"):
                    raw = await reader.readline()
                    if not raw or json.loads(raw) != [part, state]:
                        raise ValueError("回执缺失或编号不匹配")
            finally:
                writer.close()
        try:
            await asyncio.wait_for(exchange(), .8)
        except (OSError, ValueError, asyncio.TimeoutError) as exc:
            raise ValueError(f"E701 机器人回执异常 {exc}") from exc
