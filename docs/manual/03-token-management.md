<!--
SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
SPDX-FileCopyrightText: 2026 Martin J.-D. Otis
SPDX-FileContributor: Martin J.-D. Otis
Created: 2026-09-26
-->

# Token Management

Chapter 03 of the ResearchTools manual. Back to [table of contents](../../README.md).

Use these tools together to keep sessions fast and cheap.

## Output modes

| Mode | Command | Max length | Formatting |
| --- | --- | --- | --- |
| Normal | *(none)* | Unlimited | Full — headers, tables, bullets |
| Concise | `/concis` | 5 sentences | Structured bullets allowed |
| Slim | `/slim` | 2 sentences | Code blocks only, no prose |

## Recommended workflow

1. **Start** every session with `/slim` (quick tasks) or `/concis` (exploratory work)
2. **Scope** context with `/focus <topic>` to avoid loading irrelevant files
3. **Monitor** with `/ctx` when responses feel slow — it reports context pressure in under 10 lines
4. **Compress** with `/compact` when `/ctx` reports moderate or high pressure

> `/compact` is destructive — conversation history is summarized and cannot be restored. Always run `/ctx` first to confirm it is needed.

## Switching the whole session's identity (optional)

The output modes above shrink what the cloud model reads and writes. Switching the session
itself to a different identity goes further — a local model spends no cloud generation tokens
at all (at a real speed tradeoff: a CPU/RAM-bound model can run at a few tokens per second), and
Augure routes the same session through a different account/endpoint entirely.

`scripts/local/claude-switch.ps1` loads three commands into your shell. Load it once per shell,
with the leading dot (without it the script says that nothing was loaded and exits with code 2):

```powershell
. .\scripts\local\claude-switch.ps1
```

In an interactive terminal the load prints a numbered list (local Ollama, Anthropic cloud, AugureAI
dev, change nothing) and applies your answer. An answer outside the list changes nothing. A shell
that cannot answer (redirected input, or `RT_CLAUDE_SWITCH_NO_MENU` set) only loads the commands.
You can also type a command directly.

**The default route keeps the Claude Code of VS Code.** The commands edit only the routing keys
(`ANTHROPIC_BASE_URL`, `ANTHROPIC_AUTH_TOKEN`, `ANTHROPIC_MODEL` and the related model keys,
`CLAUDE_CODE_MAX_CONTEXT_TOKENS`) of the `env` block of `~/.claude/settings.json`, through
`scripts/local/claude-vscode-switch.ps1`. They start no `claude`, make a stamped backup before
writing and leave every other key of the file, hooks and permissions included, untouched. The
change applies to a **new conversation** of the extension: a conversation already open keeps its
provider. `Ctrl+Shift+P`, then `Developer: Reload Window`, also works: you do not need to open a new VS Code window. The file is shared, so every Claude Code on the machine follows the switch until you
switch back. The documentation does not say whether the extension re-reads the file for each new
conversation, so confirm with `/status` in the new conversation.

| Command | Effect |
| --- | --- |
| `claude-local` (alias of `claude-ollama`, optional `-Model <tag>`) | Points Claude Code straight at a local Ollama model — Ollama's own Anthropic-API compatibility since 2026-01-16, no proxy needed. With no `-Model`, resolves the default through `model_resolver.py` (the same resolver local-writer/local-coder use), never a hardcoded tag, and sets the context window when the session role records one (otherwise Claude Code assumes 200K tokens). The resolver reads `.claude/local-model-state.json`, a machine-local file that a git worktree does not have: copy it from the main clone |
| `claude-augure` (no other profile than `dev`, no `-Model`) | Copies the routing keys of `~/.claude/settings.json.augure`, your own file, which point Claude Code at the local LiteLLM proxy that translates to AugureAI (Augure speaks only the OpenAI protocol). Any other profile or a `-Model` is refused with a message, never ignored. Run `scripts/local/augure/litellm-autostart.ps1 -Install` once, so the proxy starts at every logon, then run `litellm-autostart.ps1` with no switch to start it now (`-Install` alone does not start it). When Augure refuses a request (a daily quota, for instance), Claude Code shows an empty error 500: read `~/.claude/litellm/litellm.log` |
| `claude-cloud` | Removes the routing keys, so Claude Code is back on the default Anthropic account |

**The terminal route.** Add `-Terminal` (or set `RT_CLAUDE_SWITCH_TERMINAL`) to get the original
behaviour: the command sets the variables of the current shell and starts `claude` in it.
`claude-augure -Terminal` takes `-Profile dev|chat` and `-Model <id>`, lists the models live,
offers only those with a 1M-token window (today `rosedale-1`), and refuses with nothing touched if
a key is missing, the proxy does not answer or the master key is rejected by the proxy.
`claude-cloud -Terminal` restores whatever `ANTHROPIC_API_KEY` was set before the FIRST switch away
from it in this shell. `-SessionName` (terminal route only) labels the terminal window title
(`[LOCAL]`/`[AUGURE]`/`[CLOUD] <name>`) so several parallel Claude Code sessions stay
distinguishable — it has no effect on routing.

Measure before switching to a local model — it is not plug-and-play. A tag that fits in VRAM is
tuned by the `opt-local-vram-llm` skill (`/opt-local-vram-llm`); one too large for the GPU and
running on CPU/RAM is measured instead with `aider-thread-probe.py --mode sweep`, which reads
real decode speed, CPU load, and page-in rate off the machine rather than guessing. The measured
tag is then registered as the script's default with `model_resolver.py --adopt-role session
<tag> --reason "..."`. Full process and a worked example in `.claude/rules/workflows.md`,
"Switching the Claude Code session itself between three identities".

## Quick reference

| Command | When to use |
| --- | --- |
| `/slim` | Fast edits, one-liners, quick questions |
| `/concis` | Code reviews, multi-step explanations |
| `/focus <topic>` | Long sessions touching many files |
| `/ctx` | When the session feels sluggish or heavy |
| `/compact` | After `/ctx` reports moderate/high pressure |

---
[← 02 Profiles & environment](02-profiles.md) | [Table of contents](../../README.md) | [04 Commands →](04-commands.md)
