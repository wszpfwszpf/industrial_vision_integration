"""Loopback only. PLC owns words 0..4, vision owns 5..12."""
import asyncio
import json

from pymodbus.client import AsyncModbusTcpClient
from pymodbus.datastore import ModbusDeviceContext, ModbusSequentialDataBlock, ModbusServerContext
from pymodbus.exceptions import ModbusException
from pymodbus.server import ModbusTcpServer

HOST = "127.0.0.1"


class JsonLink:
    writer = None

    async def start(self, port):
        self.words = [0] * 13
        self.server = await asyncio.start_server(self.handle, HOST, port)
        self.port = self.server.sockets[0].getsockname()[1]

    async def handle(self, reader, writer):
        try:
            while raw := await reader.readline():
                data = json.loads(raw)
                if not isinstance(data, list) or len(data) != 8 or not all(
                        type(v) is int and 0 <= v <= 65535 for v in data):
                    break
                self.words[5:] = data
                writer.write((json.dumps(self.words[:5]) + "\n").encode())
                await writer.drain()
        except (ValueError, OSError):
            pass
        finally:
            writer.close()

    def plc(self, request):
        self.words[:5] = request
        return self.words[5:]

    async def exchange(self, reply):
        if self.writer is None:
            self.reader, self.writer = await asyncio.open_connection(HOST, self.port)
        self.writer.write((json.dumps(reply) + "\n").encode())
        await self.writer.drain()
        raw = await self.reader.readline()
        if not raw:
            raise ConnectionError("TCP 已关闭")
        return json.loads(raw)

    def disconnect(self):
        if self.writer:
            self.writer.close()
            self.writer = None

    async def close(self):
        self.disconnect()
        self.server.close()
        await self.server.wait_closed()


class ModbusLink:
    client = None

    async def start(self, port):
        self.port = port
        self.bank = ModbusDeviceContext(hr=ModbusSequentialDataBlock(1, [0] * 13))
        self.server = ModbusTcpServer(ModbusServerContext(devices=self.bank),
                                      address=(HOST, port))
        await self.server.serve_forever(background=True)

    def plc(self, request):
        self.bank.setValues(3, 0, request)
        return self.bank.getValues(3, 5, 8)

    async def exchange(self, reply):
        try:
            if self.client is None:
                self.client = AsyncModbusTcpClient(HOST, port=self.port, timeout=.5,
                                                   retries=0, reconnect_delay=0)
                if not await self.client.connect():
                    raise ConnectionError("Modbus 连接失败")
            write = await self.client.write_registers(5, reply)
            if write.isError():
                raise ConnectionError(str(write))
            read = await self.client.read_holding_registers(0, count=5)
            if read.isError() or len(read.registers) != 5:
                raise ConnectionError(str(read))
            return read.registers
        except ModbusException as exc:
            raise ConnectionError(str(exc)) from exc

    def disconnect(self):
        if self.client:
            self.client.close()
            self.client = None

    async def close(self):
        self.disconnect()
        await self.server.shutdown()
