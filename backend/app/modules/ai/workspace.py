"""Workspace AI: one provider, key, model and system prompt, set by the platform owner.

When the owner has saved a configuration, every AI feature in the app uses it
for every signed-in user. Nobody else enters or sees a key.

The configuration lives in ``oe_ai_workspace_config``. Each server worker keeps
a decrypted copy in memory, because the key resolver in ``ai_client`` is
synchronous and is called from dozens of places, and refreshes it every few
seconds so a change saved through one worker reaches the others.

The same module holds the assistant's per-user memory.
"""

from __future__ import annotations

import asyncio
import functools
import logging
import os
import re
import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from sqlalchemy.ext.asyncio import AsyncSession

    from app.modules.ai.models import AIMemory, WorkspaceAIConfig

logger = logging.getLogger(__name__)

#: How often each worker re-reads the configuration from the database.
REFRESH_SECONDS = 10.0

#: Memory limits per user: stored entries, characters per entry, and how many
#: of the newest entries go into the assistant's prompt.
MEMORY_MAX_ITEMS = 200
MEMORY_MAX_CHARS = 1000
MEMORY_PROMPT_ITEMS = 60
#: Outside the chat, memory rides along with a feature's own prompt, so it is
#: held to a character budget: the newest entries that fit.
MEMORY_FEATURE_CHARS = 6000

#: Marks a system prompt that already carries the user's memory, so the
#: dispatcher never adds it twice.
MEMORY_HEADER = "## Memory"

WORKSPACE_PROMPT_HEADER = (
    "## Instructions from the workspace owner\n"
    "Follow these in every answer. If the task below asks for a specific output "
    "format (for example JSON), keep that format exactly.\n"
)


@dataclass(frozen=True)
class WorkspaceAI:
    """The decrypted configuration every AI call uses."""

    provider: str
    api_key: str
    model: str
    system_prompt: str
    memory_enabled: bool

    @property
    def keyless(self) -> bool:
        """The provider needs no stored key: it uses the server's own credentials (Bedrock)."""
        from app.modules.ai.ai_client import KEYLESS_PROVIDERS

        return self.provider in KEYLESS_PROVIDERS

    @property
    def ready(self) -> bool:
        """Whether AI calls can be made with this configuration."""
        return self.keyless or bool(self.api_key)

    def require_key(self) -> str:
        """The stored key, or "" for a keyless provider; raises when a needed key cannot be read."""
        if self.keyless:
            return self.api_key
        if not self.api_key:
            raise ValueError(
                "The workspace AI key could not be read (the server's encryption key changed). "
                "The workspace owner needs to enter it again in Settings > AI."
            )
        return self.api_key


_current: WorkspaceAI | None = None
_refresh_task: asyncio.Task[None] | None = None


def current() -> WorkspaceAI | None:
    """The workspace configuration, or None when the owner has not set one up."""
    return _current


def set_current(value: WorkspaceAI | None) -> None:
    global _current
    _current = value


PUBLIC_AI_ERROR = "AI could not complete this request. Please try again or contact your workspace administrator."


def public_error(message: str | None) -> str | None:
    """Keep upstream credentials, endpoints and model diagnostics on the server.

    Personal-provider installations retain their actionable configuration
    messages. Workspace users get operational status; the owner diagnoses the
    provider through the protected workspace connection test and server logs.
    """
    if not message or _current is None or message in _PUBLIC_MESSAGES:
        return message
    return PUBLIC_AI_ERROR


def from_row(row: WorkspaceAIConfig | None) -> WorkspaceAI | None:
    if row is None:
        return None
    from app.core.crypto import decrypt_secret

    return WorkspaceAI(
        provider=row.provider,
        api_key=(decrypt_secret(row.api_key) or "") if row.api_key else "",
        model=(row.model or "").strip(),
        system_prompt=row.system_prompt or "",
        memory_enabled=bool(row.memory_enabled),
    )


async def load_row(session: AsyncSession) -> WorkspaceAIConfig | None:
    from sqlalchemy import select

    from app.modules.ai.models import WorkspaceAIConfig

    return await session.scalar(select(WorkspaceAIConfig).order_by(WorkspaceAIConfig.created_at).limit(1))


async def refresh() -> WorkspaceAI | None:
    """Re-read the configuration from the database into this worker."""
    from app.database import async_session_factory

    async with async_session_factory() as session:
        row = await load_row(session)
    set_current(from_row(row))
    return _current


async def _refresh_forever() -> None:
    while True:
        await asyncio.sleep(REFRESH_SECONDS)
        try:
            await refresh()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.warning("Workspace AI refresh failed; keeping the last settings", exc_info=True)


async def start() -> None:
    """Load the configuration now and keep it fresh for the life of the worker."""
    global _refresh_task
    try:
        await refresh()
    except Exception:
        logger.warning("Workspace AI could not be loaded at startup; retrying in the background", exc_info=True)
    if _refresh_task is None or _refresh_task.done():
        _refresh_task = asyncio.get_running_loop().create_task(_refresh_forever(), name="workspace-ai-refresh")


