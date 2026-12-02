"""Tests for cache-friendly prompt construction."""

from __future__ import annotations

import datetime as datetime_module
import re
from datetime import datetime as real_datetime
from importlib.resources import files as pkg_files
from pathlib import Path

import pytest

from jenny.agent.context import ContextBuilder

pytestmark = pytest.mark.usefixtures("_configure_jenny_workspace")


class _FakeDatetime(real_datetime):
    current = real_datetime(2026, 2, 24, 13, 59)

    @classmethod
    def now(cls, tz=None):  # type: ignore[override]
        return cls.current


def _make_workspace(tmp_path: Path) -> Path:
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True)
    return workspace


def test_bootstrap_files_are_backed_by_templates() -> None:
    template_dir = pkg_files("jenny") / "templates"

    for filename in ContextBuilder.BOOTSTRAP_FILES:
        assert (template_dir / filename).is_file(), f"missing bootstrap template: {filename}"


def test_system_prompt_stays_stable_when_clock_changes(tmp_path, monkeypatch) -> None:
    """System prompt should not change just because wall clock minute changes."""
    monkeypatch.setattr(datetime_module, "datetime", _FakeDatetime)

    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    _FakeDatetime.current = real_datetime(2026, 2, 24, 13, 59)
    prompt1 = builder.build_system_prompt()

    _FakeDatetime.current = real_datetime(2026, 2, 24, 14, 0)
    prompt2 = builder.build_system_prompt()

    assert prompt1 == prompt2


def test_system_prompt_reflects_the_current_memory_contract(tmp_path) -> None:
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    prompt = builder.build_system_prompt()

    assert "memory/history.jsonl" in prompt
    assert "memory/wiki/ (long-term notes that belong to no notebook)" in prompt
    assert "MEMORY.md" not in prompt.split("# Active Skills")[0]
    assert "memory/HISTORY.md" not in prompt
    assert "write important facts here" not in prompt


def test_runtime_context_is_separate_untrusted_user_message(tmp_path) -> None:
    """Runtime metadata should be merged with the user message."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    messages = builder.build_messages(
        history=[],
        current_message="Return exactly: OK",
        channel="internal",
        chat_id="direct",
    )

    assert messages[0]["role"] == "system"
    assert "## Current Session" not in messages[0]["content"]

    # Runtime context is now merged with user message into a single message
    assert messages[-1]["role"] == "user"
    user_content = messages[-1]["content"]
    assert isinstance(user_content, str)
    assert ContextBuilder._RUNTIME_CONTEXT_TAG in user_content
    assert "Current Time:" in user_content
    assert "Channel: internal" in user_content
    assert "Chat ID: direct" in user_content
    assert "Return exactly: OK" in user_content


def test_runtime_context_appended_after_user_content(tmp_path) -> None:
    """User content must precede runtime context for prompt-cache prefix stability."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    messages = builder.build_messages(
        history=[],
        current_message="hello world",
        channel="internal",
        chat_id="direct",
    )

    content = messages[-1]["content"]
    user_pos = content.find("hello world")
    tag_pos = content.find(ContextBuilder._RUNTIME_CONTEXT_TAG)
    assert user_pos < tag_pos, "user content must precede runtime context for prefix stability"


def test_runtime_context_includes_sender_id_when_provided(tmp_path) -> None:
    """Sender ID should be included in runtime context when provided."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    messages = builder.build_messages(
        history=[],
        current_message="Return exactly: OK",
        channel="internal",
        chat_id="direct",
        sender_id="user-12345",
    )

    user_content = messages[-1]["content"]
    assert isinstance(user_content, str)
    assert "Sender ID: user-12345" in user_content


def test_runtime_context_excludes_sender_id_when_not_provided(tmp_path) -> None:
    """Sender ID should not be present in runtime context when not provided."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    messages = builder.build_messages(
        history=[],
        current_message="Return exactly: OK",
        channel="internal",
        chat_id="direct",
        sender_id=None,
    )

    user_content = messages[-1]["content"]
    assert isinstance(user_content, str)
    assert "Sender ID:" not in user_content


