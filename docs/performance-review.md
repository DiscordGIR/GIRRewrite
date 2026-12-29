# GIR performance review

This audit describes the baseline at `3901b05`. The accompanying patch implements the booster reaction guards, per-scan permission reuse, translation and lowercase reuse, and worker wait metrics. The other recommendations remain open. The ranking weighs avoidable work, consequences during bursts and confidence in the evidence. Production traffic mix, rule counts, database query plans, rate-limit delays and resource limits are unknown. No production service was contacted.

## What the offline tests establish

Run `python -m tests.performance_probe` from the repository root with Python 3.12.14. The probe loads source through the existing test harness and uses only the standard library. For the baseline, copy the same probe into a clean checkout of that revision. One local comparison gave these results.

| Workload | Observed | Interpretation |
| --- | ---: | --- |
| 1,000 unrelated reactions | 1,000 → 0 awaited fetches | All unrelated fetches avoided |
| 100 simultaneous 10 ms sleeps on four DB workers | 249 ms p95, 10.3 ms mean worker time | Most elapsed time is waiting for capacity |
| 400 simultaneous 10 ms sleeps | 990 ms p95, 10.4 ms mean worker time | Existing worker metric barely moves |
| 100 filter rules | 161.7 → 50.1 µs per scan | Reuse a permission result within one scan |
| 500 filter rules | 697.0 → 240.3 µs per scan | Same experiment with a larger list |

Burst p95 runs from common release to completion and includes task scheduling. Sleeps model blocking I/O. Filter timings are medians of five batches of 500 calls to the current matcher with the real permission chain, simulated cached rules, simple role objects, identity folding and 115 ASCII characters. Every rule misses and uses bypass 5, favorable to reuse. Arrows compare baseline and patch. Burst numbers are from the patch alone. Real role resolution, Unicode, early returns and mixed bypass levels will change the result. No end-to-end speedup has been established.

## Findings and recommendations

### 1. Reject unrelated reactions before Discord I/O

In `cogs/monitors/misc/boosteremojis.py:18–39`, move guild ID, booster channel and emoji checks before channel resolution and fetch. Keep bot and missing-member guards. Preserve removal of unauthorized votes in the designated channel. Replay unrelated events and require zero fetches, then test approve, reject, unauthorized votes and deleted messages.

There is a second path for cached reactions. In `cogs/monitors/mod/logging.py:84–119`, each eligible event also reads a full guild document and posts to a webhook. Cache just the webhook destination in memory, serialize initial creation per guild, recheck after acquiring the lock and invalidate on rotation or confirmed deletion. Keep a bounded refresh interval for external config changes. Never log the URL. Test 100 simultaneous first uses for one creation and 100 distinct deliveries. Measure Discord rate-limit wait independently. The bot's diagnostic logging queue does not cover this direct send.

### 2. Reduce synchronous work on ordinary messages

`utils/framework/filter.py:11–83` checks permissions per rule. The chain in `utils/framework/permissions.py:58–87` repeatedly resolves higher levels. Cache by bypass level **inside each scan** so subsequent messages immediately see role changes. Use explicit membership checks to avoid evaluating a default on every hit. Move translation tables to module scope. Lowercase once across both scam lists in `cogs/monitors/mod/filter.py:237–250`.

Both rule lists already have hour-long caches with mutation invalidation in `data/services/guild_service.py:217–246`. If CPU still dominates, build ordered normalized rule records on refresh and discard them on those same mutations. Keep the two matchers' distinct colon stripping, whitespace handling, exact-token exceptions, notification priority and return types. Compare old/new ordered results for edits, Unicode, punctuation, mixed roles, multiple hits, and add/remove during refresh. Include slash options since `main.py:161` uses the matcher too.

### 3. Protect command and moderation latency under database load

`main.py:54–56,142` shares four workers across the pre-command ban lookup and database services. XP uses that pool directly in `cogs/monitors/utils/xp.py:45`. The semaphore in `utils/worker.py:19–34` limits running work while callers can accumulate without a bound. At 10 ms per operation the ideal ceiling is 400 operations/s across all consumers. This is a model, and a message may generate several operations.

The patch records current waiters and the maximum wait ending each reporting interval, including cancellations, for DB and integration pools. A still-pending wait contributes to the count only. For deeper analysis, measure before acquisition, after acquisition and on actual completion. Record waiting count, in-flight count, cancellations and latency histograms by a small fixed set of operation names. Keep the current cancellation guarantee. Start by limiting simultaneous expensive reports before they enter the pool. If mixed-load tests still show starvation, trial a shared lower-priority admission limit for reports and XP that leaves one slot available to interactive work. Track pending XP age and memory, preserve every award, and revert if backlog grows continuously. Increasing threads without Mongo headroom can worsen contention.

