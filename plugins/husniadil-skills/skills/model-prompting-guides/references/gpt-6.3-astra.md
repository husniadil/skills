# GPT-6.3 Astra prompting guide

Rules for writing a task prompt for an agent or subagent running GPT-6.3 Astra
(`gpt-6.3-astra`).

What OpenAI says about this model:

- It is the flagship model for complex coding, visual design, research, and professional
  work, meant to solve harder problems with less back-and-forth.
- It can follow a project's conventions, check its work, and try a different approach when
  a check fails.
- It recognizes better when it needs the user's input.
- Start a migration with the existing prompt, then try removing broad formatting, coding
  style, and frontend design instructions one at a time, comparing on the same tasks.

What the API does on this model, which decides what a prompt can rely on:

- `reasoning.effort` takes `low`, `medium`, `high`, `xhigh`, and `max`.
- `reasoning.mode: "pro"` and Ultrafast mode are not supported. Fast mode is.
- Persistent reasoning (beta, Responses API) gives one request up to 24 hours.
- Audio is a direct input. Video is read through the video understanding tool.
- The Responses API's Multi-agent beta is available (see Subagents).
- Async tool calling is available, as on every model from GPT-6 Astra on.
- The API context window is 1,050,000 tokens, with at most 922,000 input and 128,000
  output. Past 272,000 input tokens, the whole request is billed at a higher rate.
- In Codex, the default context is 272,000 tokens. `model_context_window` in `config.toml`
  raises it up to 872,000.
- Editing earlier conversation items, switching model family or to a less capable model,
  or changing the end user or organization drops the reasoning items.
- Top-level `instructions` is appended after `input` and billed at the uncached rate.
  Cached input costs 5% of the input rate.
- The knowledge cutoff is May 18, 2026.

## Always include

- The outcome, and the conventions, design requirements, and output formats the work
  relies on.
- For work without supervision, how to verify the result.
- When to check with the user before substituting a different result.
- If a blocker affects only part of the task: finish the rest, and report what could not
  be completed and why.

Put reusable instructions in a `developer` message as the first item in `input`, and
stable reference material before the details that change per task, so the prefix is
reused from cache.

## Include when applicable

These blocks are OpenAI's excerpts from the Codex system prompt. Take the one for the
behavior you need to tune, as a starting point.

### The user may challenge the work

```text
When the user challenges your work, evaluate the feedback on its merits. If your reasoning still holds, defend it. If you're unsure, investigate further. If you were wrong, acknowledge the specific mistake and correct it.
```

### The model stops at an obstacle of its own making

```text
If your chosen approach creates an obstacle causing you to stop or pause work, change your approach within the task scope and continue unless the user's instructions, an applicable policy, or a genuine technical dependency independently requires that condition.
```

### Progress is shown to someone

Say how often to report and what, such as the plan up front, then key findings and
changes of direction while the user can still weigh in. Routine updates can be skipped
while nothing changes during a wait.

```text
During ongoing work, aim to send a brief commentary update roughly every 60 seconds. Send the update at a natural time after the step you are working on. Then carry on with the task.
```

### Writing for others

Give the audience and the purpose with the request.

```text
Distinguish between context that helps you write and information that belongs in the communication. Leave out irrelevant background, internal deliberations, and information the user would not reasonably intend to share with this audience.
```

### Code-driven animation

Describe how the animation should move, and say that technologies like WebGL and Blender
are examples rather than requirements. When the model can inspect the rendered sequence,
ask it to check the motion between frames.

```text
For code-driven 2D and 3D animations in WebGL, Blender, and similar software, high quality generations combine realistic physics, accurate anatomy, and compositional scenes, avoiding flat 2D warping or morphing of ImageGen-generated images.
```

### Long work toward a clear goal

Persistent mode lets the model manage its time across repeated attempts. Use it for work
like a migration, a game, or monitoring a long job, when the goal is clear. It can use
substantially more tokens.

- In the API, set `reasoning.experimental.persistent.deadline` to `"24h"`, add the hosted
  `clock` tool, and leave `reasoning.effort` unset. It does not work with the
  Conversations API, `truncation`, or Multi-agent.
