"""Session summaries: closing writes one summary, the sweeper retries failures and never floods the LLM."""

import asyncio

from app.domain.models import ChatMessage
from tests.fakes import FakeSummarizer, MemoryRig, ReturningRig, make_memory, make_returning, make_sweeper

CHAT = "201001234567@c.us"


async def talk(rig: MemoryRig, chat_id: str = CHAT, messages: int = 2) -> str:
    """Record a short exchange (customer, assistant, team member...) and return its session id."""
    roles = ("user", "assistant", "staff")
    for i in range(messages):
        await rig.service.record(chat_id, ChatMessage(roles[i % 3], f"message {i}"))
    session = await rig.session_rows.open_session(chat_id)
    assert session is not None
    return session.id


def go_quiet(rig: MemoryRig, hours: float = 25) -> None:
    rig.clock.advance(hours=hours)


def build(summarizer: FakeSummarizer | None = None) -> tuple[MemoryRig, ReturningRig]:
    rig = make_memory()
    return rig, make_returning(rig, summarizer)


class TestSweep:
    async def test_an_idle_session_is_closed_at_its_last_message_and_summarised_once(self) -> None:
        rig, returning = build(FakeSummarizer("Likes gold."))
        session_id = await talk(rig)
        last_message = rig.clock.now
        go_quiet(rig)

        settled = await make_sweeper(rig, returning).sweep()

        assert settled == 1
        assert rig.session_rows.ended_at[session_id] == last_message  # closed when it went quiet
        assert rig.session_rows.summaries == {session_id: "Likes gold."}

    async def test_sweeping_again_writes_nothing_new(self) -> None:
        rig, returning = build(FakeSummarizer("First.", "Second."))
        await talk(rig)
        go_quiet(rig)
        sweeper = make_sweeper(rig, returning)

        await sweeper.sweep()
        settled_again = await sweeper.sweep()

        assert settled_again == 0
        assert len(returning.summarizer.calls) == 1
        assert list(rig.session_rows.summaries.values()) == ["First."]

    async def test_a_session_that_is_not_idle_yet_is_left_open(self) -> None:
        rig, returning = build()
        session_id = await talk(rig)
        go_quiet(rig, hours=23)

        await make_sweeper(rig, returning).sweep()

        assert session_id not in rig.session_rows.ended
        assert returning.summarizer.calls == []

    async def test_the_team_members_words_are_part_of_the_summary(self) -> None:
        rig, returning = build()
        await talk(rig, messages=3)  # customer, assistant, staff
        go_quiet(rig)

        await make_sweeper(rig, returning).sweep()

        assert [m.role for m in returning.summarizer.calls[0]] == ["user", "assistant", "staff"]

    async def test_a_single_message_is_closed_without_a_summary(self) -> None:
        rig, returning = build()
        session_id = await talk(rig, messages=1)
        go_quiet(rig)
        sweeper = make_sweeper(rig, returning)

        await sweeper.sweep()
        await sweeper.sweep()

        assert returning.summarizer.calls == []
        assert rig.session_rows.summaries == {session_id: None}  # settled: it is not retried forever

    async def test_a_failing_summariser_leaves_the_session_closed_and_unsummarised_until_a_later_sweep(
        self,
    ) -> None:
        summarizer = FakeSummarizer("Likes gold.", fail=True)
        rig, returning = build(summarizer)
        session_id = await talk(rig)
        go_quiet(rig)
        sweeper = make_sweeper(rig, returning)

        assert await sweeper.sweep() == 0
        assert session_id in rig.session_rows.ended
        assert session_id not in rig.session_rows.summaries

        summarizer.fail = False  # the LLM is back
        assert await sweeper.sweep() == 1
        assert rig.session_rows.summaries == {session_id: "Likes gold."}

    async def test_a_crashing_summariser_is_handled_like_a_failing_one(self) -> None:
        class Crashing(FakeSummarizer):
            async def summarize(self, messages, known):  # type: ignore[no-untyped-def,override]
                raise RuntimeError("boom")

        rig, returning = build(Crashing())
        session_id = await talk(rig)
        go_quiet(rig)

        assert await make_sweeper(rig, returning).sweep() == 0
        assert session_id in rig.session_rows.ended
        assert session_id not in rig.session_rows.summaries

    async def test_a_sweep_does_a_bounded_amount_of_work(self) -> None:
        rig, returning = build()
        for n in range(5):
            await talk(rig, chat_id=f"20100000000{n}@c.us")
        go_quiet(rig)
        sweeper = make_sweeper(rig, returning, batch_size=2)

        assert await sweeper.sweep() == 2
        assert len(returning.summarizer.calls) == 2  # not five
        assert len(rig.session_rows.ended) == 2

        for _ in range(3):  # the backlog drains over the next sweeps
            await sweeper.sweep()
        assert len(rig.session_rows.summaries) == 5

    async def test_a_summary_is_bounded_in_length(self) -> None:
        rig, returning = build(FakeSummarizer("Likes bold gold pieces and clutches. " * 40))
        session_id = await talk(rig)
        go_quiet(rig)

        await make_sweeper(rig, returning).sweep()

        stored = rig.session_rows.summaries[session_id]
        assert stored is not None and len(stored) <= 300

    async def test_a_session_summarised_elsewhere_in_the_meantime_is_not_overwritten(self) -> None:
        rig, returning = build(FakeSummarizer("Late summary."))
        session_id = await talk(rig)
        go_quiet(rig)
        session = (await rig.session_rows.idle_open_sessions(rig.clock.now, 5))[0]
        await rig.session_rows.end(session_id)
        await rig.session_rows.save_summary(session_id, "First writer.", rig.clock.now)

        await returning.summaries.summarize(session)  # e.g. the welcome-back path racing the sweeper

        assert rig.session_rows.summaries[session_id] == "First writer."


