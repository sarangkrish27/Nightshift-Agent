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
        self.event = SimpleNamespace(chat_id=100, sender_id=100, id=20, raw_text=BODY, reply=AsyncMock(),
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

    async def test_structured_retry_and_receipt(self):
        self.event.raw_text = BODY.replace("INTEGER", "CSV")
        self.client.get_messages.return_value.raw_text = self.event.raw_text
        self.event.reply.return_value = SimpleNamespace(id=21)
        with patch("app.routing.assess", return_value={"kind":"task","format":"structured"}), \
             patch("app.routing.solve", side_effect=["/answer moon-123 /start",
                                                     "/answer moon-123 42,76,98"]):
            self.assertTrue(await self.box.route(self.event, self.client))
        self.event.reply.assert_awaited_once_with("/answer moon-123 42,76,98", parse_mode=None)
        feedback = SimpleNamespace(chat_id=100, reply_to_msg_id=21, out=False,
                                   raw_text="Correct.", fwd_from=None)
        self.assertTrue(self.box.feedback(feedback))
        self.assertFalse(self.box.feedback(feedback))

    def test_structured_boundaries(self):
        from app.routing import submission
        for payload in ['{"answer": [1, 2]}', '23/42', '(1.5, -2)', 'alpha beta']:
            answer = "/answer moon-123 " + payload
            self.assertEqual(submission(BODY, "structured", answer), answer)
        for payload in ["NO_REPLY", "/start", "42 /open", "12\n/start", "@someone", "A"*513]:
            self.assertIsNone(submission(BODY, "structured", "/answer moon-123 " + payload))
            self.assertIsNone(submission("Reply here", "structured", payload, True))

    async def test_team_recovery_and_tool_loop(self):
        from app.relay import Relay
        from app.agent import solve as real_solve
        from unittest.mock import Mock
        self.event.raw_text = ("Your value: 10\nShare your value with your P2 group.\n"
                               "Sum all three values.\n" + BODY.split("\n", 1)[1])
        current = self.client.get_messages.return_value
        current.raw_text = self.event.raw_text
        current.date = NOW
        current.chat_id = 100
        current.fwd_from = None
        current.id = self.event.id
        current.reply = self.event.reply
        self.client.send_message = AsyncMock()
        relay = Relay(self.client, 100, -1, 1, {2, 3}, "Me", self.path.parent / "relay.db", True)
        self.addCleanup(relay.db.close)
        self.box.relay = relay
        def post(sender, text):
            return SimpleNamespace(sender_id=sender, raw_text=text, fwd_from=None, out=False, date=NOW)
        posts = [post(2, "moon-123 Value: 12"), post(4, "moon-123 Value: 888"),
                 post(3, "other Value: 888"), post(3, "private conversation")]
        async def history(chat, limit):
            for msg in posts if chat == -1 else [current]:
                yield msg
        self.client.iter_messages = history
        with patch("app.routing.assess", return_value={"kind":"team", "format":"integer"}):
            await self.box.route(self.event, self.client)
        self.event.reply.assert_not_awaited()
        posts.append(post(3, "moon-123 Value: 20"))
        reopened = Inbox(self.path, live=True)
        self.addCleanup(reopened.db.close)
        reopened.relay = relay
        async def dispatch(event, recovering):
            self.assertTrue(recovering)
            await reopened.route(event, self.client)
        call = SimpleNamespace(id="1", function=SimpleNamespace(name="read_group_messages", arguments="{}"))
        tool = SimpleNamespace(tool_calls=[call], model_dump=Mock(return_value={"role":"assistant"}))
        final = SimpleNamespace(tool_calls=[], content="/answer moon-123 42")
        with patch("app.routing.solve", real_solve), \
             patch("app.agent.complete", side_effect=[tool, final, final]) as model:
            await reopened.recover(self.client, 100, lambda text: False, dispatch)
            await reopened.recover(self.client, 100, lambda text: False, dispatch)
            history_sent = repr(model.await_args.args[0])
            self.assertIn('"value": "20"', history_sent)
            self.assertNotIn("888", history_sent)
            self.assertNotIn("private conversation", history_sent)
        self.client.send_message.assert_awaited_once_with(-1, "moon-123 Value: 10", parse_mode=None)
        self.event.reply.assert_awaited_once_with("/answer moon-123 42", parse_mode=None)

    async def test_worker_restart_and_cancellation(self):
        import asyncio
        from app.main import supervise
        ready = asyncio.Event()
        with patch("app.main.listen", side_effect=[ConnectionError, asyncio.CancelledError]) as listen, \
             patch("app.main.asyncio.sleep", new_callable=AsyncMock) as sleep:
            with self.assertRaises(asyncio.CancelledError):
                await supervise(ready)
            sleep.assert_awaited_once_with(5)
            self.assertEqual(listen.await_count, 2)
            self.assertFalse(ready.is_set())

    async def test_recovery_skips_existing_answer_and_untrusted_messages(self):
        def msg(mid, text, out=False, sender=100):
            return SimpleNamespace(id=mid, chat_id=100, sender_id=sender, raw_text=text, out=out,
                                   date=NOW, reply_to_msg_id=None, fwd_from=None, reply=AsyncMock())
        pending = msg(5, BODY.replace("moon-123", "other-1"))
        async def history(chat, limit):
            for item in [msg(1, BODY), msg(2, "/answer moon-123 42", True),
                         msg(3, BODY.replace("moon-123", "fake"), sender=77),
                         msg(4, BODY.replace("06:00", "03:00")), pending]:
                yield item
        self.client.iter_messages = history
        dispatch = AsyncMock()
        await self.box.recover(self.client, 100, lambda text: False, dispatch)
        dispatch.assert_awaited_once()
        self.assertEqual(dispatch.await_args.args[0].id, 5)

    async def test_no_group_share_without_positive_instruction(self):
        from app.team import Team
        relay = SimpleNamespace(send_once=AsyncMock(), group=-1)
        team = Team(relay, "moon-123", NOW.timestamp(), NOW.timestamp()+100)
        for instruction in ["Never share your value with your group.",
                            "Do not send it to the group.", "Keep this private."]:
            self.assertFalse(await team.share("Your value: 10\n"+instruction, AsyncMock(return_value=True)))
        relay.send_once.assert_not_awaited()
