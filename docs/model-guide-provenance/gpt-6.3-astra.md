# GPT-6.3 Astra guide: provenance

Where [gpt-6.3-astra.md](../../plugins/husniadil-skills/skills/model-prompting-guides/references/gpt-6.3-astra.md) comes from and how it was checked. Agents that read the guide do not load this file.

Last cross-checked: 2026-12-13. Every `text` block was checked by script against the Markdown of the pages below (fetched by appending `.md` to each URL), with curly quotes, dashes and ellipses normalized to ASCII and whitespace collapsed. All blocks match except the delegation template, which is this skill's own heuristic.

OpenAI released GPT-6.3 Astra on 2026-12-11. Sources, all read on 2026-12-13:

- Using GPT-6.3 (https://developers.openai.com/api/docs/guides/latest-model/gpt-6.3-astra,
  which `guides/latest-model` also served on 2026-12-13): the prompting advice and its five
  blocks, the task-completion points under Always include, the three new capabilities, and
  Pro and Ultrafast mode unsupported.
- GPT-6.3 Astra model page (https://developers.openai.com/api/docs/models/gpt-6.3-astra):
  effort values, Fast mode, persistent reasoning, the token limits, the higher rate past
  272K input tokens, and the knowledge cutoff.
- Reasoning models (https://developers.openai.com/api/docs/guides/reasoning): effort values,
  `pro` unsupported, the effort table behind "use `xhigh` only when evals show a clear
  benefit" and the `max` comparison, `configuration_update`, and reasoning items removed.
- Model selection (https://developers.openai.com/api/docs/guides/model-selection): the effort
  suggestions.
- Persistent reasoning (https://developers.openai.com/api/docs/guides/persistent-reasoning):
  the deadline, the `clock` tool, effort unset, and what it does not work with.
- Multi-agent (https://developers.openai.com/api/docs/guides/responses-multi-agent): the model
  list, the developer-message examples, when to prefer one agent, and the limitations.
- Async tool calling (https://developers.openai.com/api/docs/guides/async-tool-calling):
  "supported by GPT-6 Astra and later models" and how results are returned.
- Prompt caching (https://developers.openai.com/api/docs/guides/prompt-caching) and Keep the
  prefix unchanged (https://developers.openai.com/api/docs/guides/keep-prefix-unchanged):
  `instructions` appended after `input` from GPT-6.2, and the 0.05x cache-read rate.
- GPT-6.3 Astra in What's new (https://learn.chatgpt.com/docs/whats-new/gpt-63-astra),
  Long-running work (https://learn.chatgpt.com/docs/long-running-work) and Models in Codex
  (https://learn.chatgpt.com/docs/models): following conventions and recognizing when input
  is needed, `/persistent` and `/goal`, waiting for input, Light effort, and
  `model_context_window` up to 872,000. Models in Codex, re-read on 2026-12-24, gives the
  272,000 default context in Codex.

Measured: on 2026-12-13 a proxenos daemon on a ChatGPT Business account listed
`gpt-6.3-astra` at 272000 tokens. Three four-turn conversations per arm with about 22,000
constant tokens read nothing from the cache on nine later turns when the system prompt went
in `instructions`, and the whole prefix on nine of nine as a `developer` message.

Not confirmed, so left out of the guide: the default effort, mid-turn steering by name
outside persistent reasoning, and whether `temperature`, `top_p`, `top_logprobs`, or tool
calling through Chat Completions are refused. The 6.3 pages state none of these. A 400 at
`none` or `minimal` is inferred from the list of accepted values. OpenAI publishes no Codex
prompting guide for 6.3; learn.chatgpt.com lists one for 6.2 only.

The Always include, Avoid and failure-mode lists are this skill's synthesis of these sources, and the delegation template is its own heuristic.
