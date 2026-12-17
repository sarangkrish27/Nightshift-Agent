import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from app.routing import Inbox, IST
from app.telegram_client import uses_original_solver

BODY = """Moonlight puzzle for your agent. What is 15 plus 27?
Deadline: 17 Dec, 06:00 am IST
/answer moon-123 INTEGER"""
NOW = datetime(2026, 12, 17, 5, tzinfo=IST)


class RoutingTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "test.db"
        self.box = Inbox(self.path, live=True)
        self.addCleanup(self.box.db.close)
        self.event = SimpleNamespace(chat_id=100, id=20, raw_text=BODY, reply=AsyncMock(),
                                     message=SimpleNamespace(date=NOW, fwd_from=None))
        current = SimpleNamespace(out=False, sender_id=100, raw_text=BODY)
        self.client = SimpleNamespace(get_messages=AsyncMock(return_value=current))
        for item in [patch.dict("os.environ", ADAPTIVE_CLASSIFY="1"),
                     patch("app.routing.time.time", return_value=NOW.timestamp()),
                     patch("app.routing.assess", return_value={"kind":"task","format":"integer"}),
                     patch("app.routing.solve", return_value="/answer moon-123 42"),
                     patch("app.routing.verify", return_value=True)]:
            item.start()
            self.addCleanup(item.stop)

    async def test_new_question_and_restart(self):
        self.assertFalse(uses_original_solver(BODY))
        self.assertTrue(await self.box.route(self.event, self.client))
        reopened = Inbox(self.path, live=True)
        self.addCleanup(reopened.db.close)
        await reopened.route(self.event, self.client)
        self.event.id += 1
        await reopened.route(self.event, self.client)
        self.event.reply.assert_awaited_once_with("/answer moon-123 42", parse_mode=None)

    async def test_plain_reply_needs_evidence(self):
        self.event.raw_text = BODY.replace("/answer moon-123 INTEGER", "Reply here with only the integer.")
        self.client.get_messages.return_value.raw_text = self.event.raw_text
        with patch("app.routing.solve", return_value="42"):
            await self.box.route(self.event, self.client)
            self.event.reply.assert_not_awaited()
            with patch("app.routing.assess", return_value={
                    "kind":"task", "format":"integer",
                    "reply_instruction":"Reply here with only the integer."}):
                await self.box.route(self.event, self.client)
        self.event.reply.assert_awaited_once_with("42", parse_mode=None)

    async def test_wrong_task_and_extra_commands(self):
        for answer in ["/answer bad 42", "/answer moon-123 42\n/start", "/answer moon-123 ABC"]:
            with patch("app.routing.solve", return_value=answer):
                await self.box.route(self.event, self.client)
        self.event.reply.assert_not_awaited()

    async def test_no_sending_for_notices_and_review(self):
        for kind in ("notice", "review"):
            with patch("app.routing.assess", return_value={"kind":kind,"format":"integer"}):
                await self.box.route(self.event, self.client)
        self.event.reply.assert_not_awaited()

    async def test_unverified_and_timeout(self):
        with patch("app.routing.verify", return_value=False):
            await self.box.route(self.event, self.client)
        with patch("app.routing.assess", side_effect=TimeoutError):
            await self.box.route(self.event, self.client)
        self.event.reply.assert_not_awaited()

    async def test_expiry(self):
        with patch("app.routing.time.time", return_value=NOW.timestamp()+3600):
            await self.box.route(self.event, self.client)
        self.event.reply.assert_not_awaited()

    async def test_dry_run(self):
        self.box.live = False
        await self.box.route(self.event, self.client)
        self.event.reply.assert_not_awaited()
        self.assertEqual(self.box.db.execute("SELECT reason FROM reviews").fetchone()[0],
                         "dry run: verified candidate")

    async def test_no_replay_after_ambiguous_send(self):
        self.event.reply.side_effect = TimeoutError
        await self.box.route(self.event, self.client)
        await self.box.route(self.event, self.client)
        self.assertEqual(self.event.reply.await_count,1)

    def test_previous_routes(self):
        self.assertTrue(uses_original_solver("Agent test\n/test_agent HASH"))
        self.assertTrue(uses_original_solver("Agent, are you awake?\n/answer awake-a abc"))
