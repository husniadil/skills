# Claude Opus 5.6 guide: provenance

Where [claude-opus-5.6.md](../../plugins/husniadil-skills/skills/model-prompting-guides/references/claude-opus-5.6.md) comes from and how it was checked. Agents that read the guide do not load this file.

Last cross-checked: 2026-12-24. Every `text` block was checked by script against the Markdown of the pages below (fetched by appending `.md` to each URL), with curly quotes, dashes and ellipses normalized to ASCII and whitespace collapsed. All blocks match except the delegation template, which is this skill's own heuristic, and the continuation message, which puts a placeholder where Anthropic's example names the open items.

Anthropic released Claude Opus 5.6 on 2026-12-21. Sources, all fetched on 2026-12-24:

- Prompting Claude Opus 5.6:
  https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-6
  Source of the research, plan-first, check-ins, slow-command, full-detail, word-limit,
  calculation, list, visuals and classifier-stop blocks, every measured effect quoted beside
  them, the advice to keep Opus 5.5 prompts, the note that Claude Code does not need the
  blocks, the 1-hour cache and compaction limits, the terse-style finding, and the effort
  guidance.
- What's new in Claude Opus 5.6 and the Claude Opus 5.6 migration guide:
  https://platform.claude.com/docs/en/models/opus-5-6/whats-new-opus-5-6
  https://platform.claude.com/docs/en/models/opus-5-6/migration-guide
  Source of the API facts in the intro, which models read which thinking blocks, the speed
  note and what it does to plans and estimates, context editing without a warning, the
  64,000 `max_tokens` at `xhigh` and `max`, and the reply to mixed server and client tool
  calls.
- Preserved thinking and Prefix checks:
  https://platform.claude.com/docs/en/build-with-claude/preserved-thinking
  https://platform.claude.com/docs/en/build-with-claude/preserved-thinking/prefix-checks
  Source of which models read whose thinking blocks, the 400 on every account, and the
  Message Batches exception.
- Mid-conversation system messages:
  https://platform.claude.com/docs/en/build-with-claude/mid-conversation-system-messages
  Source of the two lines that introduce a message placed after tool results.
- Prompting Claude Opus 5.5 and Prompting Claude Opus 4.8:
  https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-5-5
  https://platform.claude.com/docs/en/build-with-claude/prompt-engineering/prompting-claude-opus-4-8
  The first is the source of the continuation message and of the advice on "think carefully"
  lines, the second of the code-review coverage block.

This skill ran no probes on Opus 5.6. The effects quoted in the guide are Anthropic's own
measurements. The two blocks carried over from earlier Opus guides rest on Anthropic's advice
to keep Opus 5.5 prompts. This skill probed the code-review block on Opus 5.5
([claude-opus-5.5.md](claude-opus-5.5.md)) and has not probed the continuation message.

The Always include, Avoid and failure-mode lists are this skill's synthesis of these sources, and the delegation template is its own heuristic.
