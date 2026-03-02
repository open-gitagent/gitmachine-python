"""GitMachine -- git-aware sandboxed VM orchestration for AI agents."""

from .types import (
    MachineState,
    ExecutionResult,
    LogEntry,
    ExecuteOptions,
    RunOptions,
    OnOutput,
    OnExit,
    OnEvent,
)
from .machine import Machine
from .e2b_machine import E2BMachine
from .git_machine import GitMachine, GitIdentity, LifecycleHook

__all__ = [
    # Core
    "Machine",
    "E2BMachine",
    "GitMachine",
    # Types / data
    "MachineState",
    "ExecutionResult",
    "LogEntry",
    "GitIdentity",
    # Options
    "ExecuteOptions",
    "RunOptions",
    # Callbacks
    "OnOutput",
    "OnExit",
    "OnEvent",
    "LifecycleHook",
]