class TestSweeperLifecycle:
    async def test_the_loop_sweeps_on_start_and_stops_cleanly(self) -> None:
        rig, returning = build(FakeSummarizer("Likes gold."))
        await talk(rig)
        go_quiet(rig)
        sweeper = make_sweeper(rig, returning)

        sweeper.start()
        for _ in range(100):  # let the loop run its first sweep
            if rig.session_rows.summaries:
                break
            await asyncio.sleep(0.001)
        await sweeper.stop()

        assert len(rig.session_rows.summaries) == 1
        assert not [t for t in asyncio.all_tasks() if t.get_name() == "session-sweeper"]

    async def test_stopping_twice_or_before_starting_is_harmless(self) -> None:
        rig, returning = build()
        sweeper = make_sweeper(rig, returning)

        await sweeper.stop()
        sweeper.start()
        await sweeper.stop()
        await sweeper.stop()

    async def test_a_failing_sweep_does_not_kill_the_loop(self) -> None:
        rig, returning = build(FakeSummarizer("Likes gold."))
        await talk(rig)
        go_quiet(rig)
        sweeper = make_sweeper(rig, returning, sleep=_tiny_sleep)  # pauses only a moment between sweeps
        real_idle = rig.session_rows.idle_open_sessions
        attempts = 0

        async def flaky(*args: object, **kwargs: object):  # type: ignore[no-untyped-def]
            nonlocal attempts
            attempts += 1
            if attempts == 1:
                raise ConnectionError("database blip")
            return await real_idle(*args, **kwargs)  # type: ignore[arg-type]

        rig.session_rows.idle_open_sessions = flaky  # type: ignore[method-assign,assignment]

        sweeper.start()
        for _ in range(200):
            if rig.session_rows.summaries:
                break
            await asyncio.sleep(0.001)
        await sweeper.stop()

        assert attempts >= 2
        assert len(rig.session_rows.summaries) == 1


async def _tiny_sleep(_: float) -> None:
    await asyncio.sleep(0.001)
