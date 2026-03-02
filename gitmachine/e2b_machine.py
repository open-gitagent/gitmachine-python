"""E2B sandbox implementation of the Machine interface."""

from __future__ import annotations

import os
from typing import Any

from e2b import AsyncSandbox, CommandExitException

from .machine import Machine
from .types import ExecuteOptions, ExecutionResult, MachineState


class E2BMachine(Machine):
    """Concrete :class:`Machine` backed by an `E2B <https://e2b.dev>`_ sandbox.

    Parameters
    ----------
    api_key:
        E2B API key. Falls back to the ``E2B_API_KEY`` environment variable.
    template:
        Sandbox template name. Default ``"base"``.
    timeout:
        Sandbox lifetime in **seconds**. Default ``300`` (5 min).
    envs:
        Environment variables injected into every sandbox session.
    metadata:
        Arbitrary key/value metadata attached to the sandbox.
    """

    def __init__(
        self,
        *,
        api_key: str | None = None,
        template: str = "base",
        timeout: int = 300,
        envs: dict[str, str] | None = None,
        metadata: dict[str, str] | None = None,
    ) -> None:
        self._sandbox: AsyncSandbox | None = None
        self._sandbox_id: str | None = None
        self._state = MachineState.IDLE
        self._api_key = api_key or os.environ.get("E2B_API_KEY", "")
        self._template = template
        self._timeout = timeout
        self._envs = envs or {}
        self._metadata = metadata or {}

    # -- Properties -----------------------------------------------------------

    @property
    def id(self) -> str | None:
        return self._sandbox_id

    @property
    def state(self) -> MachineState:
        return self._state

    # -- Class methods --------------------------------------------------------

    @classmethod
    async def connect(
        cls,
        sandbox_id: str,
        *,
        api_key: str | None = None,
        template: str = "base",
        timeout: int = 300,
        envs: dict[str, str] | None = None,
        metadata: dict[str, str] | None = None,
    ) -> "E2BMachine":
        """Reconnect to an already-running E2B sandbox by its ID."""
        machine = cls(
            api_key=api_key,
            template=template,
            timeout=timeout,
            envs=envs,
            metadata=metadata,
        )
        machine._sandbox_id = sandbox_id
        machine._sandbox = await AsyncSandbox.connect(
            sandbox_id,
            api_key=machine._api_key,
        )
        machine._state = MachineState.RUNNING
        return machine

    # -- Lifecycle ------------------------------------------------------------

    async def start(self) -> None:
        if self._state == MachineState.RUNNING:
            return

        self._sandbox = await AsyncSandbox.create(
            self._template,
            api_key=self._api_key,
            timeout=self._timeout,
            envs=self._envs,
            metadata=self._metadata,
        )
        self._sandbox_id = self._sandbox.sandbox_id
        self._state = MachineState.RUNNING

    async def pause(self) -> None:
        if self._state != MachineState.RUNNING or self._sandbox is None:
            return

        # E2B v1 has no native pause -- we disconnect but keep the sandbox
        # alive.  The sandbox continues running until its timeout expires.
        self._sandbox = None
        self._state = MachineState.PAUSED

    async def resume(self) -> None:
        if self._state != MachineState.PAUSED or self._sandbox_id is None:
            return

        self._sandbox = await AsyncSandbox.connect(
            self._sandbox_id,
            api_key=self._api_key,
        )
        self._state = MachineState.RUNNING

    async def stop(self) -> None:
        if self._state == MachineState.STOPPED:
            return

        if self._state == MachineState.PAUSED and self._sandbox_id:
            # Reconnect so we can kill it properly.
            self._sandbox = await AsyncSandbox.connect(
                self._sandbox_id,
                api_key=self._api_key,
            )

        if self._sandbox is not None:
            await self._sandbox.kill()
            self._sandbox = None

        self._sandbox_id = None
        self._state = MachineState.STOPPED

    # -- Execution ------------------------------------------------------------

    async def execute(
        self,
        command: str,
        options: ExecuteOptions | None = None,
    ) -> ExecutionResult:
        sandbox = self._require_sandbox()
        opts = options or {}

        try:
            result = await sandbox.commands.run(
                command,
                cwd=opts.get("cwd"),
                envs=opts.get("env"),
                timeout=opts.get("timeout"),
                on_stdout=opts.get("on_stdout"),
                on_stderr=opts.get("on_stderr"),
            )
            return ExecutionResult(
                exit_code=result.exit_code,
                stdout=result.stdout,
                stderr=result.stderr,
            )
        except CommandExitException as exc:
            # E2B throws on non-zero exit codes.  We return the result
            # instead so callers decide what non-zero means.
            return ExecutionResult(
                exit_code=exc.exit_code,
                stdout=exc.stdout,
                stderr=exc.stderr,
            )

    # -- Filesystem -----------------------------------------------------------

    async def read_file(self, path: str) -> str:
        return await self._require_sandbox().files.read(path)

    async def write_file(self, path: str, content: str | bytes) -> None:
        await self._require_sandbox().files.write(path, content)

    async def list_files(self, path: str) -> list[str]:
        entries = await self._require_sandbox().files.list(path)
        return [e.name for e in entries]

    # -- E2B-specific API -----------------------------------------------------

    def get_sandbox(self) -> AsyncSandbox:
        """Return the raw ``AsyncSandbox`` instance for direct SDK access."""
        return self._require_sandbox()

    def get_sandbox_id(self) -> str | None:
        """Return the current sandbox ID, or ``None``."""
        return self._sandbox_id

    async def set_timeout(self, timeout: int) -> None:
        """Extend sandbox timeout (in **seconds**)."""
        await self._require_sandbox().set_timeout(timeout)

    async def get_info(self) -> dict[str, Any]:
        """Return sandbox metadata / info dict."""
        info = await self._require_sandbox().get_info()
        return vars(info)

    async def make_dir(self, path: str) -> None:
        """Create a directory inside the sandbox."""
        await self._require_sandbox().files.make_dir(path)

    async def remove(self, path: str) -> None:
        """Remove a file or directory inside the sandbox."""
        await self._require_sandbox().files.remove(path)

    async def exists(self, path: str) -> bool:
        """Check whether a path exists inside the sandbox."""
        return await self._require_sandbox().files.exists(path)

    async def is_running(self) -> bool:
        """Check whether the sandbox is still alive."""
        if self._sandbox is None:
            return False
        return await self._sandbox.is_running()

    def get_host(self, port: int) -> str:
        """Return the host address for a given sandbox port."""
        return self._require_sandbox().get_host(port)

    # -- Internal -------------------------------------------------------------

    def _require_sandbox(self) -> AsyncSandbox:
        if self._sandbox is None:
            raise RuntimeError(
                f"Machine is {self._state.value} -- call start() or resume() first"
            )
        return self._sandbox
