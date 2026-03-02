"""Types and data structures for GitMachine."""

from __future__ import annotations

import enum
import time
from dataclasses import dataclass, field
from typing import Any, Callable, Awaitable, TypedDict, Union


class MachineState(enum.Enum):
    """Lifecycle state of a Machine."""

    IDLE = "idle"
    RUNNING = "running"
    PAUSED = "paused"
    STOPPED = "stopped"


@dataclass
class ExecutionResult:
    """Result of executing a command in a sandbox."""

    exit_code: int
    stdout: str
    stderr: str


@dataclass
class LogEntry:
    """Recorded command execution with its result."""

    command: str
    result: ExecutionResult
    timestamp: float = field(default_factory=time.time)


# ---------------------------------------------------------------------------
# Callback type aliases
# ---------------------------------------------------------------------------

OnOutput = Callable[[str], Union[None, Awaitable[None]]]
"""Called with each chunk of stdout or stderr output."""

OnExit = Callable[[int], Union[None, Awaitable[None]]]
"""Called when a process exits with its exit code."""

OnEvent = Callable[[str, dict[str, Any]], Union[None, Awaitable[None]]]
"""Called on lifecycle events with event name and data dict."""


# ---------------------------------------------------------------------------
# Option dicts
# ---------------------------------------------------------------------------


class ExecuteOptions(TypedDict, total=False):
    """Options for Machine.execute()."""

    cwd: str
    env: dict[str, str]
    timeout: int
    on_stdout: OnOutput
    on_stderr: OnOutput


class RunOptions(TypedDict, total=False):
    """Options for GitMachine.run()."""

    cwd: str
    env: dict[str, str]
    timeout: int
    on_stdout: OnOutput
    on_stderr: OnOutput
    on_exit: OnExit
