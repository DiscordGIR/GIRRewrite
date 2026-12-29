"""Offline diagnostic. Run python -m tests.performance_probe from the repo root."""
import asyncio
import math
import statistics
import time
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock

from tests.support import load_module


async def burst(count):
    pool = load_module("utils/worker.py").BlockingIOPool(4)
    start = time.perf_counter()

    async def job():
        await pool.run(time.sleep, .01)
        return (time.perf_counter() - start) * 1000

    try:
        times = sorted(await asyncio.gather(*(job() for _ in range(count))))
        print(f"{count} jobs: p95 from release {times[math.ceil(.95 * count)-1]:.1f} ms,"
              f" worker mean {1000 * pool.total_seconds / pool.completed:.1f} ms")
    finally:
        await pool.close()


async def reactions():
    class Cog:
        @staticmethod
        def listener():
            return lambda method: method

    cfg = NS(guild_id=1, channels=NS(booster_emoji=2))
    module = load_module("cogs/monitors/misc/boosteremojis.py", {
        "discord": NS(Message=object), "discord.ext": NS(commands=NS(Cog=Cog)),
        "utils": NS(cfg=cfg, GIROldContext=None, PromptData=None),
        "utils.fetchers": NS(shared_session=None), "utils.framework": NS(gatekeeper=None),
        "data.services": NS(guild_service=None), "aiohttp": NS(),
    })
    channel = NS(fetch_message=AsyncMock())
    guild = NS(id=1, get_channel=lambda _: channel)
    channel.fetch_message.return_value = NS(guild=guild)
    cog = module.BoosterEmojis(None)
    for i in range(1000):
        await cog.on_raw_reaction_add(NS(member=NS(guild=guild, bot=False),
                                        guild_id=1, channel_id=3, message_id=i, emoji="🔥"))
    print("1000 unrelated reactions: fetches", channel.fetch_message.await_count)


async def filters(count):
    roles = NS(member_plus=1, member_pro=2, member_edition=3, genius=4,
               moderator=5, administrator=6)
    cfg = NS(guild_id=1, roles=roles, owner_id=99)
    discord = NS(Member=object, Guild=object)
    gate = load_module("utils/framework/permissions.py", {
        "discord": discord, "utils.config": NS(cfg=cfg)
    }).gatekeeper
    member = NS(id=2, guild=NS(id=1, owner=None, get_role=int), roles=[1, 2, 3])
    rules = [NS(word=f"missing{i}", bypass=5, false_positive=False) for i in range(count)]

    async def get_rules():
        return rules

    module = load_module("utils/framework/filter.py", {
        "discord": discord, "data.model": NS(FilterWord=object),
        "data.services": NS(guild_service=NS(get_filtered_words=get_rules)),
        "fold_to_ascii": NS(fold=lambda value: value), "utils.framework": NS(gatekeeper=gate),
    })
    samples = []
    for _ in range(5):
        start = time.perf_counter()
        for _ in range(500):
            result = await module.find_triggered_filters("ordinary chat message. " * 5, member)
            assert result == []
        samples.append((time.perf_counter() - start) * 1e6 / 500)
    print(f"{count} rules: {statistics.median(samples):.1f} us/scan")


async def main():
    await reactions()
    for count in (100, 400):
        await burst(count)
    for count in (100, 500):
        await filters(count)


if __name__ == "__main__":
    asyncio.run(main())
