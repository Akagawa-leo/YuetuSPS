"""Offline, stdlib-only assessment pipeline for YuetuSPS P1.

Entry point: ``python -m assessment.cli``.
"""

from .contracts import (
    CONTRACT_VERSION,
    ENGINE_VERSION,
    REPORT_SCHEMA_VERSION,
    RULES_VERSION,
    SCHEMA_VERSION,
)

__all__ = [
    "SCHEMA_VERSION",
    "REPORT_SCHEMA_VERSION",
    "CONTRACT_VERSION",
    "ENGINE_VERSION",
    "RULES_VERSION",
]
