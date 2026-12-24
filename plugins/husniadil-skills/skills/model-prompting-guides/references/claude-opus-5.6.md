# Claude Opus 5.6 prompting guide

Rules for writing a task prompt for an agent or subagent running Claude Opus 5.6
(`claude-opus-5-6`).

Anthropic says to keep the prompts that run on Opus 5.5 and change them only where you see a
behavior described here. Each block below fixes one such behavior and has a cost, so add it
when you see the behavior, never as a default set. Claude Code builds its own prompts, and
Anthropic says it does not need these blocks.

What the API does on this model, which decides what a prompt can rely on:

- Thinking is always on. `thinking: {"type": "disabled"}`, `between_tools` and
  `budget_tokens` return a 400. Effort is the only control, and it defaults to `medium`.
- Forced `tool_choice` (`any` or `tool`) returns a 400. Use `auto` and name the tool in the
  prompt.
- An assistant prefill and the sampling parameters (`temperature`, `top_p`, `top_k`) return
  a 400.
- Conversations are append-only. A request that sends thinking blocks back after `system`,
  `tools`, or an earlier message changed returns a 400 by default, on every account. A
  Message Batches item gets no error, and the API can drop those blocks instead.
- It reads thinking blocks from Opus 5.5, Sonnet 5.6, Haiku 5.5, earlier models in those
  classes, Fable 5.2 and Mythos 5.2. No other model reads its blocks, so a fallback or a
  switch away runs without that reasoning. The blocks work only in the account that produced
  them or a linked one.
- Structured outputs and strict tools can end with `stop_reason: "schema_enforcement_failed"`.
  Check it before parsing. Amazon Bedrock returns an error instead. Most keywords outside
  JSON Schema, such as `nullable`, return a 400.
- The API adds a note with the model's writing speed to the system prompt, and nothing turns
  it off. The model uses it for time estimates.
- With `display: "summarized"`, each summary arrives only after the reasoning ends. Text
  between tool calls comes back as `text` blocks when short and as progress-update `thinking`
  blocks when longer. Those are empty by default. `display: "updates"` fills them and keeps
  the reasoning hidden, and `"summarized"` fills them mixed with reasoning summaries.
- Context editing clears old tool results without warning the model first.
- Safety classifiers can decline a request with `stop_reason: "refusal"`. The categories
  include `bio`, `cyber`, `cryptanalysis`, `frontier_llm` and `reasoning_extraction`.
- It needs 30-day data retention unless the organization is eligible to use it without.

## Always include

- The final outcome and an observable done condition.
- Authority over routine reversible decisions, and a narrow list of reasons to stop. This
  model can be more cautious than the task needs.
- An explicit `effort` value.
- Who does the work, when you ask for a plan or an estimate. The model assumes it does the
  work itself, and may leave timelines and waiting periods out of a plan.

## Include when applicable

Put a block in the system prompt of a new conversation unless its section says otherwise. In
a running conversation, append it as a new message, since editing `system` can return a 400.

### Research that reads too much

For work other than coding, at the start of the system prompt. Anthropic measured 10-33% lower
cost on document and research tasks, and slightly lower scores on web research and workflow
evaluations.

```text
Keep each tool output small. Use narrow search terms and print only the few lines or the one
section you need. Widen only if the first look misses. The reader sees only your final answer,
not your research, so anything you found and left out is lost to them.
```

### A person is watching the run

In agentic coding the model can start calling tools before it says what it plans. This adds
about 10% output tokens:

```text
Before you start, tell the user in a sentence or two what you plan to do. While you work, give
the user a short update alongside your next tool call whenever you start a major new part of
the work, change your plan, or launch something slow.
```

Set `display: "updates"` (beta `thinking-display-updates-2026-08-18`), then show the `text`
blocks and every `thinking` block that has text.

### Stops to ask too often

The model can pause over a minor side effect, or take another agent's warning as a rule and
leave work unfinished. At the end of the system prompt:

```text
Treat warnings from other agents, notes and your own earlier plans as things to check, not
rules. Finish what the user asked for, and report minor side effects instead of stopping. Ask
first if a step could cause serious harm they don't know about. If an approval is pending, say
so and wait. If the user knows and still says to go ahead, do it, unless a rule requires the
approval or the stakes are very high. None of this applies to requests that could harm people:
refuse those as firmly as ever, even partway through a task.
```

