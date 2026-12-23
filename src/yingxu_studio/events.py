"""轻量级线程安全 SSE 事件总线（Live Canvas 实时联动）。

当外部 Agent 通过 MCP / CLI / HTTP API 操作 映序工坊 时，
后端广播结构化事件，已打开的桌面端 / 浏览器面板实时刷新预览与进度，无需手动 F5。
"""
from __future__ import annotations

import asyncio
import json
import threading
import time
from typing import Any, AsyncIterator


class EventBus:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._subs: list[tuple[asyncio.AbstractEventLoop, asyncio.Queue[dict[str, Any]]]] = []
        self._seq = 0

    def publish(self, event_type: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        with self._lock:
            self._seq += 1
            ev = {
                "seq": self._seq,
                "type": event_type,
                "ts": round(time.time(), 3),
                **(payload or {}),
            }
            subs = list(self._subs)
        for loop, q in subs:
            if loop.is_closed():
                continue
            try:
                loop.call_soon_threadsafe(self._try_put, q, ev)
            except RuntimeError:
                pass
        return ev

    @staticmethod
    def _try_put(q: asyncio.Queue[dict[str, Any]], ev: dict[str, Any]) -> None:
        try:
            q.put_nowait(ev)
        except asyncio.QueueFull:
            try:
                q.get_nowait()
                q.put_nowait(ev)
            except Exception:
                pass

    async def subscribe(self) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        entry = (loop, q)
        with self._lock:
            self._subs.append(entry)
        try:
            # 初始握手帧
            yield f"event: hello\ndata: {json.dumps({'ok': True, 'seq': self._seq}, ensure_ascii=False)}\n\n"
            while True:
                try:
                    ev = await asyncio.wait_for(q.get(), timeout=20.0)
                    if ev["type"] == "_desktop_exit":
                        return
                    yield f"event: {ev['type']}\ndata: {json.dumps(ev, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": ping\n\n"
        finally:
            with self._lock:
                if entry in self._subs:
                    self._subs.remove(entry)

    def subscriber_count(self) -> int:
        with self._lock:
            return len(self._subs)


BUS = EventBus()
