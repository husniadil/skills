---
name: model-prompting-guides
description: Model-specific prompting rules for Claude Fable 5.2, Claude Fable 5.1, Claude Fable 5, Claude Opus 5.6, Claude Opus 5.5, Claude Opus 5, Claude Opus 4.8, Claude Sonnet 5.5, Claude Sonnet 5, Claude Haiku 5.5, Claude Haiku 4.5, GPT-5.6 (Sol, Terra, Luna), GPT-6 Astra, GPT-6 Sol, GPT-6 Luna, GPT-6.1 Sol, GPT-6.1 Terra, GPT-6.2 Astra, GPT-6.2 Sol, and GPT-6.3 Astra. Use every time you spawn, run, or delegate to a subagent or a new agent, before writing its prompt, and when writing or debugging a prompt, system prompt, tool policy, autonomy rule, or output contract for one of these models.
---

# Model prompting guides

The model is already chosen. Load only the reference for the model that will execute the
prompt, then write the prompt with it. Each reference is self-contained: what to always
include, what to include conditionally, what to leave out, the effort levels and what they
change, a delegation template, and the fix for each known failure mode.

- Claude Fable 5.2: [references/claude-fable-5.2.md](references/claude-fable-5.2.md)
- Claude Fable 5.1: [references/claude-fable-5.1.md](references/claude-fable-5.1.md)
- Claude Fable 5: [references/claude-fable-5.md](references/claude-fable-5.md)
- Claude Opus 5.6: [references/claude-opus-5.6.md](references/claude-opus-5.6.md)
- Claude Opus 5.5: [references/claude-opus-5.5.md](references/claude-opus-5.5.md)
- Claude Opus 5: [references/claude-opus-5.md](references/claude-opus-5.md)
- Claude Opus 4.8: [references/claude-opus-4.8.md](references/claude-opus-4.8.md)
- Claude Sonnet 5.5: [references/claude-sonnet-5.5.md](references/claude-sonnet-5.5.md)
- Claude Sonnet 5: [references/claude-sonnet-5.md](references/claude-sonnet-5.md)
- Claude Haiku 5.5: [references/claude-haiku-5.5.md](references/claude-haiku-5.5.md)
- Claude Haiku 4.5: [references/claude-haiku-4.5.md](references/claude-haiku-4.5.md)
- GPT-5.6 Sol, Terra, Luna: [references/gpt-5.6.md](references/gpt-5.6.md)
- GPT-6 Astra: [references/gpt-6-astra.md](references/gpt-6-astra.md)
- GPT-6 Sol, Luna: [references/gpt-6-sol-luna.md](references/gpt-6-sol-luna.md)
- GPT-6.1 Sol: [references/gpt-6.1-sol.md](references/gpt-6.1-sol.md)
- GPT-6.1 Terra: [references/gpt-6.1-terra.md](references/gpt-6.1-terra.md)
- GPT-6.2 Astra, Sol: [references/gpt-6.2.md](references/gpt-6.2.md)
- GPT-6.3 Astra: [references/gpt-6.3-astra.md](references/gpt-6.3-astra.md)

Mythos 5.2 uses the Fable 5.2 reference, Mythos 5.1 the Fable 5.1 reference, and Mythos 5
the Fable 5 reference. OpenAI
publishes no guidance of their own for GPT-6 Sol, Luna, GPT-6.1 Sol, and GPT-6.1 Terra, so their references
carry its GPT-6 family guidance, written from Astra, and say so where it applies. GPT-6.2
Astra and Sol share one OpenAI guide, so one reference covers both. Start
from the delegation template, keep only the conditional blocks the task needs, and check
the failure-mode list when a first attempt misbehaves. One file per model version: a new
version gets a new file, and older files stay for agents still running that model.

## Spawning a subagent

Find out which model the subagent will run on, then load its reference above. Write the
task prompt from that reference's delegation template, and take the effort level from its
Effort section. Then spawn it the way the harness allows:

- Claude Code: the Agent tool takes a model but no effort, so spawn the agent that pins
  the level, `husniadil-skills:general-<level>` or `husniadil-skills:explore-<level>`,
  where `<level>` is `low`, `medium`, `high` or `xhigh`. Pass `model` when the subagent
  should not run on the default. If the Workflow tool's own opt-in rule is already met in
  this session, pass `model` and `effort` to `agent()` inside the workflow instead.
- Codex: call `spawn_agent` with `model` and `reasoning_effort`.
- pi with the pi-subagents extension: spawn `general-<level>` or `explore-<level>`, or put
  the level on the model as `provider/id:<level>`.

Pick a level the model supports. On a model without effort levels, such as Claude Haiku
4.5, Claude Code ignores the pinned level. The API itself rejects an `effort` field for
that model, so on any other harness check that it drops the field before you rely on a
pinned level.
