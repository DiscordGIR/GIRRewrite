import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock

from tests.support import load_module


class BoosterReactionTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        class Cog:
            @staticmethod
            def listener():
                return lambda method: method

        self.gate = Mock(return_value=True)
        cfg = NS(guild_id=1, channels=NS(booster_emoji=2))
        module = load_module("cogs/monitors/misc/boosteremojis.py", {
            "discord": NS(Message=object), "discord.ext": NS(commands=NS(Cog=Cog)),
            "utils": NS(cfg=cfg, GIROldContext=None, PromptData=None),
            "utils.fetchers": NS(shared_session=None),
            "utils.framework": NS(gatekeeper=NS(has=self.gate)),
            "data.services": NS(guild_service=None), "aiohttp": NS(),
        })
        self.cog = module.BoosterEmojis(None)
        self.message = NS(delete=AsyncMock(), remove_reaction=AsyncMock())
        self.fetch = AsyncMock(return_value=self.message)
        guild = NS(id=1, get_channel=lambda _: NS(fetch_message=self.fetch))
        self.member = NS(bot=False, guild=guild)

    async def react(self, guild=1, channel=2, emoji="❌"):
        await self.cog.on_raw_reaction_add(NS(
            member=self.member, guild_id=guild, channel_id=channel, message_id=42, emoji=emoji))

    async def test_unrelated_reactions_skip_fetch(self):
        await self.react(guild=9)
        await self.react(channel=9)
        await self.react(emoji="🔥")
        self.fetch.assert_not_awaited()

    async def test_unauthorized_approval_is_removed(self):
        self.gate.return_value = False
        await self.react(emoji="✅")
        self.message.remove_reaction.assert_awaited_once_with("✅", self.member)
        self.message.delete.assert_not_awaited()

    async def test_authorized_rejection_deletes_message(self):
        await self.react()
        self.fetch.assert_awaited_once_with(42)
        self.message.delete.assert_awaited_once_with()
