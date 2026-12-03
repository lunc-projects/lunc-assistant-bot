"""Tests for /ban (2026-11-21) + the Tianci network's new handles on
the permanent name blocklist.

/ban: reply to a message in a group -> its sender is banned from THIS
group only and the message is deleted. Gate: owner, elevated user, or
an admin of THIS chat (live get_chat_member check, fail closed).

Blocklist: the four new handles from the 2026-11-21 sighting in the
"Lunc Global Marketing Team" group (@xxin7 the distribution account,
plus its fresh bots @ll9cP1mbot, @lO_mqfxebot, @iowhPr5RZwbot) must
match case-insensitively once filed, land the ban+delete strike, and
fail safe (no raise, no harm) when the bot lacks admin rights.

Run: python3 test_ban.py"""
import asyncio
import os
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
os.environ["DB_PATH"] = os.path.join(tempfile.mkdtemp(), "test.db")
os.environ["OWNER_TELEGRAM_ID"] = "999"

# --- Dependency stubs (same pattern as test_blocklist.py) ---
sys.modules.setdefault("httpx", types.ModuleType("httpx"))

tg = types.ModuleType("telegram")


class _Button:
    def __init__(self, text, callback_data=None, url=None, web_app=None, **_):
        self.text = text
        self.callback_data = callback_data
        self.url = url
        self.web_app = web_app


class _Markup:
    def __init__(self, inline_keyboard):
        self.inline_keyboard = inline_keyboard


class _Perms:
    def __init__(self, **kwargs):
        self.kwargs = kwargs


class _WebApp:
    def __init__(self, url):
        self.url = url


class _GameResult:
    def __init__(self, id, game_short_name):
        self.id = id
        self.game_short_name = game_short_name


tg.Update = object
tg.InlineKeyboardButton = _Button
tg.InlineKeyboardMarkup = _Markup
tg.ChatPermissions = _Perms
tg.WebAppInfo = _WebApp
tg.InlineQueryResultGame = _GameResult

constants = types.ModuleType("telegram.constants")
constants.ParseMode = types.SimpleNamespace(MARKDOWN="Markdown", HTML="HTML")
tg.constants = constants

error = types.ModuleType("telegram.error")


class _BadRequest(Exception):
    pass


error.BadRequest = _BadRequest
tg.error = error

ext = types.ModuleType("telegram.ext")


class _DummyHandler:
    def __init__(self, *args, **kwargs):
        self.args = args
        self.kwargs = kwargs


ext.Application = _DummyHandler
ext.CommandHandler = _DummyHandler
ext.MessageHandler = _DummyHandler
ext.CallbackQueryHandler = _DummyHandler
ext.InlineQueryHandler = _DummyHandler
ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
ext.filters = types.SimpleNamespace()
tg.ext = ext

sys.modules["telegram"] = tg
sys.modules["telegram.constants"] = constants
sys.modules["telegram.error"] = error
sys.modules["telegram.ext"] = ext

import bot
import store

# Tests for the /aiban group removal + message cleanup (owner order
# 2026-11-30): in a group, a single-target /aiban now also bans the
# user from THIS group and deletes their messages here (the replied-to
# message + their logged messages), because the old AI-only ban left
# a BC.GAME promo spammer posting a minute after his "ban". In a DM
# nothing changes. A failed removal never undoes the AI ban.
# Run: python3 test_aiban_cleanup.py

OWNER, SPAMMER, OTHER = 999, 31337, 555
BOT_ID = 4242
GROUP = -100777

fails = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        fails.append(name)


def user(uid, username=None):
    return types.SimpleNamespace(id=uid, full_name=f"U{uid}", username=username,
                                 is_bot=False)


def chat(cid, ctype="supergroup"):
    return types.SimpleNamespace(id=cid, type=ctype, title="Test Group")


class FakeMsg:
    def __init__(self, ch, usr, text="", mid=1):
        self.chat, self.from_user = ch, usr
        self.text = text
        self.message_id = mid
        self.entities = []
        self.reply_to_message = None
        self.replies = []

    async def reply_text(self, text, **kwargs):
        self.replies.append(text)


