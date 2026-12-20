"""Coded refusals: ``{code, message, params}``, the shape the frontend translates.

The screen shows its own text for ``api_errors.<code>`` and falls back to the
English ``message`` only for a code it has no text for.
"""

from __future__ import annotations

from typing import Any

from fastapi import HTTPException


def refuse(status_code: int, code: str, message: str, **params: Any) -> HTTPException:
    return HTTPException(
        status_code=status_code,
        detail={"code": f"iskania_{code}", "message": message, "params": {k: str(v) for k, v in params.items()}},
    )
