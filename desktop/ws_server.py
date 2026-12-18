from __future__ import annotations

import asyncio
import json
import threading
from typing import Any, Callable, Dict, Optional, Set

try:
    import websockets
except ImportError:
    websockets = None


class LocalWebSocketBridge:
    """Runs a local WebSocket server (127.0.0.1) for communicating with the browser extension."""

    def __init__(
        self,
        host: str = "127.0.0.1",
        port: int = 17420,
        on_client_message: Optional[Callable[[Dict[str, Any]], None]] = None,
        on_connection_change: Optional[Callable[[int], None]] = None,
    ) -> None:
        self.host = host
        self.port = port
        self.on_client_message = on_client_message
        self.on_connection_change = on_connection_change

        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._clients: Set[Any] = set()
        self._stop_event: Optional[asyncio.Event] = None
        self._started = threading.Event()

    @property
    def client_count(self) -> int:
        return len(self._clients)

    def start(self) -> bool:
        if websockets is None:
            return False
        if self._thread is not None and self._thread.is_alive():
            return True
        self._started.clear()
        self._thread = threading.Thread(target=self._run_loop, name="ws-bridge", daemon=True)
        self._thread.start()
        self._started.wait(timeout=3.0)
        return True

    def stop(self) -> None:
        if self._loop is not None and self._stop_event is not None:
            self._loop.call_soon_threadsafe(self._stop_event.set)
        if self._thread is not None:
            self._thread.join(timeout=2.0)
            self._thread = None

    def broadcast(self, payload: Dict[str, Any]) -> None:
        """Thread-safe broadcast of a JSON payload to all connected browser tabs."""
        if self._loop is None or not self._clients:
            return
        message = json.dumps(payload, ensure_ascii=False)
        asyncio.run_coroutine_threadsafe(self._send_all(message), self._loop)

    async def _send_all(self, message: str) -> None:
        if not self._clients:
            return
        dead = []
        for ws in list(self._clients):
            try:
                await ws.send(message)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self._clients.discard(ws)
        if dead and self.on_connection_change:
            self.on_connection_change(len(self._clients))

    async def _handler(self, websocket) -> None:
        self._clients.add(websocket)
        if self.on_connection_change:
            self.on_connection_change(len(self._clients))

        try:
            await websocket.send(
                json.dumps({"type": "hello", "server": "teyvat_chest_tracker", "version": "1.0.0"})
            )
            async for raw in websocket:
                try:
                    data = json.loads(raw)
                except json.JSONDecodeError:
                    continue
                if isinstance(data, dict) and self.on_client_message:
                    self.on_client_message(data)
        except Exception:
            pass
        finally:
            self._clients.discard(websocket)
            if self.on_connection_change:
                self.on_connection_change(len(self._clients))

    def _run_loop(self) -> None:
        self._loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self._loop)
        self._stop_event = asyncio.Event()
        try:
            self._loop.run_until_complete(self._serve())
        finally:
            self._loop.close()
            self._loop = None

    async def _serve(self) -> None:
        async with websockets.serve(self._handler, self.host, self.port):
            self._started.set()
            assert self._stop_event is not None
            await self._stop_event.wait()
