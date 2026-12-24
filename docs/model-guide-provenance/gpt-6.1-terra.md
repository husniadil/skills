# GPT-6.1 Terra guide: provenance

Where [gpt-6.1-terra.md](../../plugins/husniadil-skills/skills/model-prompting-guides/references/gpt-6.1-terra.md) comes from and how it was checked. Agents that read the guide do not load this file.

Last cross-checked: 2026-11-21. Every `text` block was checked by script against the Markdown of the pages below (fetched by appending `.md` to each URL), with curly quotes, dashes and ellipses normalized to ASCII and whitespace collapsed. All blocks match except the delegation template, which is this skill's own heuristic.

OpenAI publishes no prompting guidance written for GPT-6.1 Terra. Sources, read on
2026-11-13 unless noted:

- Using GPT-6 (https://developers.openai.com/api/docs/guides/latest-model/gpt-6-astra, re-read on
  2026-11-21, when the technical-reader and stock-phrases blocks and `logprobs` were added):
  source of every family block, and of comparing with GPT-5.6 Terra on representative images
  (initiative and follow-through, instruction following, writing style, subagent delegation,
  testing), the reasoning-effort, tool-calling and sampling-parameter rules, and the
  `configuration_update` advice. It says its prompts address behavior observed with GPT-6
  Astra and should be evaluated on the chosen model.
- Rethinking skills and prompts for GPT-6 Astra
  (https://developers.openai.com/blog/rethinking-skills-and-prompts-for-gpt-6-astra): source of the local-tests
  block, the completion and decision-boundary advice, the note that Astra tests on its own,
  the documents-before-every-edit Avoid item, and the skill-description advice.
- Reasoning models (https://developers.openai.com/api/docs/guides/reasoning): effort support and defaults, the
  effort table behind "use `xhigh` only when evals show a clear benefit", `reasoning.mode`,
  `reasoning.context`, and `configuration_update` in standard, single-agent mode.
- Model selection (https://developers.openai.com/api/docs/guides/model-selection, re-read on
  2026-11-21): what Terra is suggested for (visual information, and at `medium` desktop apps,
  records and focused fixes you can verify), and comparing on the same inputs. On that date
  it no longer said Terra suits concise writing from supplied material, computer-use tasks
  with a defined outcome and scoped code fixes, nor how to judge writing and computer-use
  results, so the guide dropped those, with the writing-task checklist that came with them.
- Mid-turn steering (https://developers.openai.com/api/docs/guides/steering) and Async tool calling
  (https://developers.openai.com/api/docs/guides/async-tool-calling, re-read on 2026-11-21): availability (GPT-6 family; GPT-6 Astra and
  later). The async page is also the source of the Async tools section: results returned
  on the original `call_id`, a `task_handle` with a wait tool of your own, results before
  the wait's status, and the instruction to continue independent work and wait before a
  step that requires a user's answer.
- Multi-agent (https://developers.openai.com/api/docs/guides/responses-multi-agent): the model list (GPT-6.2 Astra and Sol, GPT-6.1 Sol and
  all GPT-5.6 models).
- GPT-6.1 Terra model page (https://developers.openai.com/api/docs/models/gpt-6.1-terra): the description, effort
  values, the `medium` default, modalities, cached-input rate, and 12-hour cache retention.
  Re-read on 2026-12-24 for the token limits and the higher rate past 272K input tokens.
- The live Codex model catalog, read on 2026-12-24 through a proxenos daemon on a ChatGPT
  Business account: `gpt-6.1-terra` at 500000 tokens. No OpenAI page found states Terra's
  default context in Codex. A free account's catalog did not list Terra on that date.

The 2026-11-13 rewrite dropped "start with `medium` and raise it only if the gain is worth
it", which no current developers.openai.com page carries, and reworked the Always include
items to the model selection guide's advice for Terra at the time. On 2026-11-21 that
advice was gone, so the completion-report item in Always include and its failure mode were
dropped. The remaining items are this skill's synthesis.

The Always include, Avoid and failure-mode lists are this skill's synthesis of these sources, and the delegation template is its own heuristic.

On 2026-11-20 `guides/latest-model` began serving Using GPT-6.2. Using GPT-6 is still served,
unchanged, at `guides/latest-model/gpt-6-astra`, and every family block was re-checked
against it there. Cite the versioned URL: the unversioned one follows the newest model.
