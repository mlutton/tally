"""Session keys and who may claim them. See docs/spec.md, "Functional core first"."""

from tally.core.records import (
    AgentInvocation,
    CodexContext,
    Conflict,
    Error,
    IdentityFacts,
    Insert,
    Json,
    Layout,
    SessionIdentity,
    Skip,
    Source,
    reverted_ids,
    valid_text,
)


def _escape(component: str) -> str:
    return component.replace("%", "%25").replace(":", "%3A")  # % first


def session_identity(
    source: Source, layout: Layout, facts: IdentityFacts, stored_key: str | None = None
) -> SessionIdentity | Error:
    """The key of a Claude file, main or child, or of a Codex rollout. Every other layout or source is refused.

    A Codex file whose name holds two ids, `<thread>_<rollout>`, is a reverted thread's later file. Its key
    is `thread:<thread>:<rollout>`, and the header and each usage record must name `<thread>`. A file already
    stored under another key (`stored_key`) keeps being read as any other rollout file.
    """
    if source == "codex":
        if layout.kind != "codex_rollout" or facts.agent_id is not None or facts.is_sidechain:
            return Error("INVALID_IDENTITY")
        thread = facts.thread_id if facts.thread_id is not None else facts.native_id
        parent = None if facts.parent_thread_id is None else f"thread:{_escape(facts.parent_thread_id)}"
        ids = reverted_ids(layout.file_stem)
        if ids is not None:
            key = f"thread:{_escape(ids[0])}:{_escape(ids[1])}"
            if stored_key is None or stored_key == key:
                if thread != ids[0] or not valid_text(ids[1]):  # a file name need not hold text
                    return Error("INVALID_IDENTITY")
                return SessionIdentity(key, parent)
        return SessionIdentity(f"thread:{_escape(thread)}", parent)
    if source == "claude" and layout.kind == "claude_child":
        agent = layout.agent_stem_id
        if facts.native_id != layout.parent_folder_id or facts.agent_id not in (None, agent) or not valid_text(agent):
            return Error("INVALID_IDENTITY")
        return SessionIdentity(f"agent:{_escape(facts.native_id)}:{_escape(agent)}", None)
    if source != "claude" or layout.kind != "claude_main":
        return Error("INVALID_IDENTITY")
    if facts.native_id != layout.file_stem or facts.agent_id is not None or facts.is_sidechain:
        return Error("INVALID_IDENTITY")
    return SessionIdentity(f"session:{_escape(facts.native_id)}", None)


def agree_session(established: str | None, identity: SessionIdentity) -> Error | None:
    """Refuse a record whose session key disagrees with the key the file already established."""
    if established is not None and identity.key != established:
        return Error("INVALID_IDENTITY")
    return None


def agree_parent(established: str | None, incoming: str | None) -> str | None | Error:
    """The one known parent key, or None when neither is known. Two different known keys are refused."""
    if established is None:
        return incoming
    if incoming is not None and incoming != established:
        return Error("INVALID_IDENTITY")
    return established


def claim_session(stored_file_key: str | None, file_key: str) -> Error | None:
    """Refuse a session key that another file already holds."""
    if stored_file_key is not None and stored_file_key != file_key:
        return Error("INVALID_IDENTITY")
    return None


def session_folder_level(folder_names: tuple[str, ...], session: str) -> int | None:
    """Which of a child file's folders, named nearest first, is its session folder: the topmost one named
    `session` that holds a folder named `subagents`. None when there is none.
    """
    for level in range(len(folder_names) - 1, 0, -1):
        if folder_names[level] == session and folder_names[level - 1] == "subagents":
            return level
    return None


def claude_parent_layout(layout: Layout, parent_agent_id: Json) -> Layout | None:
    """The one file that may hold the call of a Claude child's parent, or None when no file is a candidate.

    With no parentAgentId (absent or null), the session's main file. With one that is a valid value, holds
    no "/" and is not the child's own agent id, the file of that agent in the child's own folder. There is
    no fall back to the main file, and a session folder name that is not a valid value gives no candidate.
    """
    session = layout.parent_folder_id
    if not valid_text(session):
        return None
    if parent_agent_id is None:
        return Layout("claude_main", session, None, None)
    if not valid_text(parent_agent_id) or "/" in parent_agent_id or parent_agent_id == layout.agent_stem_id:
        return None
    return Layout("claude_child", f"agent-{parent_agent_id}", session, parent_agent_id)


def claude_parent(
    folder_candidate: str | None,
    sidecar_tool_use_id: str | None,
    parent_matches: tuple[AgentInvocation, ...],
) -> str | None:
    """The candidate, when exactly one distinct invocation has the sidecar's tool use id; otherwise None."""
    matched = {match for match in parent_matches if match.tool_use_id == sidecar_tool_use_id}
    return folder_candidate if len(matched) == 1 else None


def wants_parent(layout: Layout, parent_key: str | None) -> bool:
    """Whether a parent is still to be looked for: only for a Claude child with none."""
    return layout.kind == "claude_child" and parent_key is None


def accept_context(context: CodexContext, known: CodexContext | None) -> Insert | Skip | Conflict:
    """Insert the first context of a turn, skip a repeat with the same model, refuse another model."""
    if known is None:
        return Insert()
    if context.model == known.model:
        return Skip()
    return Conflict("CONFLICT")


def join_model(context: CodexContext | None) -> str | None:
    """The model of a call's turn context, or None when no context is known."""
    return None if context is None else context.model