def test_unprocessed_history_injected_into_system_prompt(tmp_path) -> None:
    """Entries in history.jsonl not yet consumed by Dream appear with timestamps."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    builder.memory.append_history("User asked about weather in Tokyo")
    builder.memory.append_history("Agent fetched forecast via web_search")

    prompt = builder.build_system_prompt()
    assert "# Recent History" in prompt
    assert "User asked about weather in Tokyo" in prompt
    assert "Agent fetched forecast via web_search" in prompt
    assert re.search(r"\[\d{4}-\d{2}-\d{2} \d{2}:\d{2}\]", prompt)


def test_recent_history_injection_unified_excludes_cron_internals(tmp_path) -> None:
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    builder.memory.append_history("unified user history", session_key="unified:default")
    builder.memory.append_history("channel user history", session_key="websocket:chat-1")
    builder.memory.append_history("cron internal history", session_key="cron:job-1")

    prompt = builder.build_system_prompt(
        session_key="unified:default",
    )

    # Una conversazione dell'utente non ha più il blocco «Recent History»: ha
    # il proprio riassunto e il diario. Il lavoro interno sì (test qui sotto).
    assert "# Recent History" not in prompt
    assert "cron internal history" not in prompt


def test_cron_recent_history_can_see_own_history_and_unified_context(tmp_path) -> None:
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    builder.memory.append_history("unified user history", session_key="unified:default")
    builder.memory.append_history("own cron history", session_key="cron:job-1")
    builder.memory.append_history("other cron history", session_key="cron:job-2")

    prompt = builder.build_system_prompt(
        session_key="cron:job-1",
    )

    assert "unified user history" in prompt
    assert "own cron history" in prompt
    assert "other cron history" not in prompt


def test_recent_history_capped_at_max(tmp_path) -> None:
    """Only the most recent _MAX_RECENT_HISTORY entries are injected."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    for i in range(builder._MAX_RECENT_HISTORY + 20):
        builder.memory.append_history(f"entry-{i}")

    prompt = builder.build_system_prompt()
    assert "entry-0" not in prompt
    assert "entry-19" not in prompt
    assert f"entry-{builder._MAX_RECENT_HISTORY + 19}" in prompt


def test_recent_history_truncated_at_max_tokens(tmp_path) -> None:
    """Recent History section must be truncated to _MAX_HISTORY_TOKENS."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    big_entry = "word " * (builder._MAX_HISTORY_TOKENS + 5_000)
    builder.memory.append_history(big_entry)

    prompt = builder.build_system_prompt()
    history_section = prompt.split("# Recent History\n\n", 1)
    assert len(history_section) == 2

    assert len(history_section[1]) <= builder._MAX_HISTORY_TOKENS * 4 + 100


def test_recent_history_over_budget_keeps_the_newest_entries(tmp_path) -> None:
    """Oltre il tetto restano le voci **nuove**.

    Il taglio era sul testo intero, dalla fine: sopra il budget il blocco teneva
    le voci più vecchie e buttava proprio quelle appena scritte, cioè la parte che
    il blocco esiste per portare.
    """
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)
    for i in range(50):
        builder.memory.append_history(f"entry-{i:02d} " + "x" * 1000)

    prompt = builder.build_system_prompt()
    section = prompt.split("# Recent History\n\n", 1)[1].split("\n\n---\n\n", 1)[0]

    assert "entry-49" in section
    assert "entry-00" not in section
    assert len(section) <= builder._MAX_HISTORY_TOKENS * 4 + 100
    # Le voci che restano sono intere, e in ordine.
    kept = re.findall(r"entry-(\d\d) (x+)", section)
    assert all(len(xs) == 1000 for _, xs in kept)
    assert [int(n) for n, _ in kept] == sorted(int(n) for n, _ in kept)
    assert int(kept[-1][0]) == 49


def test_no_recent_history_when_dream_has_processed_all(tmp_path) -> None:
    """If Dream has consumed everything, no Recent History section should appear."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    cursor = builder.memory.append_history("already processed entry")
    builder.memory.set_last_dream_cursor(cursor)

    prompt = builder.build_system_prompt()
    assert "# Recent History" not in prompt


def test_partial_dream_processing_shows_only_remainder(tmp_path) -> None:
    """When Dream has processed some entries, only the unprocessed ones appear."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    builder.memory.append_history("old conversation about Python")
    c2 = builder.memory.append_history("old conversation about Rust")
    builder.memory.append_history("recent question about Docker")
    builder.memory.append_history("recent question about K8s")

    builder.memory.set_last_dream_cursor(c2)

    prompt = builder.build_system_prompt()
    assert "# Recent History" in prompt
    assert "old conversation about Python" not in prompt
    assert "old conversation about Rust" not in prompt
    assert "recent question about Docker" in prompt
    assert "recent question about K8s" in prompt


def test_execution_rules_in_system_prompt(tmp_path) -> None:
    """Execution rules should appear in the system prompt via default SOUL.md."""
    from jenny.utils.helpers import sync_workspace_templates

    workspace = _make_workspace(tmp_path)
    sync_workspace_templates(workspace, silent=True)
    builder = ContextBuilder(workspace)

    prompt = builder.build_system_prompt()
    assert "single-step tasks" in prompt
    assert "multi-step tasks" in prompt
    assert "Read before you write" in prompt
    assert "verify the result" in prompt


def test_identity_has_no_behavioral_instructions(tmp_path) -> None:
    """Identity template should not contain behavioral rules or hardcoded name."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    identity = builder._get_identity(channel=None)
    assert "You are jenny" not in identity
    assert "Act, don't narrate" not in identity
    assert "Execution Rules" not in identity


