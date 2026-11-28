# SLOs, burn-rate alerting, runbooks and postmortems

Last verified: 2026-11-28.

## Contents
- Writing an SLI and SLO
- Error budgets and the policy
- Burn-rate alerting (99.9% table)
- What not to page on
- Runbooks
- Postmortems

## Writing an SLI and SLO

- Measure at the user boundary: the load balancer, the API gateway, or the client. Server-side timers miss
  requests that never reached the server and time spent queued in front of it.
- Express the SLI as good events over valid events: `requests to POST /orders that return non-5xx within 300 ms /
  all requests to POST /orders`. Exclude what you choose not to count (4xx from bad input, health checks) in
  writing.
- One SLO per user journey that matters (checkout, login, search), not per microservice. Internal services get
  SLOs when another team depends on them.
- Use a rolling window (28 or 30 days). Calendar windows reset the budget and invite end-of-month risk.
- Pick the target from what users need and what the dependencies can deliver. A service can't be more available
  than the product of its hard dependencies. 100% is never the target.
- Latency SLOs use a threshold on a percentile of the histogram, never an average (OBS-4, PERF-2).

## Error budgets and the policy

The budget is `1 - SLO` of valid events over the window: 99.9% over 30 days allows 0.1% bad events, about 43
minutes of total outage. Agree with product, in advance, what happens when it runs out: for example, feature
releases pause and reliability work takes priority until the budget recovers. A budget nobody acts on is just a
number.

## Burn-rate alerting (99.9% table)

Burn rate is how fast the budget is being spent relative to plan: a burn rate of 1 uses exactly the budget over
the window; 14.4 uses 2% of a 30-day budget in one hour. The SRE Workbook recommends multiwindow, multi-burn-rate
alerts. Its table is for a **99.9% SLO**:

| Severity | Long window | Short window | Burn rate | Budget consumed |
|---|---|---|---|---|
| Page | 1 hour | 5 minutes | 14.4 | 2% |
| Page | 6 hours | 30 minutes | 6 | 5% |
| Ticket | 3 days | 6 hours | 1 | 10% |

- Both windows must exceed the threshold: the long window gives precision, the short one makes the alert reset
  quickly after recovery.
- The error-rate threshold is `burn_rate × (1 - SLO)`: for 14.4 at 99.9%, an error ratio above 1.44%.
- For other targets, recompute rather than copy. At 99.99% the same burn rates mean much smaller absolute error
  ratios and low-traffic services will alert on a handful of failures; consider longer windows, synthetic
  traffic, or grouping low-traffic endpoints.
- Compute SLI metrics before any trace or log sampling (OBS-10).

## What not to page on

- Causes: CPU, memory, disk at 80%, pod restarts, a single dependency error. Put them on dashboards and in
  tickets; page only if they are an imminent risk with no symptom yet (a disk that will fill in 2 hours).
- Anything without a clear human action. If the response is "watch it", it is not a page.
- Every page is urgent, actionable, and links a runbook. Delete or downgrade alerts that page without action;
  review paging volume regularly.

## Runbooks

A runbook is linked from the alert (`runbook_url` annotation) and answers, in order:
1. What the alert means for users, in one sentence.
2. The dashboard and the queries to confirm it.
3. The first safe mitigations: roll back the last deploy, disable the flag, shed a tenant, scale out, fail over.
   Mitigate first, diagnose second.
4. How to tell it worked.
5. Escalation: who owns the dependency, how to reach them.
6. Known causes from past incidents, with links to their postmortems.

Keep commands copy-pasteable and safe by default (read-only first). A runbook that hasn't been used or reviewed
in six months is probably wrong.

## Postmortems

Write one for every incident that consumed meaningful error budget or that users noticed. Blameless means the
writeup assumes people acted reasonably with what they knew, and asks what in the system made the mistake easy
and the impact large.

Template:
- **Summary:** what happened, impact in user terms (who, how many, how long), budget consumed.
- **Timeline:** UTC timestamps from first trigger to full recovery, including when it was detected and by what.
- **Contributing factors:** plural. Technical and organisational. Avoid a single "root cause" and avoid naming
  individuals as causes.
- **What went well / what was lucky.**
- **Action items:** each with an owner, a due date, a tracking ticket, and a type (prevent, detect, mitigate).
  Prefer items that remove a class of failure (a guard, an automated check, a lint rule) over "be more careful".
- **Review:** the postmortem is reviewed by people outside the team, and action items are tracked to completion.

Sources: Google SRE Workbook, "Alerting on SLOs", https://sre.google/workbook/alerting-on-slos/ ; "Implementing
SLOs", https://sre.google/workbook/implementing-slos/ ; "Error budget policy",
https://sre.google/workbook/error-budget-policy/ ; SRE book, "Monitoring Distributed Systems",
https://sre.google/sre-book/monitoring-distributed-systems/ and "Postmortem Culture",
https://sre.google/sre-book/postmortem-culture/
