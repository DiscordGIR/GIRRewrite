import unittest
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, call

from tests.support import load_module


def rule(word, level=5, *, notify=False, exact=False):
    return NS(word=word, bypass=level, notify=notify, false_positive=exact)


class FilterScanTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.member = NS(guild=object())
        self.has = Mock(return_value=False)
        self.service = NS(get_filtered_words=AsyncMock(), get_raid_phrases=AsyncMock())
        self.module = load_module("utils/framework/filter.py", {
            "discord": NS(Member=object), "data.model": NS(FilterWord=object),
            "data.services": NS(guild_service=self.service),
            "fold_to_ascii": NS(fold=lambda value: value),
            "utils.framework": NS(gatekeeper=NS(has=self.has)),
        })

    async def test_filter_memo_is_local_and_preserves_notify_priority(self):
        notify = rule("cat", notify=True)
        self.service.get_filtered_words.return_value = [
            rule("none"), rule("cat", 4), notify, rule("cat", 3)]
        scan = self.module.find_triggered_filters
        # The middle letter is Cyrillic, with punctuation between letters.
        self.assertEqual(await scan("c.а.t", self.member), [notify])
        self.assertEqual(self.has.call_args_list, [
            call(self.member.guild, self.member, level) for level in (5, 4)])
        self.has.return_value = True
        self.assertEqual(await scan("c.а.t", self.member), [])

    async def test_raid_memo_respects_bypass_and_exact_matches(self):
        hit = rule("cat")
        self.service.get_raid_phrases.return_value = [
            rule("cat", 2), rule("cats", 2), rule("cat", exact=True), hit]
        self.has.side_effect = lambda guild, member, level: level == 2
        scan = self.module.find_triggered_raid_phrases
        self.assertIs(await scan("cats", self.member), hit)
        self.assertEqual(self.has.call_count, 2)
        self.has.side_effect = None
        self.has.return_value = True
        self.assertIsNone(await scan("cats", self.member))
