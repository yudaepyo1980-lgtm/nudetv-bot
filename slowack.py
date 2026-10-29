"""버튼을 눌렀을 때 화면 만들기가 느리면 팝업으로 안내한다."""
import asyncio

SLOW_TOAST = "⏳ 화면이 넘어가고 있어요. 잠시만 기다려 주세요…"


class slow_ack:
    """버튼 응답 확인(answer)을 한 번만 보낸다. 화면 만들기가 1초 넘게 걸리면 팝업 안내를 대신 띄운다."""

    def __init__(self, q, delay=1.0):
        self.q, self.delay, self.sent, self.task = q, delay, False, None

    async def _later(self):
        await asyncio.sleep(self.delay)
        self.sent = True
        try:
            await self.q.answer(SLOW_TOAST)
        except Exception:
            pass

    async def __aenter__(self):
        self.task = asyncio.create_task(self._later())
        return self

    async def __aexit__(self, *exc):
        if self.sent:
            await asyncio.gather(self.task, return_exceptions=True)
            return False
        self.task.cancel()
        try:
            await self.q.answer()
        except Exception:
            pass
        return False
