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
    """The key of a main Claude file. Every other layout or source is refused for now."""
    if source != "claude" or layout.kind != "claude_main":
        return Error("INVALID_IDENTITY")
    if facts.native_id != layout.file_stem or facts.agent_id is not None or facts.is_sidechain:
        return Error("INVALID_IDENTITY")
    return SessionIdentity(f"session:{_escape(facts.native_id)}", None)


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