class FakeBot:
    def __init__(self, fail=False):
        self.id = BOT_ID
        self.fail = fail
        self.bans = []
        self.deleted = []
        self.sent = []

    async def ban_chat_member(self, chat_id, user_id):
        if self.fail:
            raise RuntimeError("not enough rights")
        self.bans.append((chat_id, user_id))

    async def unban_chat_member(self, chat_id, user_id, only_if_banned=False):
        pass

    async def delete_message(self, chat_id, message_id):
        if self.fail:
            raise RuntimeError("not enough rights")
        self.deleted.append((chat_id, message_id))

    async def get_chat_member(self, chat_id, user_id):
        return types.SimpleNamespace(status="member")

    async def send_message(self, chat_id, text, **kwargs):
        self.sent.append((chat_id, text, kwargs))


def upd(msg, usr):
    return types.SimpleNamespace(
        message=msg, effective_message=msg,
        effective_chat=msg.chat, effective_user=usr, edited_message=None)


def ctx(fb, args=()):
    return types.SimpleNamespace(bot=fb, args=list(args))


# Seed the message log: three spammer posts (554 is the one that will
# be replied to), one innocent post by someone else.
store.log_message(GROUP, SPAMMER, "BC - Bonus", "spam one", 551)
store.log_message(GROUP, OTHER, "U555", "hello everyone", 552)
store.log_message(GROUP, SPAMMER, "BC - Bonus", "spam two", 553)
store.log_message(GROUP, SPAMMER, "BC - Bonus", "PROMO VIP150 @BcGamesOfficialBot", 554)

check("store: user_message_ids returns only the target's, newest first",
      store.user_message_ids(GROUP, SPAMMER) == [554, 553, 551])
check("store: user_message_ids empty for a silent user",
      store.user_message_ids(GROUP, 424242) == [])


async def main():
    g = chat(GROUP)

    # Group, reply mode: full removal + cleanup.
    fb = FakeBot()
    cmd = FakeMsg(g, user(OWNER), text="/aiban", mid=900)
    cmd.reply_to_message = FakeMsg(g, user(SPAMMER), text="PROMO VIP150", mid=554)
    await bot.on_aiban(upd(cmd, user(OWNER)), ctx(fb))
    check("group: AI ban recorded", store.is_ai_banned(SPAMMER))
    check("group: removed from THIS group", fb.bans == [(GROUP, SPAMMER)])
    check("group: replied + logged messages deleted, deduped",
          sorted(m for _, m in fb.deleted) == [551, 553, 554])
    check("group: other user's message untouched", (GROUP, 552) not in fb.deleted)
    check("group: reply notes removal + delete count",
          any("Removed from this group" in r and "3 of their message(s)" in r
              for r in cmd.replies))
    check("group: cleanup written to mod log",
          any(r["action"] == "aiban-cleanup" for r in store.mod_log_recent(10)))
    store.ai_ban_remove(SPAMMER)

    # Group, bot lacks rights: no raise, AI ban stands, honest reply.
    fb = FakeBot(fail=True)
    cmd = FakeMsg(g, user(OWNER), text="/aiban", mid=901)
    cmd.reply_to_message = FakeMsg(g, user(SPAMMER), text="spam", mid=554)
    await bot.on_aiban(upd(cmd, user(OWNER)), ctx(fb))
    check("fail: AI ban still recorded", store.is_ai_banned(SPAMMER))
    check("fail: nothing deleted", fb.deleted == [])
    check("fail: reply admits removal failed",
          any("Couldn't remove" in r for r in cmd.replies))
    store.ai_ban_remove(SPAMMER)

    # DM, numeric target: AI ban only — no group action at all.
    fb = FakeBot()
    dm = chat(OWNER, "private")
    cmd = FakeMsg(dm, user(OWNER), text="/aiban 31337", mid=902)
    await bot.on_aiban(upd(cmd, user(OWNER)), ctx(fb, args=["31337"]))
    check("dm: AI ban recorded", store.is_ai_banned(SPAMMER))
    check("dm: no ban/delete attempted", fb.bans == [] and fb.deleted == [])
    check("dm: reply carries no removal note",
          all("Removed from this group" not in r for r in cmd.replies))


asyncio.run(main())
print()
print("FAILURES:", fails if fails else "none")
sys.exit(1 if fails else 0)
