"""Payment requests (искания за плащане).

An engineer picks a configured project, uploads signed scans, checks the
suggested values beside the originals and confirms; the module returns one PDF
(cover plus the original pages) and a filled copy of the project's register.
"""

import asyncio
from typing import Any

_resume_task: Any = None


async def on_startup() -> None:
    """Register permissions and pick up batches a previous process left unfinished."""
    from app.modules.iskania.permissions import register_iskania_permissions

    register_iskania_permissions()

    from app.modules.iskania.jobs import resume_interrupted

    async def _resume_soon() -> None:
        # Not awaited by startup: the tables may still be being created by the
        # boot sequence, and a resume must never hold startup up.
        await asyncio.sleep(5.0)
        await resume_interrupted()

    global _resume_task
    _resume_task = asyncio.get_running_loop().create_task(_resume_soon())