def test_system_prompt_does_not_warn_about_message_time_markers(tmp_path) -> None:
    """Parroting is prevented by not annotating assistant turns in history;
    no prompt-level warning about ``[Message Time: ...]`` is needed."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    prompt = builder.build_system_prompt()

    assert "Message Time" not in prompt


def test_default_soul_template_contains_execution_rules() -> None:
    """Default SOUL.md template must contain execution rules with act/plan layering."""
    soul = (pkg_files("jenny") / "templates" / "SOUL.md").read_text(encoding="utf-8")
    assert "## Execution Rules" in soul
    assert "single-step tasks" in soul
    assert "multi-step tasks" in soul


def test_build_messages_passes_channel_to_system_prompt(tmp_path) -> None:
    """build_messages should pass channel through to build_system_prompt."""
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)
    seen: list[str | None] = []
    real = builder.build_system_prompt

    def spy(*args, **kwargs):
        seen.append(kwargs.get("channel"))
        return real(*args, **kwargs)

    builder.build_system_prompt = spy  # type: ignore[method-assign]
    builder.build_messages(
        history=[], current_message="hi",
        channel="websocket", chat_id="123",
    )
    assert seen == ["websocket"]


def test_system_prompt_keeps_message_tool_out_of_current_chat_replies(tmp_path) -> None:
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    prompt = builder.build_system_prompt(channel="websocket")

    assert "Do not use the 'message' tool for normal replies in the current chat" in prompt
    assert "Wait for the tool results, then answer once" in prompt


def test_subagent_result_does_not_create_consecutive_assistant_messages(tmp_path) -> None:
    workspace = _make_workspace(tmp_path)
    builder = ContextBuilder(workspace)

    messages = builder.build_messages(
        history=[{"role": "assistant", "content": "previous result"}],
        current_message="subagent result",
        channel="internal",
        chat_id="direct",
        current_role="assistant",
    )

    for left, right in zip(messages, messages[1:]):
        assert not (left.get("role") == right.get("role") == "assistant")


def test_always_skills_excluded_from_skills_index(tmp_path) -> None:
    """Always skills should appear in Active Skills but NOT in the skills index."""
    workspace = _make_workspace(tmp_path)
    from jenny.utils.helpers import sync_workspace_templates

    sync_workspace_templates(workspace, silent=True)
    builder = ContextBuilder(workspace)

    prompt = builder.build_system_prompt()

    # memory skill should be in Active Skills section
    assert "# Active Skills" in prompt
    assert "### Skill: memory" in prompt

    # memory skill should NOT appear in the skills index
    skills_section = prompt.split("# Skills\n", 1)
    if len(skills_section) > 1:
        index_text = skills_section[1].split("\n\n---")[0]
        assert "**memory**" not in index_text


def test_template_memory_md_is_skipped(tmp_path) -> None:
    """MEMORY.md matching the bundled template should not inject the Memory section."""
    workspace = _make_workspace(tmp_path)
    from jenny.utils.helpers import sync_workspace_templates
    sync_workspace_templates(workspace, silent=True)

    builder = ContextBuilder(workspace)
    prompt = builder.build_system_prompt()

    # The "# Memory\n\n## Long-term Memory" block is produced only by
    # build_system_prompt() when MEMORY.md is injected.  The memory skill
    # also contains "# Memory" but is followed by "## Structure", not
    # "## Long-term Memory".
    assert "# Memory\n\n## Long-term Memory" not in prompt
    assert "This file is automatically updated by jenny" not in prompt


def test_a_filled_memory_md_is_no_longer_injected(tmp_path) -> None:
    """Dal 27/11/2026 gli appunti di ``MEMORY.md`` sono pagine della chat
    principale: il file non entra più nel prompt."""
    workspace = _make_workspace(tmp_path)
    from jenny.utils.helpers import sync_workspace_templates
    sync_workspace_templates(workspace, silent=True)

    (workspace / "memory" / "MEMORY.md").write_text(
        "# Long-term Memory\n\nUser prefers dark mode.\n", encoding="utf-8"
    )

    prompt = ContextBuilder(workspace).build_system_prompt()

    assert "## Long-term Memory" not in prompt
    assert "User prefers dark mode" not in prompt


def test_identity_forbids_guessing_gender(tmp_path) -> None:
    """Jenny non indovina il genere di nessuno: in italiano «sei esausta» lo decide al posto
    dell'utente (banco «Come sto», 02/12/2026: «da sola», «sfinita» a chi non l'aveva detto).
    La regola sta nell'identità perché vale in ogni chat, dal primo messaggio, prima di
    qualsiasi skill."""
    workspace = _make_workspace(tmp_path)
    identity = ContextBuilder(workspace)._get_identity(channel=None)
    assert "Do not guess anyone's gender" in identity
    assert "USER.md say it" in identity