async def stop() -> None:
    """Finish the refresh worker before its database and event loop shut down."""
    global _refresh_task
    task = _refresh_task
    try:
        if task is not None:
            task.cancel()
            try:
                await task
            except asyncio.CancelledError:
                pass
    finally:
        if _refresh_task is task:
            _refresh_task = None
        set_current(None)


# ── Who may change it ────────────────────────────────────────────────────────


def owner_user_ids() -> set[uuid.UUID]:
    """Explicit, immutable account IDs allowed to manage this installation's AI.

    Missing configuration grants nobody access. Email addresses cannot
    establish ownership: a staff administrator can erase an account and
    recreate its email address, but cannot choose the new account's UUID.

    Entries are separated by commas or whitespace, and an empty one is not an
    entry (AUD-107). The whole list used to be dropped when any part of it
    failed to parse, so a trailing comma, ``", "`` between two IDs, or one
    mistyped entry left the installation with no owner at all and nobody able
    to reach the AI settings. A part that is not a UUID can never match an
    account, so honouring the others grants nothing more; it is skipped and
    named in the log, once per configured value.
    """
    return set(_parse_owner_ids(os.environ.get("PLATFORM_OWNER_USER_IDS", "")))


@functools.lru_cache(maxsize=8)
def _parse_owner_ids(raw: str) -> frozenset[uuid.UUID]:
    ids: set[uuid.UUID] = set()
    rejected = 0
    for part in re.split(r"[\s,]+", raw.strip()):
        if not part:
            continue
        try:
            ids.add(uuid.UUID(part))
        except ValueError:
            rejected += 1
    if rejected:
        # The count only: a mistyped entry can be a fragment of a real ID.
        logger.warning(
            "PLATFORM_OWNER_USER_IDS: %d entr%s not an account UUID and grant%s nothing; %d owner ID(s) in effect.",
            rejected,
            "y is" if rejected == 1 else "ies are",
            "s" if rejected == 1 else "",
            len(ids),
        )
    return frozenset(ids)


async def is_owner(session: AsyncSession, payload: dict[str, Any]) -> bool:
    """Require an allowlisted, active administrator from the live database.

    Token role/email claims and the legacy email setting confer no ownership.
    The first administrator still registers through the private bootstrap;
    the operator then pins that account ID before enabling public access.
    """
    try:
        user_id = uuid.UUID(str(payload.get("sub")))
    except (TypeError, ValueError):
        return False
    return await is_owner_user(session, user_id)


async def is_owner_user(session: AsyncSession, user_id: str | uuid.UUID) -> bool:
    """Resolve owner access for services whose caller is a user ID, not a JWT."""
    try:
        uid = uuid.UUID(str(user_id))
    except (TypeError, ValueError):
        return False
    if uid not in owner_user_ids():
        return False

    from app.core.permissions import Role, _resolve_role
    from app.modules.users.models import User

    user = await session.get(User, uid)
    return bool(user and user.is_active and user.deleted_at is None and _resolve_role(user.role) == Role.ADMIN)


async def may_see_runtime(session: AsyncSession, user_id: str | uuid.UUID | None) -> bool:
    """Whether this caller may be told which provider and model serve them.

    Without Workspace AI each user brings their own provider, so the answer is
    theirs to see. Under Workspace AI the choice is the owner's, and nobody
    else is shown it, in a response or in anything stored for others to read.
    """
    if _current is None:
        return True
    return user_id is not None and await is_owner_user(session, user_id)


#: Shown instead of a configuration hint when the workspace model cannot do
#: what was asked. Names no provider or model, and sends the reader to the
#: person who can change it.
WORKSPACE_NO_VISION = (
    "The workspace AI model cannot read images. Ask your workspace administrator to choose a vision-capable model."
)

#: Messages written for workspace users, which :func:`public_error` passes on
#: as they are instead of replacing them with :data:`PUBLIC_AI_ERROR`.
_PUBLIC_MESSAGES: frozenset[str] = frozenset({PUBLIC_AI_ERROR, WORKSPACE_NO_VISION})


# ── System prompt ────────────────────────────────────────────────────────────


def with_workspace_instructions(system: str | None) -> str:
    """Put the owner's system prompt in front of a feature's own system prompt."""
    system = system or ""
    ws = _current
    text = ws.system_prompt.strip() if ws else ""
    if not text:
        return system
    block = f"{WORKSPACE_PROMPT_HEADER}{text}\n\n"
    if system.startswith(block):
        return system
    return block + system


# ── Memory ───────────────────────────────────────────────────────────────────


def memory_enabled() -> bool:
    """Memory is on unless the owner turned it off."""
    ws = _current
    return ws.memory_enabled if ws is not None else True