Project only command bans for the interaction check, retaining missing-user initialization where required. Keep the check fresh. The historical 568 ms message result in `docs/live-testing-2026-11-06.md` times the response inside `cogs/commands/info/stats.py:31–40`, after command checks. Measure receipt to first acknowledgement separately, including rejected commands.

## Raid handling deserves a separate rollout

**Image decisions can expire while collecting evidence.** In `cogs/monitors/mod/antiraid.py:68–110,275–327`, two workers serve 32 waiting messages. A 30 s deadline covers both inspection and evidence. Four serial downloads at up to 10 s each (`utils/antiraid.py:28–41`) can exhaust it after a trigger is known. A full queue at 30 s per pair represents 16 waves or roughly eight minutes of work before accounting for moderation and reporting. This illustrates a scenario, not a maximum. Increasing queue length alone makes stale work more likely.

Keep confirmed findings separate from optional evidence. Save already available bytes before deletion, use a short remaining budget for extra attachments and report missing evidence explicitly. Preserve the rule that decode failures alone never trigger action. Retain byte, pixel and concurrency limits. Record queue age at start, decision time, report time, partial evidence and skips. Test a known match followed by stalled downloads, clean timeouts, full queue, shutdown and exactly-once enforcement.

**Lockdown waits for serial bans.** In the same file at lines 133–153 and 482–500, a join burst triggers sequential bans before alert and freeze. A global lock covers execution and public logging. Schedule one tracked, cooldown-protected freeze per guild at threshold crossing. Deduplicate overlapping ban attempts per member and bound independent requests. Keep successful Discord action before case recording, retain retry visibility and avoid swallowing exceptions. Simulate slow and failed bans and overlapping bursts. Require freeze to start before the first slow ban completes, one case per success and no duplicates.

**Joins amplify storage work.** XP, sticky roles, logging and conditional verification can each load the same profile (`cogs/monitors/utils/xp.py:22,107`, `cogs/monitors/mod/logging.py:36`, `cogs/monitors/mod/antiraid.py:164`). Share an immutable projection for overlapping noncritical reads, keeping verification fresh before enforcement. Preserve atomic creation. In `utils/jobs.py:173–185` a missing deterministic new-member job triggers a scan of all persistent jobs. Migrate legacy jobs once with restart-safe checkpoints, retaining earliest deadlines. Verify restarts and duplicate joins before removing the fallback.

## Secondary opportunities ranked by workload

| When observed | Change and validation |
| --- | --- |
| Bulk moderation generates high REST wait | Logging lines 69, 201, 286, 311 and 414 request the latest audit event. Correlate bounded recent gateway audit events by action, target, time and channel where available. Coalesce fallback reads and leave ambiguous actors unknown. Test reordered and missing entries. |
| High XP or leaderboard cost | Preserve the common atomic projected update in `data/services/xp_service.py:24–48`. Frozen profiles take three calls. Measure their fraction before changing eligibility logic. For `data/services/user_service.py:35–42`, compare execution stats and XP write latency with a descending XP and ID index. Rank still counts qualifying entries. |
| Slow moderator statistics | `data/services/user_service.py:209–256` performs repeated substring counts and materializes case histories. Aggregate on MongoDB with early projection, preserving distinct affected users versus individual case counts. Compare documents examined, bytes returned and server CPU. |
| Slow cold start or fresh READY | `main.py:222–231` refreshes serially. `utils/cache.py:13–16,37–81` scans all bans and two histories. Stream IDs into a set, coordinate overlapping refreshes, build fresh snapshots and reconcile concurrent changes. Time each source and test failure during refresh before parallelizing independent reads. |
| High URL traffic | `cogs/monitors/utils/jailbreak_monitors.py:33–45` rebuilds a lowercase URI list on every eligible URL despite the fetch cache. Check defaults first and construct a frozen membership set once per catalog refresh. Test trailing slashes and invalid refreshes. |

## How to decide whether to roll out

1. Extend `utils/health.py` with interval deltas and wait distributions. Record event counts, loop lag, RSS, REST waits, interaction acknowledgement p50/p95/p99, image skips and time to first protective action. Avoid user IDs, content and secrets in metrics.
2. Collect a representative baseline covering quiet and busy periods. Replay the same anonymized event mix at normal and double peak arrival rates in isolation with mocked Discord and disposable MongoDB. Inject slow storage, HTTP rate limits and stalled evidence. Include sustained traffic and a drain period.
3. Ship one change at a time. Suggested gates are identical moderation outcomes on the reference set, zero duplicate actions or lost XP, zero unnecessary booster fetches, stable memory after drain and improved target p95 without worse p99 or image coverage. Treat the confirmed-evidence timeout fix as a separately reviewed behavior change.
4. Canary through a busy period with a rollback switch per change. Roll back on attribution errors, delayed acknowledgements, growing queues or elevated drops. Compare the same traffic bands. Run the existing full regression suite and real Mongo concurrency tests before deployment.
