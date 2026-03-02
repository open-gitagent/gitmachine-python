"""Basic GitMachine usage examples.

Demonstrates both the **sequential** and **fire-and-forget** patterns.

Requirements:
    pip install gitmachine

Set the following environment variables before running:
    E2B_API_KEY   - your E2B API key
    GITHUB_TOKEN  - a GitHub personal access token with repo scope
"""

from __future__ import annotations

import asyncio
import os

from gitmachine import E2BMachine, GitMachine, GitIdentity


# ---------------------------------------------------------------------------
# 1. Sequential pattern
# ---------------------------------------------------------------------------

async def sequential() -> None:
    """Start -> work -> pause -> resume -> stop, all in order."""

    machine = E2BMachine(api_key=os.environ["E2B_API_KEY"])

    gm = GitMachine(
        machine=machine,
        repository="https://github.com/user/my-agent.git",
        token=os.environ["GITHUB_TOKEN"],
        session="feature-work",
        auto_commit=True,
        identity=GitIdentity(name="Bot", email="bot@example.com"),
        env={"ANTHROPIC_API_KEY": os.environ.get("ANTHROPIC_API_KEY", "")},
        on_start=lambda gm: gm.run("echo 'ready'"),
        on_event=lambda event, data, gm: print(f"[{event}]", data),
    )

    # VM up -> repo cloned -> branch checked out -> on_start runs
    await gm.start()

    result = await gm.run("ls -la")
    print(result.stdout)

    # Auto-commits -> VM paused
    await gm.pause()

    # ... later ...

    # VM comes back, repo state intact
    await gm.resume()
    await gm.run("echo 'continuing work'")

    # Auto-commits -> pushes -> VM torn down
    await gm.stop()


# ---------------------------------------------------------------------------
# 2. Fire-and-forget pattern (reconnect later)
# ---------------------------------------------------------------------------

async def fire_and_forget() -> None:
    """Launch work in the background, reconnect from a different context."""

    machine = E2BMachine(api_key=os.environ["E2B_API_KEY"])

    gm = GitMachine(
        machine=machine,
        repository="https://github.com/user/my-agent.git",
        token=os.environ["GITHUB_TOKEN"],
        session="bg-work",
        on_event=lambda event, data, gm: print(f"[{event}]", data),
    )

    await gm.start()

    # Kick off a long-running task without waiting
    async def background_work() -> None:
        await gm.run("sleep 10 && echo 'done'")
        await gm.stop()

    task = asyncio.create_task(background_work())

    # Save the sandbox ID for reconnection
    sandbox_id = gm.id
    print(f"Sandbox running: {sandbox_id}")

    # --- In a different process / request / context ---

    if sandbox_id:
        reconnected_machine = await E2BMachine.connect(
            sandbox_id,
            api_key=os.environ["E2B_API_KEY"],
        )
        reconnected_gm = await GitMachine.connect(
            reconnected_machine,
            repository="https://github.com/user/my-agent.git",
            token=os.environ["GITHUB_TOKEN"],
            session="bg-work",
        )
        print(f"Reconnected, state={reconnected_gm.state}")

    # Wait for the background task to finish (demo only)
    await task


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

async def main() -> None:
    print("=== Sequential Pattern ===")
    await sequential()

    print()
    print("=== Fire-and-Forget Pattern ===")
    await fire_and_forget()


if __name__ == "__main__":
    asyncio.run(main())
