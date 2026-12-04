
<p align="center"> 
  <img src="./assets/ares.png" width="960" alt="Ares Agent banner">
</p>
    
<br></br> 
<h1 align="center">ARES AGENT</h1> 
<p align="center">A terminal coding agent · v0.10.1</p>
<p align="center">
  <a href="#install">Install</a> ·
  <a href="#connect-your-models">Models</a> ·
  <a href="#commands">Commands</a> ·
  <a href="#terminal-preview">Preview</a>
</p>

## Install

Use **Python 3.11 or newer** and **Git**. These commands install Ares from source into a virtual environment. Activation adds `ares` to the current shell.

### Windows · PowerShell

```powershell
git clone https://github.com/Trevohack/Ares-Agent.git
cd Ares-Agent
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install .
.\.venv\Scripts\ares.exe --demo
```

Run `.\.venv\Scripts\Activate.ps1` to use `ares` directly when your PowerShell policy allows activation. You can also keep using the full executable path.

### Linux and macOS · Bash or Zsh

```bash
git clone https://github.com/Trevohack/Ares-Agent.git
cd Ares-Agent
python3 -m venv .venv
source .venv/bin/activate
python -m pip install .
ares --demo
```

On Linux, install your distribution's Python `venv` package if `python3 -m venv` reports that it is missing.

## Connect your models

Run `ares setup` and choose a provider, confirm the endpoint, and enter the number or exact ID of each model you want available. Ares accepts an environment variable, a supported OS keyring, or an unauthenticated local endpoint. Run `ares doctor` to inspect the setup and `ares models` to list registered models.

| Connection | Setup |
| --- | --- |
| ChatGPT via Codex | Install the [Codex CLI](https://developers.openai.com/codex/cli), then run `ares setup codex` to link a ChatGPT sign-in using the CLI. An OpenAI API key is unnecessary for this connection. |
| OpenAI, Anthropic, Gemini, Kimi | Choose `openai`, `anthropic`, `gemini`, or `kimi`. Their default environment variables are `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `GEMINI_API_KEY`, and `MOONSHOT_API_KEY`. |
| Ollama or a custom model server | Choose `ollama`, `local`, or `custom`. Supply your OpenAI-compatible base URL, exact model ID, and context limit. |
| Other hosted providers | `ares setup` also lists DeepSeek, OpenRouter, Mistral, xAI, and Groq presets. |

Use `ares config --provider auto` to let new missions route across approved providers. Inside Ares, `/models` opens the model picker. `/model provider/model only` pins one model with local verification. `/model auto` restores adaptive routing. Use `/model ROLE provider/model` when you want to choose the model for one role.

## Start a project

```bash
ares --workspace /path/to/workspace
```

Choose an existing parent directory with `--workspace`, then use `/project notes-app` to create a project folder there. Type your build request and press Enter. Use **F3** to inspect the changes and **F4** to see the assigned agents. Ares saves checkpoints as it works, and **F2** reopens saved sessions. Verified new files can be written automatically. In the default review mode, overwrites and deletions require approval in the terminal.

## Skills and connected tools

- **Frontend skills** include [Impeccable](https://github.com/pbakaus/impeccable) for art direction and design review, plus the bundled Design Studio pack. Open `/plugins` or run `/plugins install impeccable`.
- **Connected tools** include read-only GitHub and Gmail through `/apps`. Ares asks before an agent reads connected data.
- **Terminal tools** include Tab completion, token estimates in the file picker, a live token waterfall, F5 checkpoint browsing, and PNG captures with `/png`.
- **Project continuity** includes autosaved drafts, checkpoint recovery, image references, and parallel builders for independent tasks.

## Commands

| Command | What it does |
| --- | --- |
| `/project <name>` · `/history` · `/resume [id]` | Create a workspace, find a saved mission, or continue it. |
| `/models` · `/models refresh <provider>` | Pick a model or refresh a provider's catalog. |
| `/model auto` · `/model <provider/model> only` | Route across a team as needed or pin one model. |
| `/status` · `/agents` · `/tasks` | Inspect mission state, model assignments, and dependencies. |
| `/files` · `/diff [file]` | Browse the workspace and inspect staged changes. |
| `/apply [file]` · `/undo [file]` | Review and apply changes or reverse changes made by Ares. |
| `/access review` · `/access full` | Choose when verified overwrites and deletions require approval. |
| `/stop` · `/retry [role]` · `/save` | Pause, retry a blocked step, or save a checkpoint. |
| `/memory [search]` · `/remember <note>` · `/btw <question>` | Inspect saved context, record a decision, or ask a project question. |
| `/museum [search]` · `/blocks` · `/rules` | Review past failures, repeated command candidates, and prompt-rule observations. |
| `/caveman` · `/ultracave` · `/usage` | Use shorter replies and inspect model usage. |
| `/plugins` · `/apps` | Manage skills and connected tools. |
| `/help [search]` | Search the complete command list. |

## What makes Ares different

[Hermes Agent](https://github.com/NousResearch/hermes-agent) covers general assistant workflows across chat, tools, and automation. Ares focuses on a project workspace. Its local router can send a small task to one efficient model, bring in specialist roles for broader work, and verify staged changes before applying them. Saved project context helps later turns pick up where the work stopped.

Ares answers common status queries and greetings locally. Model calls carry task-specific context, compact repeated tool output, and keep full archived results available with `/recall`. The optional [Caveman-inspired](https://github.com/JuliusBrussee/caveman) reply styles cut prose while preserving code, commands, paths, and diagnostics. `/usage` distinguishes local estimates from token counts reported by providers.

## Terminal preview

Screenshots from Ares 0.10.0 with an offline example workspace.

<p align="center">
  <a href="./assets/model-picker.png"><img src="./assets/model-picker.png" alt="Ares terminal with the model picker open" width="960"></a>
</p>
<p align="center"><em>Choose a model across providers or open a mission in team mode.</em></p>

<p align="center">
  <a href="./assets/workspace-review.png"><img src="./assets/workspace-review.png" alt="Ares terminal showing staged files, agent roles, and inline approval choices" width="960"></a>
</p>
<p align="center"><em>Check the staged files and approve an overwrite inside the terminal.</em></p>

## License

[MIT](./LICENSE).
