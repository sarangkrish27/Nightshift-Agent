import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from app.relay import IST, Relay, challenge, relay_text

KEY = "relay-abcdef1234"
WHEN = datetime(2026, 12, 17, 4, 15, tzinfo=IST)
QUESTION = """QUESTION

Each of the three members must open this question in a private chat with me,
share their own numbered fragment with their P2 group.
Format: 1st-2nd-3rd. You can earn at most 1 mark in total for Agent Relay.
Deadline: 17 Dec, 06:00 am IST.

Your fragment 1: 111111111111
Share it with your group, not your sign-in details.

Group answers:
Member A: No answer yet
Member B: No answer yet
Test User: No answer yet
In your P2 group: /open@tdsiitmbot relay-abcdef1234
/answer@tdsiitmbot relay-abcdef1234 FRAGMENTS
GA6: open https://example.com for the chart challenge."""


def message(text, sender=10, chat=10):
    return SimpleNamespace(raw_text=text, id=5, date=WHEN, chat_id=chat,
                           sender_id=sender, out=False, fwd_from=None)


def piece(n, sender, key=KEY):
    return message(f"{key} Fragment {n}: {str(n) * 12}", sender, -1)


class RelayTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.path = Path(directory.name) / "relay.db"
        self.clock = patch("app.relay.time.time", return_value=WHEN.timestamp()+10)
        self.clock.start()
        self.addCleanup(self.clock.stop)
        self.client = SimpleNamespace(send_message=AsyncMock(),
                                      get_messages=AsyncMock(return_value=message(QUESTION)))
        self.history = {10: [], -1: []}

        async def history(chat, limit):
            for m in self.history[chat][:limit]:
                yield m
        self.client.iter_messages = history
        self.relay = self.worker()

    def worker(self):
        relay = Relay(self.client, 10, -1, 20, {30, 40}, "Test User", self.path, True)
        self.addCleanup(relay.db.close)
        return relay

    async def test_order_duplicate_and_restart(self):
        self.assertTrue(relay_text(QUESTION))
        for m in [message(QUESTION), piece(3, 30), piece(3, 30), piece(2, 40)]:
            await self.relay.handle(m)
        self.history[10] = [message(QUESTION)]
        self.history[-1] = [piece(3, 30), piece(2, 40)]
        await self.worker().handle()
        self.assertEqual([c.args for c in self.client.send_message.await_args_list], [
            (-1, f"{KEY} Fragment 1: 111111111111"),
            (-1, f"/answer@tdsiitmbot {KEY} 111111111111-222222222222-333333333333")])

    async def test_expired(self):
        with patch("app.relay.time.time", return_value=WHEN.timestamp()+7200):
            await self.relay.handle(message(QUESTION))
        self.client.send_message.assert_not_awaited()

    async def test_wrong_round_stranger_and_conflict(self):
        for m in [message(QUESTION), piece(2, 30), piece(3, 50), piece(3, 40, "relay-xyz"),
                  piece(3, 30), piece(3, 40)]:
            await self.relay.handle(m)
        self.assertEqual(self.client.send_message.await_count, 1)

    async def test_already_answered(self):
        self.client.get_messages.return_value = message(QUESTION.replace(
            "Test User: No answer yet", "Test User: Correct"))
        await self.relay.handle(message(QUESTION))
        self.client.send_message.assert_not_awaited()

    async def test_unknown_delivery(self):
        self.client.send_message.side_effect = TimeoutError
        await self.relay.handle(message(QUESTION))
        await self.worker().handle(message(QUESTION))
        self.assertEqual(self.client.send_message.await_count, 1)

    async def test_dry_run_and_history(self):
        self.relay.live = False
        self.history[10] = [message(QUESTION)]
        self.history[-1] = [piece(2, 30), piece(3, 40)]
        await self.relay.handle()
        self.client.send_message.assert_not_awaited()
        self.assertEqual(self.relay.db.execute("SELECT count(*) FROM pieces").fetchone()[0], 2)

    async def test_untagged_round_window(self):
        await self.relay.handle(message(QUESTION))
        older = message("Fragment 3: 000000000000", 30, -1)
        older.date -= timedelta(minutes=1)
        await self.relay.handle(older)
        await self.relay.handle(message("2: BBBBBBBBBBBB", 40, -1))
        self.assertEqual(self.client.send_message.await_count, 1)
        await self.relay.handle(message("Fragment 3: AAAAAAAAAAAA", 30, -1))
        self.assertEqual(self.client.send_message.await_count, 2)

    async def test_activation_boundary(self):
        self.relay.enabled_at = WHEN.timestamp()+5
        await self.relay.handle(message(QUESTION))
        self.client.send_message.assert_not_awaited()

    def test_format(self):
        parsed = challenge(QUESTION, WHEN, "Test User")
        self.assertEqual(parsed[-1], datetime(2026, 12, 17, 6, tzinfo=IST).timestamp())
        self.assertIsNone(challenge(QUESTION.replace("111111111111","abc"), WHEN, "Test User"))
        self.assertIsNone(challenge(QUESTION, WHEN, "Unknown"))
        self.assertFalse(relay_text("Agent, are you awake?\n/answer awake-abc xyz"))

    async def configured(self, **options):
        env = dict(RELAY_NAME="Test User", RELAY_PEERS="30,40", RELAY_DB=str(self.path))
        env.update(options)
        self.client.get_me = AsyncMock(return_value=SimpleNamespace(id=20))
        bot = SimpleNamespace(id=10, bot=True, username="tdsiitmbot")
        with patch.dict("os.environ", env, clear=True):
            relay = await Relay.configured(self.client, bot, -1, False)
        self.addCleanup(relay.db.close)
        return relay

    async def test_live_without_since(self):
        relay = await self.configured(RELAY_LIVE="true")
        pasted = QUESTION.replace("fragment 1: 111111111111", "fragment 3: 333333333333")
        self.history[10] = [message(QUESTION)]
        self.history[-1] = [message(pasted, 30, -1), message("2) 222222222222", 40, -1)]
        await relay.handle()
        self.assertEqual(self.client.send_message.await_count, 2)
        self.assertEqual(self.client.send_message.await_args.args,
                         (-1, f"/answer@tdsiitmbot {KEY} 111111111111-222222222222-333333333333"))

    async def test_live_requires_opt_in(self):
        relay = await self.configured()
        await relay.handle(message(QUESTION))
        self.client.send_message.assert_not_awaited()
        with self.assertRaises(ValueError):
            await self.configured(RELAY_LIVE="1", RELAY_SINCE="invalid")

    async def test_open_only_verified_invite_once(self):
        invite = f"Agent Relay. Deadline: 17 Dec, 06:00 am IST. /open@tdsiitmbot {KEY}"
        await self.relay.handle(message(invite, 30, -1))
        await self.relay.handle(message(invite.replace("06:00", "03:00")))
        self.client.send_message.assert_not_awaited()
        await self.relay.handle(message(invite, 10, -1))
        await self.relay.handle(message(invite))
        self.client.send_message.assert_awaited_once_with(10, f"/open {KEY}", parse_mode=None)

    async def test_recover_group_history_on_empty_db(self):
        self.history[10] = [message(QUESTION)]
        sent = piece(1, 20)
        sent.out = True
        self.history[-1] = [sent, piece(2, 30), piece(3, 40)]
        await self.relay.handle()
        self.assertEqual(self.client.send_message.await_count, 1)
        self.assertTrue(self.client.send_message.await_args.args[1].startswith("/answer@"))

    async def test_early_share_after_verified_invite(self):
        invite = message(f"Agent Relay. Deadline: 17 Dec, 06:00 am IST. /open {KEY}", 10, -1)
        invite.date -= timedelta(minutes=3)
        early = message("My fragment #2 — `222222222222`", 40, -1)
        early.date -= timedelta(minutes=2)
        self.assertTrue(relay_text(early.raw_text))
        self.history[-1] = [piece(3, 30), early, invite]
        await self.relay.handle(message(QUESTION))
        await self.worker().handle()
        self.assertEqual(self.client.send_message.await_count, 2)
        self.assertEqual(self.client.send_message.await_args.args,
                         (-1, f"/answer@tdsiitmbot {KEY} 111111111111-222222222222-333333333333"))

    async def test_forward_requires_verified_course_bot(self):
        await self.relay.handle(message(QUESTION))
        await self.relay.handle(piece(3, 30))
        question = QUESTION.replace("fragment 1: 111111111111", "fragment 2: 222222222222")
        forwarded = message(question, 40, -1)
        forwarded.fwd_from = SimpleNamespace(from_id=SimpleNamespace(user_id=99))
        await self.relay.handle(forwarded)
        self.assertEqual(self.client.send_message.await_count, 1)
        forwarded.fwd_from.from_id.user_id = 10
        await self.relay.handle(forwarded)
        self.assertEqual(self.client.send_message.await_count, 2)

    async def test_ambiguous_shares_and_multiline_round(self):
        await self.relay.handle(message(QUESTION))
        await self.relay.handle(piece(3, 30))
        for text in ["222222222222", f"{KEY}\nFragment 2: 222222222222\nFragment 3: 333333333333",
                     f"Agent Relay {KEY}\nFragment 2: 222222222222\nrelay-other"]:
            await self.relay.handle(message(text, 40, -1))
        self.assertEqual(self.client.send_message.await_count, 1)
        await self.relay.handle(message(f"**Fragment 2:** 222222222222\n{KEY}", 40, -1))
        self.assertEqual(self.client.send_message.await_count, 2)

    async def test_copied_fragment_with_sharing_instruction(self):
        await self.relay.handle(message(QUESTION))
        await self.relay.handle(piece(3, 30))
        await self.relay.handle(message(
            "Your fragment 2: 222222222222\nShare it with your group, not your sign-in details.",
            40, -1))
        self.assertEqual(self.client.send_message.await_count, 2)

    async def test_different_invitation_cannot_extend_window(self):
        invite = message("Agent Relay. Deadline: 17 Dec, 06:00 am IST. /open relay-other", 10, -1)
        invite.date -= timedelta(minutes=3)
        early = message("2: 222222222222", 40, -1)
        early.date -= timedelta(minutes=2)
        await self.relay.handle(invite)
        self.history[-1] = [piece(3, 30), early]
        await self.relay.handle(message(QUESTION))
        self.assertEqual([c.args[1].split()[0] for c in self.client.send_message.await_args_list],
                         ["/open", KEY])

    async def test_conversational_share_followed_by_request_and_answers(self):
        second = message(f"Agent Relay ({KEY}): my fragment 2 is "
                         "222222222222. Still need fragment 3 from the third member, "
                         "please post it here.", 40, -1)
        third = piece(3, 30)
        joined = "111111111111-222222222222-333333333333"
        await self.relay.handle(message(QUESTION))
        await self.relay.handle(second)
        self.assertEqual(self.client.send_message.await_count, 1)
        await self.relay.handle(third)
        self.assertEqual(self.client.send_message.await_args.args,
                         (-1, f"/answer@tdsiitmbot {KEY} {joined}"))
        self.history[-1] = [message(f"/answer {KEY} {joined}", 40, -1),
                            message(f"/answer@tdsiitmbot {KEY} {joined}", 30, -1),
                            third, second]
        await self.worker().handle()
        self.assertEqual(self.client.send_message.await_count, 2)
        self.assertEqual(self.relay.db.execute("SELECT count(*) FROM pieces").fetchone()[0], 2)

    async def test_conversational_share_rejects_ambiguous_or_invalid_values(self):
        await self.relay.handle(message(QUESTION))
        await self.relay.handle(piece(3, 30))
        for body in ["my fragment 2 is 222222222222. Or 444444444444.",
                     "my fragment 2 is 222222222222. See relay-other.",
                     "my fragment 2 is 2222222222220. Still need fragment 3.",
                     "Is your fragment 2: 222222222222?"]:
            await self.relay.handle(message(f"Agent Relay ({KEY}): {body}", 40, -1))
        self.assertEqual(self.client.send_message.await_count, 1)
