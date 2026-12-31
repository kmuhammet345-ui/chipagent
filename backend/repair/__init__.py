"""Closed-loop RTL bug injection and automatic diagnosis/repair engine."""

from .auto_repair import AutoRepairEngine
from .bug_injector import BugType, inject_bug

__all__ = ["AutoRepairEngine", "BugType", "inject_bug"]
