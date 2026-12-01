"""Console entry point. All live calls originate from a user-approved connection."""

import argparse
import asyncio
import json
import shutil
import sys
from pathlib import Path

from . import __version__
from .local_answers import cheap_reply as local_reply
from .memory import continue_mission, local_status
from .security import clean
from .settings import Config, home
from .storage import Store


async def run_headless(store, cfg, pid):
    from filelock import FileLock

    from .changes import Changes, pending, review_decision
    from .engine import Engine, unbuilt_legacy_project

    input_lock = asyncio.Lock()

    async def decide(decision):
        async with input_lock:
            print(f"\n{decision.title}\n{clean(decision.text)}")
            for i, choice in enumerate(decision.choices, 1):
                print(f"  {i}. {clean(choice)}")
            hint = "a number or your own answer" if decision.freeform else "a number"
            while True:
                try:
                    answer = (
                        await asyncio.to_thread(input, f"Enter {hint}, or press Enter to defer > ")
                    ).strip()
                except EOFError:
                    return None
                if not answer:
                    return None
                for i, choice in enumerate(decision.choices, 1):
                    if answer == str(i) or answer.casefold() == choice.casefold():
                        return choice
                if decision.freeform:
                    return answer

    interactive = sys.stdin.isatty() and sys.stdout.isatty()
    await Engine(store, cfg, decide=decide if interactive else None).run(pid)
    s = store.get(pid)[0]
    changes = pending(s)
    if interactive and s["phase"] == "complete" and changes and not s["journal"]:
        decision = review_decision(changes, None)
        if await decide(decision) == decision.choices[0]:
            with FileLock(str(store.directory(pid) / "worker.lock"), timeout=0):
                if store.get(pid)[0]["journal"]:
                    raise ValueError("A different file operation needs recovery")
                print(Changes(store).transfer(pid, "apply", reviewed=changes))
            s = store.get(pid)[0]
    if unbuilt_legacy_project(s):
        raise ValueError(
            f"Project {pid} produced no files. Open it with ares resume {pid} and run /retry."
        )
    for role, t in s["tasks"].items():
        if t["output"]:
            print(f"\n{role}\n{t['output']}")
    print(f"\n{s['phase']} · {pid}\n{store.directory(pid) / 'uptonow.md'}")
    if s["applied"]:
        print(f"Applied {len(s['applied'])} file(s).")
    if s["phase"] == "complete" and pending(s):
        print(f"Staged {len(pending(s))} file(s). Open with ares resume {pid} to review them.")


