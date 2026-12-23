# 005. One product for one firm; the lab is frozen

Status: Accepted
Date: 2026-12-22

## Context

Two lines of work grew apart after 11 December 2026. `main` got a short core
menu and the payment-request module. The `lab` branch followed a 27-task build
plan for a budget, a document archive and AI filing. Seven tasks were merged
there; four of its thirteen menu screens are still placeholders, and it has no
payment requests. Both lines redesigned the same menu, and both added a
migration on top of `v202`.

The plan records what the director needs, but nothing built from it had been
tried on a real job, and nobody could say whether its AI steps would help.
Issues #18 and #19 also describe a third direction, a subscription product for
many companies.

## Decision

- `main` is the only product, and it serves one firm.
- `lab` is frozen: no new tasks, nothing deleted. A piece moves to `main` only
  when somebody at the firm needs it.
- Nothing new is built until the director or an engineer names a job they
  already do by hand. Payment requests come first, until one engineer has made
  about five real ones.

We considered merging `lab` whole, which would bring empty screens and
unproven work into the version people use, and carrying on with its plan,
which puts most of the building before the first evidence that it is wanted.

## Consequences

- The budget calculation engine (pull request #71, against `lab`) is the first
  candidate to move, once the director confirms its rules.
- Moving anything with tables from `lab` needs its migration rebased onto
  `main`'s current head.
- The longer `lab` stays frozen, the more a move costs. That is accepted.
- The subscription work in #18 and #19 waits until the firm uses the product
  every week.
- To reverse this, resume the plan in `docs/pm-control/` on `lab`.
