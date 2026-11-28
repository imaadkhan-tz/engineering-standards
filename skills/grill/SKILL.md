---
name: grill
description: Use when the user has an idea, feature or plan that is still loose and wants to be interviewed until it is unambiguous before any design or code is written.
disable-model-invocation: true
argument-hint: "[idea, ticket or plan file]"
---

# Grill

Interview the user down the design tree, one question at a time, until every decision that would
change the design has an answer. Each question comes with your recommended answer and the reason,
so the user can accept with one word and spend their attention on the questions where they
disagree. The product is a short record of decisions that a fresh session could build from.

Topic: `$ARGUMENTS`

## Process
1. **Read before asking.** Read the plan, ticket or file named in the topic, the CLAUDE.md, and the
   code the idea touches: the modules it would change, their callers, existing patterns for the same
   job. Anything the code can answer, answer from the code and do not ask. Done when you can state
   in three sentences what exists today and what the idea changes.

2. **Draft the design tree.** List the decisions the idea needs, as a tree: parent decisions
   (scope, who the user is, where state lives, sync or async, the public contract, the data model)
   before the child decisions that depend on them. Mark each decision as one-way (hard to reverse:
   schemas, public APIs, data ownership, security model) or two-way. Done when the tree exists; keep
   it to yourself, it is your agenda.

3. **Ask one question at a time, top of the tree first.** Use the AskUserQuestion tool when it is
   available; otherwise ask in chat. Each question has:
   - the decision, in one sentence, with why it matters now;
   - two to four concrete options, your recommended one first and labelled "(recommended)";
   - one line on the trade-off of each, including what it makes hard later.

   Ask about one-way decisions with more care and at least one failure scenario. Skip two-way
   decisions where your recommendation is low risk: decide them, note the assumption, and tell the
   user in the summary. Done when the user has answered or explicitly deferred the question.

4. **Follow the answer down.** After each answer, prune the branches it closes, add any it opens,
   and push back once if the answer conflicts with the code, an earlier answer or a constraint you
   found (say which). Then ask the next question. Done when every branch is decided, deferred with a
   named owner, or assumed with a stated default.

5. **Stop at unambiguous.** The plan is unambiguous when two engineers given the summary would build
   the same interfaces, data model and error behaviour. Stop asking then, even if questions remain
   that are implementation detail. Done when you can say which decisions remain and why they do not
   change the design.

6. **Write the summary** in chat, and offer to save it (default `docs/decisions/<slug>.md`, or the
   repo's existing location) or to feed it to `/standards:spec`. Done when the summary is shown.

## Output
```
## Decisions: <topic>
Context: <two sentences: what exists, what changes>

| # | Decision | Choice | Why | Reversible? |
|---|---|---|---|---|
| 1 | Where is the cancel window enforced? | Service layer, UTC | One rule for API and admin tool | two-way |

Assumed (not asked): <decision: default, one line each>
Deferred: <decision: owner, by when>
Out of scope: <items the user ruled out>
Open risks: <one line each>
Next: /standards:design for <the decision that still has real alternatives> | /standards:spec
```

## What not to do
- Do not ask more than one question per message, or bundle sub-questions into one.
- Do not ask what the code, the docs or the git history can answer.
- Do not ask open-ended questions ("any other requirements?") without a recommended answer.
- Do not ask about naming, file layout or other details that do not change the design.
- Do not write code or a design during the interview.
- Do not keep grilling after the plan is unambiguous.

Sources: Matt Pocock, `grill-me` (https://github.com/mattpocock/skills); Harper Reed, "My LLM
codegen workflow atm" (https://harper.blog/2025/02/16/my-llm-codegen-workflow-atm/), whose
brainstorm prompt asks one question at a time.