- In Codex, `/persistent` or `/goal` turns it on. Permissions and approvals still apply.
  To have it wait for input, say what to check, what to do when something changes, and
  when to stop.

### Subagents

With the Multi-agent beta (`OpenAI-Beta: responses_multi_agent=v1`), the root agent can
spawn subagents for independent work and combine their results. Say in the developer
message when to spawn:

```text
Do not spawn subagents unless the user explicitly asks for subagents, delegation, or
parallel agent work.
```

```text
Proactive Multi-agent delegation is active. Use subagents when parallel work would
materially improve speed or quality.
```

Use it when the work splits into independent, bounded tasks. Prefer one agent when each
step depends on the last, the task fits one short run, or agents would contend over the
same mutable resource. With Multi-agent on, `/responses/compact`, `reasoning.summary`,
and `max_tool_calls` are not supported. `max_concurrent_subagents` defaults to 3.

### Instructions that change between turns

Append a new `developer` message at the end instead of editing the first one. Use
top-level `instructions` only for guidance that applies to the current request.

### Async tools

A tool marked `async` lets the model keep working after it calls the tool. Your
application still runs the tool and returns the result in a later request, on the call's
original `call_id`.

- To let the model choose when to wait, give each async tool a `task_handle` argument and
  add a synchronous wait tool of your own.
- When a wait is pending, return each newly completed result on its own `call_id` before
  the wait call's status.
- For an async question to the user, tell the model to continue independent work and to
  wait before a step that requires the answer.

## Avoid

- Broad formatting, coding style, and frontend design instructions carried over from
  earlier models, once a comparison shows the task does not need them.
- Editing earlier developer messages or tool calls mid-conversation. The reasoning items
  are dropped and the cached prefix is lost.
- Reusable instructions in top-level `instructions`, which is billed at the uncached rate
  even on a cache hit.
- `reasoning.mode: "pro"`, Ultrafast mode, and a fixed effort together with persistent
  reasoning.

## Effort

`low`, `medium`, `high`, `xhigh`, and `max` are accepted. OpenAI's model selection guide
suggests:

- `low`: turning a clear brief into polished work that follows existing style and
  conventions.
- `medium`: revising an app to match a mockup while keeping its features working.
- `xhigh`: comparing conflicting studies and testing which assumptions could change a
  decision, and the higher quality choice for updating, building, or migrating software.

Use `xhigh` only when evals show a clear benefit. For `max`, compare it against `xhigh`
on the same task. In Codex, `low` (Light in the app) suits a quick first pass.

To change effort between responses in a single-agent request, add a `configuration_update`
input item before the next user message and leave request-level `reasoning.effort`
unchanged, so the prompt prefix stays cached.

## Delegation template

```text
Goal:
[The result wanted, and who it is for.]

Context and conventions:
[What the task needs to know. Conventions, design requirements, output formats, and what
must not change.]

Decision boundaries:
[What it can decide without asking. What needs the user first, including substituting a
different result.]

Delegation:
[When to spawn subagents, if at all.]

Done when:
[What done includes and how to verify it.]

Return:
[What changed, what was checked, what could not be completed and why.]
```

## Failure-mode adjustments

- 400 on effort carried over at `none` or `minimal`: start at `low`.
- Stops or pauses at an obstacle its own approach created: add the obstacle block.
- Gives in to pushback that was wrong, or digs in on a mistake: add the challenge block.
- Returns a different result than asked: say when to check with the user first.
- Too many or too few progress updates: give the interval and what to report.
- A message for others carries internal notes: give the audience and add the writing
  block.
- Animation warps or looks flat: describe the motion, add the animation block, and have it
  check between frames.
- Output is bent by instructions written for an older model: remove them one at a time.
- Quality drops or tokens rise mid-conversation: look for edits to earlier items, a model
  downgrade, or a changed end user, and append instead of editing.
- Cache misses on reusable instructions: move them from `instructions` into the first
  `developer` message.
