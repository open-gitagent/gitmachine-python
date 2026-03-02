"""GitMachine -- git-aware lifecycle wrapper around any Machine."""

from __future__ import annotations

import re
import time
from typing import Any, Awaitable, Callable, Union

from .machine import Machine
from .types import ExecutionResult, LogEntry, MachineState, RunOptions


LifecycleHook = Callable[["GitMachine"], Union[None, Awaitable[None]]]
"""Callback invoked at lifecycle transitions (start, pause, resume, end)."""


class GitIdentity:
    """Git author identity used for commits inside the sandbox."""

    def __init__(
        self,
        name: str = "GitMachine",
        email: str = "gitagent@machine",
        avatar_url: str | None = None,
    ) -> None:
        self.name = name
        self.email = email
        self.avatar_url = avatar_url


class GitMachine:
    """Wraps any :class:`Machine` with git lifecycle management.

    Clones a repository on start, auto-commits on pause/stop, and persists
    sessions as git branches.

    Parameters
    ----------
    machine:
        The underlying VM / sandbox provider.
    repository:
        HTTPS git repository URL.
    token:
        Personal access token for git authentication.
    identity:
        Git author identity for commits.
    on_start:
        Called after clone + branch checkout, before any user work.
    on_pause:
        Called before the machine is paused.
    on_resume:
        Called after the machine is resumed.
    on_end:
        Called before the machine is stopped.
    env:
        Environment variables merged into every ``run()`` call.
    timeout:
        Default command timeout in seconds.
    session:
        Branch name for session persistence.
    auto_commit:
        Whether to auto-commit on pause/stop. Default ``True``.
    on_event:
        Callback for lifecycle events.
    """

    _REPO_PATH = "/home/user/repo"

    def __init__(
        self,
        *,
        machine: Machine,
        repository: str,
        token: str,
        identity: GitIdentity | None = None,
        on_start: LifecycleHook | None = None,
        on_pause: LifecycleHook | None = None,
        on_resume: LifecycleHook | None = None,
        on_end: LifecycleHook | None = None,
        env: dict[str, str] | None = None,
        timeout: int | None = None,
        session: str | None = None,
        auto_commit: bool = True,
        on_event: (
            Callable[
                [str, dict[str, Any], "GitMachine"],
                Union[None, Awaitable[None]],
            ]
            | None
        ) = None,
    ) -> None:
        self._machine = machine
        self._repository = repository
        self._token = token
        self._identity = identity or GitIdentity()
        self._on_start_cb = on_start
        self._on_pause_cb = on_pause
        self._on_resume_cb = on_resume
        self._on_end_cb = on_end
        self._env: dict[str, str] = dict(env) if env else {}
        self._timeout = timeout
        self._session = session
        self._auto_commit = auto_commit
        self._on_event_cb = on_event
        self._logs: list[LogEntry] = []
        self._skip_auto_commit = False

    # -- Properties -----------------------------------------------------------

    @property
    def id(self) -> str | None:
        """Machine / sandbox ID."""
        return self._machine.id

    @property
    def state(self) -> MachineState:
        """Current lifecycle state."""
        return self._machine.state

    @property
    def path(self) -> str:
        """Repo path inside the sandbox."""
        return self._REPO_PATH

    # -- Class methods --------------------------------------------------------

    @classmethod
    async def connect(
        cls,
        machine: Machine,
        *,
        repository: str,
        token: str,
        identity: GitIdentity | None = None,
        on_start: LifecycleHook | None = None,
        on_pause: LifecycleHook | None = None,
        on_resume: LifecycleHook | None = None,
        on_end: LifecycleHook | None = None,
        env: dict[str, str] | None = None,
        timeout: int | None = None,
        session: str | None = None,
        auto_commit: bool = True,
        on_event: (
            Callable[
                [str, dict[str, Any], "GitMachine"],
                Union[None, Awaitable[None]],
            ]
            | None
        ) = None,
    ) -> "GitMachine":
        """Reconnect to an already-running GitMachine.

        The sandbox must still be alive and the repo already cloned.
        """
        gm = cls(
            machine=machine,
            repository=repository,
            token=token,
            identity=identity,
            on_start=on_start,
            on_pause=on_pause,
            on_resume=on_resume,
            on_end=on_end,
            env=env,
            timeout=timeout,
            session=session,
            auto_commit=auto_commit,
            on_event=on_event,
        )
        gm._emit("reconnected", {"id": machine.id})
        return gm

    # -- Lifecycle ------------------------------------------------------------

    async def start(self) -> None:
        """Start VM, clone repo, checkout session branch, run onStart hook."""
        await self._machine.start()

        # Clone with token embedded in URL (stays inside sandbox)
        auth_url = self._auth_url()
        await self._machine.execute(f"git clone {auth_url} {self._REPO_PATH}")

        # Checkout session branch if specified
        if self._session:
            await self._exec(
                f"git checkout {self._session} 2>/dev/null || git checkout -b {self._session}"
            )

        # Configure git identity
        await self._exec(f'git config user.name "{self._identity.name}"')
        await self._exec(f'git config user.email "{self._identity.email}"')

        self._emit("started", {
            "session": self._session,
            "repo_path": self._REPO_PATH,
        })

        if self._on_start_cb:
            await _maybe_await(self._on_start_cb(self))

    async def pause(self) -> None:
        """Auto-commit (if enabled), run onPause hook, pause the VM."""
        if self._auto_commit and not self._skip_auto_commit:
            await self._auto_commit_changes()

        if self._on_pause_cb:
            await _maybe_await(self._on_pause_cb(self))

        await self._machine.pause()
        self._emit("paused", {})

    async def resume(self) -> None:
        """Resume the VM, run onResume hook."""
        await self._machine.resume()

        if self._on_resume_cb:
            await _maybe_await(self._on_resume_cb(self))

        self._emit("resumed", {})

    async def stop(self) -> None:
        """Auto-commit, push, run onEnd hook, kill VM."""
        if self._auto_commit:
            await self._auto_commit_changes()
            await self._push_changes()

        self._emit("stopping", {})

        if self._on_end_cb:
            await _maybe_await(self._on_end_cb(self))

        await self._machine.stop()
        self._emit("stopped", {})

    # -- Git operations -------------------------------------------------------

    async def diff(self) -> str:
        """Return a diff of all uncommitted changes (tracked and untracked)."""
        async def _fn() -> str:
            await self._exec("git add -A")
            result = await self._exec("git diff --cached")
            await self._exec("git reset HEAD --quiet")
            return result.stdout

        return await self._while_running(_fn)

    async def commit(self, message: str | None = None) -> str | None:
        """Stage all changes and commit.

        Returns the commit SHA, or ``None`` if the working tree is clean.
        """
        async def _fn() -> str | None:
            await self._exec("git add -A")

            check = await self._exec("git diff --cached --quiet")
            if check.exit_code == 0:
                return None  # nothing to commit

            msg = message or "checkpoint"
            await self._exec(f'git commit -m "{msg}"')

            sha_result = await self._exec("git rev-parse HEAD")
            commit_sha = sha_result.stdout.strip()

            self._emit("committed", {"sha": commit_sha, "message": msg})
            return commit_sha

        return await self._while_running(_fn)

    async def push(self) -> None:
        """Push the current branch to origin."""
        async def _fn() -> None:
            await self._push_changes()
            self._emit("pushed", {})

        await self._while_running(_fn)

    async def pull(self) -> None:
        """Pull the current branch from origin."""
        async def _fn() -> None:
            branch = self._session or "main"
            await self._exec(f"git pull origin {branch}")
            self._emit("pulled", {})

        await self._while_running(_fn)

    async def hash(self) -> str:
        """Return the current HEAD commit SHA."""
        async def _fn() -> str:
            result = await self._exec("git rev-parse HEAD")
            return result.stdout.strip()

        return await self._while_running(_fn)

    # -- Runtime --------------------------------------------------------------

    async def update(
        self,
        *,
        env: dict[str, str] | None = None,
        on_update: (
            Callable[["GitMachine"], Union[None, Awaitable[None]]] | None
        ) = None,
    ) -> None:
        """Update environment variables and/or run an update callback."""
        if env:
            self._env.update(env)
        if on_update:
            await _maybe_await(on_update(self))

    async def run(
        self,
        command: str,
        options: RunOptions | None = None,
    ) -> ExecutionResult:
        """Execute a command inside the sandbox repo directory.

        The command runs with the merged environment (instance env + per-call
        env).  Stdout/stderr callbacks and exit callbacks are forwarded.
        """
        opts = options or {}
        merged_env = {**self._env, **opts.get("env", {})}
        cwd = opts.get("cwd", self._REPO_PATH)

        result = await self._machine.execute(command, {
            "cwd": cwd,
            "env": merged_env,
            "timeout": opts.get("timeout"),
            "on_stdout": opts.get("on_stdout"),
            "on_stderr": opts.get("on_stderr"),
        })

        self._logs.append(LogEntry(
            command=command,
            result=result,
            timestamp=time.time(),
        ))

        on_exit = opts.get("on_exit")
        if on_exit:
            await _maybe_await(on_exit(result.exit_code))

        return result

    def logs(self) -> list[LogEntry]:
        """Return a copy of the command execution history."""
        return list(self._logs)

    # -- Internal -------------------------------------------------------------

    async def _while_running(self, fn: Callable[[], Any]) -> Any:
        """Resume if paused, execute *fn*, re-pause if was paused."""
        was_paused = self.state == MachineState.PAUSED
        if was_paused:
            await self._machine.resume()

        try:
            return await fn()
        finally:
            if was_paused:
                self._skip_auto_commit = True
                await self._machine.pause()
                self._skip_auto_commit = False

    async def _auto_commit_changes(self) -> None:
        """Best-effort auto-commit of all uncommitted changes."""
        try:
            await self._exec(
                'git add -A && git diff --cached --quiet || git commit -m "auto: checkpoint"'
            )
        except Exception:
            pass  # auto-commit is best-effort

    async def _push_changes(self) -> None:
        """Best-effort push of the current branch."""
        branch = self._session or "main"
        try:
            await self._exec(f"git push origin {branch}")
        except Exception:
            pass  # push failure during teardown should not crash

    async def _exec(self, command: str) -> ExecutionResult:
        """Execute a command in the repo directory (internal helper)."""
        return await self._machine.execute(command, {"cwd": self._REPO_PATH})

    def _auth_url(self) -> str:
        """Embed the token into the HTTPS repository URL."""
        return re.sub(r"^https://", f"https://{self._token}@", self._repository)

    def _emit(self, event: str, data: dict[str, Any]) -> None:
        """Fire the onEvent callback, swallowing any exceptions."""
        if self._on_event_cb is None:
            return
        try:
            self._on_event_cb(event, data, self)
        except Exception:
            pass  # event callbacks should never crash the machine


# ---------------------------------------------------------------------------
# Utility
# ---------------------------------------------------------------------------

async def _maybe_await(value: Any) -> None:
    """Await *value* if it is a coroutine, otherwise discard."""
    if value is not None and hasattr(value, "__await__"):
        await value