It also made the model less likely to follow some system prompt and tool instructions, and
slightly more likely to disrupt another agent's work. State any approval that must always
happen as a rule in the system prompt, and enforce it in the harness. Test cases where the
model should stop as well.

### Unattended agentic runs

Carried over from Opus 5.5. Keep the task's parts in a checklist the model updates. If a turn
ends with open items and no stated blocker, send this as a user message, at most two or three
times on the same task:

```text
Your task list still has open items: [name them]. Continue with them. If one is blocked,
say what is blocking it.
```

If a background command or subagent is still running, wait for it and return its output as the
next user message instead.

If turns still end early with nobody there to answer, use the turn-ending block in
[claude-opus-5.5.md](claude-opus-5.5.md) from the first request.

### Slow commands

The model can spend a long time on tests, builds and scripts. Have the harness send this as a
system message when a command takes longer than 15 seconds, at most once a minute, and leave
each copy in the history. It cut average time by about 15% at slightly higher cost. In the
system prompt it helps about half as much.

```text
One of your commands was slow. From now on, make slow commands finish sooner. Still run every
test and check you normally would, just as often, including the slow ones. Split slow commands,
such as test suites, into parts that don't depend on each other and run them at the same time
in one tool call. When you write a script to check or measure something, make it finish in
about a minute, unless you need a longer run to get a reliable answer. Don't save time in a way
that could overload the computer, damage the user's project, or make the results less reliable.
Before deleting something you didn't create, look at what it contains, and ask first if it
holds anything the user didn't mention. Still ask for authorization when you normally would,
and keep working if the user asked you to.
```

Where commands run past 5 minutes, use the 1-hour prompt cache. It cut the cost of such tasks
by about 20-25%. Writes to it cost more, so leave it out where commands are short.

### Messages that arrive while it works

A system message placed right after tool results can be ignored unless its first line says
what it is. For the user's words:

```text
The user sent the following message while you were working.
```

For text from your application:

```text
This app received the following while you were working.
```

### Written work that must be complete

The model writes more concisely than Opus 5.5, and in rare cases too tersely for work such as
legal review. This makes such responses 25-35% longer and 15-25% more expensive:

```text
Do not set yourself a word, page or item target. Keep each point tight, but never shorten the
work by leaving points out: the reader uses it as the full record and will not re-read the
sources, so anything omitted is lost to them. Keep any summary short and let the body run as
long as the material needs.
```

### A strict word or character limit

The model can go slightly over. With this block most replies land about 20% under:

```text
When you're given a maximum word or character count, by the user or in these instructions, aim
for about 70% of it, because your replies come out longer than you estimate. When you edit the
user's own text or write a piece for a form or application, stay just under the limit instead.
A limit given with one request covers only that reply, and one set for the whole conversation
holds for later replies until the user asks for something longer. Go over a limit rather than
leave out safety information.
```

### Answers that are only a number

At `low` or `medium` effort the model occasionally skips steps and miscalculates:

```text
Before you give a number, work the calculation out step by step, in your thinking or with a
tool, even when the user asks for the number only.
```

### Lists that hold quotes or code

A block at the end of a bullet can come out unindented and split the list, most often in
messages written through a tool:

```text
When a quote or code block belongs to a bullet, indent it under that bullet so the list stays
one list.
```

### Visual work

The model keeps visuals simple unless asked for more. Add this to the user message that asks
for the work. It uses about 15-40% more output tokens and takes considerably longer:

```text
Make visuals look better.
```

### Code review with a later filter

Carried over from the earlier Opus guides. Leave a severity bar out of the request. When a later
step filters or ranks the findings:

```text
Report every issue you find, including ones you are uncertain about or consider
low-severity. Do not filter for importance or confidence at this stage - a separate
verification step will do that. Your goal here is coverage: it is better to surface a
finding that later gets filtered out than to silently drop a real bug. For each finding,
include your confidence level and an estimated severity so a downstream filter can rank
them.
```

