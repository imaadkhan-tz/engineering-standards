# Why this plugin looks the way it does

## Agents amplify whatever practice already exists

Coding agents are fast and capable, and they tend to fail in the same handful of ways. They add
scope nobody asked for. They catch everything and carry on. They write tests that check their own
mocks. They report "should work" without running anything. They add code instead of reusing it. And
they make a confident fix for the wrong root cause.

The evidence is consistent:
- In METR's 2025 randomised trial, experienced open-source developers took 19% longer with AI tools.
  They had forecast a 24% speed-up and still believed afterwards they had been 20% faster.
- GitClear's 2025 analysis found copy-pasted code overtaking moved (refactored) code for the first time.
- DORA's 2025 report describes AI as an amplifier of the system it lands in: strong practices get
  stronger, weak ones get worse.

None of these failures is new. Each one has a name, a canonical source and a known remedy in the
engineering literature: Ousterhout, Beck, Fowler, Nygard, the Google SRE books, the AWS Builders'
Library, OWASP, Kleppmann. This plugin turns that canon into instructions an agent follows, and into
checks that catch it when it doesn't.

## Guides and sensors

Instructions in prose are followed most of the time. If something must happen every time, it needs a
mechanism: a hook, a lint rule, a type checker, a test, a database constraint. So the plugin ships both:
- **Guides** steer the agent before it acts: a core of under 50 lines injected every session, topic skills that
  load when relevant (a hook names the matching ones, because the model skips skills on tasks it feels sure of), and Python and .NET packs that load by file type.
- **Sensors** check the result: hooks, repo templates for linters and analyzers, and fresh-context
  reviewer agents.

[enforcement.md](enforcement.md) lists exactly which rules are enforced and which are guidance.

## Small core, deep skills

Every line of always-loaded context costs attention on every task. The core holds four invariants and
about twenty habits. Depth lives in skills, which load only when their description matches the task,
and in references, which load only when a skill points to them. This follows Anthropic's guidance on
context engineering and the progressive-disclosure design of Agent Skills.

## Rules a principal engineer would accept

A rule earns its place only if it names a real failure that agents or engineers actually produce. Every
rule entry has:
- an ID
- an RFC 2119 level
- why it exists
- a bad and a good example
- what enforces it
- when it does not apply
- a primary source

Rules without exceptions read as dogma, and experienced engineers rightly ignore dogma. Where the canon
itself disagrees, the rule takes a position and says so. Examples: Ousterhout vs Clean Code on function
size, the test pyramid vs the trophy, whether fallbacks are good.

## The four invariants

Only four rules are written as hard lines:
- no claim without evidence
- no fix without a reproduction
- never weaken a test to get green
- no silent failure

These are the failures that turn into production incidents and lost trust. Everything else is
judgment, explained with its reasoning, because heavy emphasis makes models over-apply rules.

## Company conventions stay out

The public plugin holds standards that are true anywhere. Organisation-specific conventions live in a
private overlay ([overlays.md](overlays.md)), so the public repository can be shared at any moment.
