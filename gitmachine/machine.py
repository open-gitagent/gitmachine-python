"""Abstract base class for sandbox machine providers."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .types import ExecuteOptions, ExecutionResult, MachineState


class Machine(ABC):
    """Abstract machine interface.

    Any VM provider (E2B, Fly, bare metal) implements this contract so that
    :class:`GitMachine` can orchestrate git-aware sessions on top of it.
    """

    @property
    @abstractmethod
    def id(self) -> str | None:
        """Return the provider-specific machine / sandbox ID, or ``None`` if not started."""
        ...

    @property
    @abstractmethod
    def state(self) -> MachineState:
        """Return the current lifecycle state."""
        ...

    # -- Lifecycle ------------------------------------------------------------

    @abstractmethod
    async def start(self) -> None: ...

    @abstractmethod
    async def pause(self) -> None: ...

    @abstractmethod
    async def resume(self) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    # -- Execution ------------------------------------------------------------

    @abstractmethod
    async def execute(
        self,
        command: str,
        options: ExecuteOptions | None = None,
    ) -> ExecutionResult: ...

    # -- Filesystem -----------------------------------------------------------

    @abstractmethod
    async def read_file(self, path: str) -> str: ...

    @abstractmethod
    async def write_file(self, path: str, content: str | bytes) -> None: ...

    @abstractmethod
    async def list_files(self, path: str) -> list[str]: ...