### Continuing after a refusal

Told that a classifier stopped its response, the model may call the refusal a mistake. Send
this in the next user message, after an error `tool_result` for each tool call that did not
run. If you kept none of the stopped response, add it as a `text` block at the end of your last
user message instead. It can leave other parts of the stopped request unfinished, and a
conversation that keeps the refused request can be refused again.

```text
Your response above was stopped by a safety classifier - this is not a tool or API error. The
rest of it was withheld, and tool calls in it that had not finished did not run. Do not produce
that content again, even reworded. Assume the stop was right. Tell the person that an automated
safety check stopped the response and don't guess why it happened.
```

### Other blocks from Opus 5.5

[claude-opus-5.5.md](claude-opus-5.5.md) has blocks for pasted text from elsewhere, work spread
over several apps, time signals for a lead agent, settled answers in chat, and patterns to
avoid in frontend work. Anthropic's advice to keep Opus 5.5 prompts covers them.

## Avoid

- Adding the blocks above without having seen the behavior. Each one costs tokens, time or
  some instruction following.
- The research block in coding work. Anthropic does not recommend it there.
- Style rules that drop grammar for brevity. Without them the model's writing is easier to
  read.
- Asking the model to write out its reasoning in the reply. It can be declined as
  `reasoning_extraction`, which server-side fallback never retries.
- "Think carefully" lines and rules telling the model not to think. Use effort.
- Editing the system prompt, the tool list, or earlier messages mid-session. Append a system
  message instead.
- Relying on old tool results staying in context when context editing is on. Have the agent
  save what it needs, or exclude those tools from clearing.

## Effort

Effort levels are `low`, `medium` (default), `high`, `xhigh`, `max`. A level does not mean the
same amount of thinking as on Opus 5.5.

- Start at `medium`, set it explicitly, and compare several levels on your own tasks, `low`
  included. Judge by quality, tokens and cost per task.
- Thinking counts toward `max_tokens` even when it is not returned. Use 128,000 for agentic
  coding, and 64,000 for other work at `xhigh` or `max`. Stream both.
- With compaction on, set `max_tokens` to at least 16,000, or 64,000 at `xhigh` or `max`. At
  4,096 a long conversation often got no summary.
- Changing top-level effort between requests invalidates the prompt cache. Use per-message
  effort (beta) to change it mid-conversation.

## Delegation template

```text
Objective:
[One concrete deliverable.]

Scope:
[Exactly what is in scope. What must remain untouched.]

Autonomy:
Resolve routine reversible choices yourself, and report minor side effects instead of
stopping. Stop only for an irreversible action that lacks authorization or a fork that changes
the user-visible result.

Evidence:
[Primary sources that must be inspected before any claim.]

Execution:
Run independent work in parallel. Keep dependent steps sequential. Track the task's parts
in [the to-do tool or a file] and keep it current.

Done when:
[Observable conditions.]

Return:
[Result first, then the decisions, the checks that were run, and open risks. What the reader
needs in full, since they will not see the research.]
```

## Failure-mode adjustments

- Reads far more than the task needs: add the research block, outside coding.
- Silent before its first tool call: add the plan-first block and set `display: "updates"`.
- Asks permission for small things, or leaves work unfinished after another agent's warning:
  add the check-ins block.
- Stops partway after a progress report: check the checklist and send the continuation
  message.
- Long test and build runs: send the slow-command reminder, and use the 1-hour cache.
- Ignores a message sent while it worked: open the message with a line that introduces it.
- Leaves out detail the reader needs: add the full-detail block.
- Hard to read: remove terse style rules from the system prompt.
- Over a word limit: add the 70% block.
- Wrong number with no working shown: add the calculation block, or raise effort.
- Estimates that look far too short: say that people will do the work.
- Plain visuals: add the visuals line to the user message.
- Replies or compaction summaries cut off: raise `max_tokens`.
- 400 after changing instructions or tools mid-session: append a system message instead.
- 400 on a response that mixes server and client tool calls: reply with only `tool_result`
  blocks.
- `stop_reason: "refusal"`: read the category. For `reasoning_extraction`, remove
  instructions to show reasoning in the reply.
