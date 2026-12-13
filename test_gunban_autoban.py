"""Tests for /gunban lifting an auto-ban everywhere (2026-12-12 false ban)."""
import asyncio
import os
import sqlite3
import sys
import tempfile
import types

ROOT = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, ROOT)
_TMP = tempfile.mkdtemp()
os.environ["DB_PATH"] = os.path.join(_TMP, "test.db")
os.environ["OWNER_TELEGRAM_ID"] = "999"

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
ext.TypeHandler = _DummyHandler
ext.ContextTypes = types.SimpleNamespace(DEFAULT_TYPE=object)
ext.filters = types.SimpleNamespace()
tg.ext = ext

sys.modules["telegram"] = tg
sys.modules["telegram.constants"] = constants
sys.modules["telegram.error"] = error
sys.modules["telegram.ext"] = ext

import bot
import store

fails = []


def check(name, cond):
    print(("PASS" if cond else "FAIL"), name)
    if not cond:
        fails.append(name)

NS = types.SimpleNamespace

# Seed: two member groups + one protection-only group = known set of 3.
store._conn()
c = sqlite3.connect(store.DB)
for cid in (-1001, -1002):
    c.execute("INSERT INTO usage_chats(chat_id, chat_type, first_seen_ts, last_seen_ts, is_member, seeded)"
              " VALUES(?, 'supergroup', 1700000000, 1700000100, 1, 0)", (cid,))
c.execute("INSERT INTO mod_groups(chat_id, title, requested_by, approved, ts)"
          " VALUES(-1003, 'Protected', 999, 1, 1700000000)")
c.commit(); c.close()
check("known set is the union auto-ban propagates to",
      store.known_group_chat_ids() == [-1003, -1002, -1001])

unbans = []
class _FakeBot:
    id = 424242
    async def unban_chat_member(self, chat_id, user_id, only_if_banned=False):
        unbans.append((chat_id, user_id, only_if_banned))
        if chat_id == -1002:
            raise Exception("not admin here")
    async def get_chat(self, chat_id):
        return NS(title={-1001: "Garuda Universe Official Group",
                         -1003: "Protected"}.get(chat_id), username=None)
    async def get_chat_member(self, chat_id, user_id):
        return NS(status="administrator")

replies = []
class _Msg:
    async def reply_text(self, text, parse_mode="<<unset>>", **kw):
        replies.append(text)

def run(uid, target, chat_id=999, chat_type="private"):
    replies.clear(); unbans.clear()
    upd = NS(effective_user=NS(id=uid), effective_message=_Msg(),
             effective_chat=NS(id=chat_id, type=chat_type))
    asyncio.run(bot.on_gunban(upd, NS(bot=_FakeBot(), args=[str(target)])))
    return replies[0] if replies else ""

# (1) Owner lifts an auto-ban (target NOT on the global list) everywhere.
text = run(999, 522478684)
check("owner auto-ban lift: unbanned in all 3 known groups",
      sorted(u[0] for u in unbans) == [-1003, -1002, -1001])
check("owner auto-ban lift: only_if_banned everywhere",
      all(u[2] for u in unbans))
check("owner auto-ban lift: reply names reached groups",
      "Garuda Universe Official Group" in text and "Protected" in text)
check("owner auto-ban lift: failure counted, not hidden", "1 failed" in text)

# (2) A protected-group admin may NOT lift an auto-ban everywhere.
text = run(123, 522478684, chat_id=-1003, chat_type="supergroup")
check("group admin auto-ban lift: refused", "owner/elevated only" in text)
check("group admin auto-ban lift: no unban calls", unbans == [])

# (3) Listed global ban still lifts + removes the row.
store.gban_add(777, "scam", 999)
text = run(999, 777)
check("listed ban: row removed", store.gban_get(777) is None)
check("listed ban: unbanned across known groups", len(unbans) == 3)

print()
if fails:
    print("FAILURES:", len(fails)); sys.exit(1)
print("ALL PASS")