async def list_memories(session: AsyncSession, user_id: uuid.UUID, limit: int | None = None) -> list[AIMemory]:
    """A user's memories, newest first."""
    from sqlalchemy import select

    from app.modules.ai.models import AIMemory

    stmt = select(AIMemory).where(AIMemory.user_id == user_id).order_by(AIMemory.created_at.desc())
    if limit:
        stmt = stmt.limit(limit)
    return list((await session.scalars(stmt)).all())


async def add_memory(session: AsyncSession, user_id: uuid.UUID, content: str, source: str = "user") -> AIMemory:
    """Store one memory. An identical existing memory is returned instead of a duplicate."""
    from sqlalchemy import delete, func, select

    from app.modules.ai.models import AIMemory

    text = " ".join((content or "").split())[:MEMORY_MAX_CHARS]
    if not text:
        raise ValueError("Memory text is empty.")
    existing = await session.scalar(select(AIMemory).where(AIMemory.user_id == user_id, AIMemory.content == text))
    if existing is not None:
        return existing
    memory = AIMemory(user_id=user_id, content=text, source=source)
    session.add(memory)
    await session.flush()

    count = await session.scalar(select(func.count()).select_from(AIMemory).where(AIMemory.user_id == user_id))
    if count and count > MEMORY_MAX_ITEMS:
        oldest = (
            select(AIMemory.id)
            .where(AIMemory.user_id == user_id)
            .order_by(AIMemory.created_at)
            .limit(count - MEMORY_MAX_ITEMS)
        )
        await session.execute(delete(AIMemory).where(AIMemory.id.in_(oldest)))
    return memory


async def delete_memory(session: AsyncSession, user_id: uuid.UUID, memory_id: uuid.UUID) -> bool:
    from sqlalchemy import delete

    from app.modules.ai.models import AIMemory

    result = await session.execute(delete(AIMemory).where(AIMemory.id == memory_id, AIMemory.user_id == user_id))
    return bool(result.rowcount)


async def clear_memories(session: AsyncSession, user_id: uuid.UUID) -> int:
    from sqlalchemy import delete

    from app.modules.ai.models import AIMemory

    result = await session.execute(delete(AIMemory).where(AIMemory.user_id == user_id))
    return int(result.rowcount or 0)


def memory_prompt_block(memories: list[AIMemory]) -> str:
    """The part of the chat prompt that tells the assistant what it remembers."""
    lines = [f"- {m.content}" for m in memories if m.content]
    intro = (
        f"\n\n{MEMORY_HEADER}\n"
        "You can remember things about this user between conversations. When they ask you "
        "to remember something, or tell you a lasting preference or fact about themselves or "
        "their work, call `save_memory` with one short sentence. Do not save passwords, keys, "
        "or one-off details of the current task."
    )
    if not lines:
        return intro + "\nYou have nothing saved about this user yet."
    return intro + "\nWhat you remember about this user (newest first):\n" + "\n".join(lines)


def memory_context_block(memories: list[AIMemory], *, budget: int = MEMORY_FEATURE_CHARS) -> str:
    """What a feature other than the chat is told the user asked it to remember.

    Read-only: these features cannot save. The entries are the user's own, so
    the model is told to use them to fit the answer and not to repeat them,
    because what it writes may be stored or seen by others on the project.
    """
    lines: list[str] = []
    used = 0
    for m in memories:
        text = (m.content or "").strip()
        if not text:
            continue
        if used + len(text) > budget:
            break
        lines.append(f"- {text}")
        used += len(text)
    if not lines:
        return ""
    return (
        f"\n\n{MEMORY_HEADER}\n"
        "The person you are working for asked the assistant to remember these about "
        "them and their work (newest first). Use them where they apply to this task, "
        "for example their preferences, standards or region. They are private to this "
        "person: do not quote or list them in your answer, and if the task asks for a "
        "specific output format, keep that format exactly.\n" + "\n".join(lines)
    )


async def with_user_memory(system: str, user_id: uuid.UUID | str | None) -> str:
    """Add ``user_id``'s memory to a feature's system prompt, when the owner allows it.

    Returns ``system`` unchanged when memory is off, there is no user, the
    prompt already carries memory (the chat builds its own), the user has
    saved nothing, or the memory cannot be read: a feature never fails because
    of it. Reads in its own session so it can run from any call path.
    """
    system = system or ""
    if user_id is None or not memory_enabled() or MEMORY_HEADER in system:
        return system
    try:
        uid = user_id if isinstance(user_id, uuid.UUID) else uuid.UUID(str(user_id))
    except ValueError:
        return system
    try:
        from app.database import async_session_factory

        async with async_session_factory() as session:
            memories = await list_memories(session, uid, limit=MEMORY_PROMPT_ITEMS)
    except Exception:
        logger.warning("workspace: could not load memories for %s", uid, exc_info=True)
        return system
    return system + memory_context_block(memories)