def main(argv=None):
    parser = argparse.ArgumentParser(
        prog="ares", description="One prompt. Multiple minds. One execution."
    )
    parser.add_argument("--version", action="version", version=f"ARES AGENT {__version__}")
    parser.add_argument("--home", type=Path, default=home(), help="Application data directory")
    parser.add_argument("--workspace", type=Path, default=Path.cwd())
    parser.add_argument(
        "--demo", action="store_true", help="Offline scripted terminal demonstration"
    )
    commands = parser.add_subparsers(dest="action")
    for action in ("doctor", "models", "history"):
        commands.add_parser(action)
    setup = commands.add_parser("setup", help="Configure a provider or link a ChatGPT account")
    setup.add_argument("provider", nargs="?", choices=("codex",))
    setup.add_argument(
        "--device-auth", action="store_true", help="Use the Codex device-code sign-in"
    )
    setup.add_argument(
        "--model", action="append", default=[], help="Register a Codex model ID (repeatable)"
    )
    config = commands.add_parser("config")
    config.add_argument("--provider", help="Select a named provider, or auto, for new projects")
    codex = commands.add_parser(
        "codex", help="Inspect the local Codex account and available models"
    )
    codex.add_argument("operation", choices=("status", "models"))
    resume = commands.add_parser("resume")
    resume.add_argument("id", nargs="?")
    worker = commands.add_parser("worker")
    worker.add_argument("id")
    stats = commands.add_parser("stats", help="Report local payload estimates and provider usage")
    stats.add_argument("id", nargs="?")
    commands.add_parser("trial", help="Replay the token policy A/B trial offline")
    retrieve = commands.add_parser("retrieve", help="Read an archived result in a saved mission")
    retrieve.add_argument("id")
    retrieve.add_argument("handle")
    run = commands.add_parser("run")
    run.add_argument("prompt")
    run.add_argument("--title")
    args = parser.parse_args(argv)
    root = args.workspace.resolve()
    if not root.is_dir():
        parser.error("Workspace must be an existing directory")
    try:
        if args.demo:
            if args.action:
                parser.error("--demo opens the terminal and takes no subcommand")
            from .console import Terminal
            from .demo import Demo

            Terminal(Demo(root)).run()
            return 0
        cfg = Config.load(args.home)
        store = Store(args.home)
        act = args.action
        if act == "setup":
            from .setup import setup_codex, wizard

            if args.provider == "codex":
                models = asyncio.run(
                    setup_codex(cfg, store.home, device=args.device_auth, model_ids=args.model)
                )
                print("Connected ChatGPT via Codex for new projects: " + ", ".join(models))
            elif args.device_auth or args.model:
                parser.error("--device-auth and --model require ares setup codex")
            else:
                asyncio.run(wizard(cfg, store.home))
        elif act == "codex":
            from .codex_provider import SIGN_IN, account_catalog

            signed_in, models = asyncio.run(
                account_catalog(include_models=args.operation == "models")
            )
            if not signed_in:
                raise ValueError(SIGN_IN)
            if args.operation == "status":
                print("Codex CLI is signed in with ChatGPT.")
                print("ARES default provider: " + (cfg.preferred_provider or "auto"))
            else:
                for model in models:
                    print(
                        (model.get("model") or model["id"])
                        + ("  (default)" if model.get("isDefault") else "")
                    )
        elif act == "doctor":
            print(
                f"ARES {__version__}\nPython {sys.version.split()[0]}\nWorkspace {root}\nData {store.home}"
            )
            with store.connect() as db:
                print("SQLite " + db.execute("PRAGMA quick_check").fetchone()[0])
            for cmd in ("git", "docker"):
                print(cmd + " " + (shutil.which(cmd) or "unavailable"))
            print(f"{len(cfg.connections)} configured providers · {len(cfg.models)} models")
        elif act == "config":
            from .token_config import initialize_token_config

            initialize_token_config()
            if args.provider:
                cfg.select_provider(args.provider)
                cfg.save(store.home)
            print(store.home / "runtime.json")
            print(
                json.dumps(
                    {
                        "mode": cfg.mode,
                        "preferred_provider": cfg.preferred_provider or "auto",
                        "connections": [c.name for c in cfg.connections],
                        "models": [m.ref for m in cfg.models],
                        "budget": cfg.budget,
                        "tokens": cfg.tokens,
                    },
                    indent=2,
                )
            )
        elif act == "models":
            print(
                "\n".join(
                    f"{m.ref}  {m.tier}  context {m.window}  output {m.output}  quality {m.quality}/5"
                    for m in cfg.selectable_models()
                )
                or "No approved text models. Run ares setup."
            )
        elif act == "history":
            print("\n".join("  ".join(r) for r in store.history(root)) or "No saved projects.")
        elif act == "stats":
            from .token_metrics import usage_summary, workspace_usage

            print(json.dumps(usage_summary(workspace_usage(store, root, args.id)), indent=2))
        elif act == "trial":
            from .token_trial import run_trial

            print(json.dumps(run_trial(), indent=2))
        elif act == "retrieve":
            if args.handle.startswith(("W-", "T-", "B-")):
                text = store.recall_worklog(args.id, args.handle)
            else:
                text = store.recall_tool_result(args.id, args.handle)
            print(text, end="")
        elif act in {"run", "worker"}:
            from .engine import board

            if act == "run":
                if answer := local_status(store, root, clean(args.prompt)):
                    print(answer)
                    return 0
                if answer := local_reply(args.prompt):
                    print(answer)
                    return 0
                pid = continue_mission(store, root, clean(args.prompt))
                if pid:
                    _, root, _ = store.get(pid)
                else:
                    if not cfg.models and not local_reply(args.prompt):
                        raise ValueError("No configured models. Run ares setup.")
                    pid = board(
                        store,
                        root,
                        args.prompt,
                        args.title or " ".join(args.prompt.split())[:76],
                        cfg,
                    )
            else:
                pid = args.id
            if store.get(pid)[1] != root:
                raise ValueError("Project belongs to a different workspace")
            asyncio.run(run_headless(store, cfg, pid))
        else:
            from .console import Terminal
            from .controller import Controller

            pid = None
            if act == "resume":
                if args.id:
                    pid = args.id
                    _, root, _ = store.get(pid)
                else:
                    rows = store.development_history(root) or store.history(root)
                    if not rows:
                        raise ValueError("No saved projects in this workspace")
                    pid = rows[0][0]
            Terminal(Controller(store, cfg, root, pid)).run()
        return 0
    except (ValueError, KeyError, TypeError, OSError, RuntimeError) as exc:
        print("ARES · " + clean(str(exc)), file=sys.stderr)
        return 1
    except (KeyboardInterrupt, EOFError):
        print("ARES · interrupted", file=sys.stderr)
        return 130


if __name__ == "__main__":
    raise SystemExit(main())
