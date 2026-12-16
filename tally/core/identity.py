"""Session keys and who may claim them. See docs/spec.md, "Functional core first"."""

from tally.core.records import (
    AgentInvocation,
    CodexContext,
    Error,
    IdentityFacts,
    Layout,
    SessionIdentity,
    Source,
)


def _escape(component: str) -> str:
    return component.replace("%", "%25").replace(":", "%3A")  # % first


def session_identity(source: Source, layout: Layout, facts: IdentityFacts) -> SessionIdentity | Error:
    """The key of a main Claude file or of a Codex rollout. Every other layout or source is refused."""
    if source == "codex":
        if layout.kind != "codex_rollout" or facts.agent_id is not None or facts.is_sidechain:
            return Error("INVALID_IDENTITY")
        thread = facts.thread_id if facts.thread_id is not None else facts.native_id
        # The parent key stays None: an explicit `parent_thread_id` gives the optional parent key, and
        # the parent key is stored by a later task, the one that joins Codex context to calls (`codex-context`).
        return SessionIdentity(f"thread:{_escape(thread)}", None)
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


def claim_session(stored_file_key: str | None, file_key: str) -> Error | None:
    """Refuse a session key that another file already holds."""
    if stored_file_key is not None and stored_file_key != file_key:
        return Error("INVALID_IDENTITY")
    return None


def claude_parent(
    folder_candidate: str | None,
    sidecar_tool_use_id: str | None,
    parent_matches: tuple[AgentInvocation, ...],
) -> str | None:
    """Not yet implemented: no frame path calls it."""
    return None


def join_model(context: CodexContext | None) -> str | None:
    """Not yet implemented: no frame path calls it."""
    return None
