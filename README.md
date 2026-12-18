# Santastic Sync

**A privacy-first, disruption-resilient Secret Santa platform for people
in different cities and countries.**

> Run a Christmas gift exchange for friends in different cities. Set a
> budget, let people share a wishlist privately, and tell each person
> who they drew. The hard part is making a valid draw when some pairs
> are off-limits, then handling a late dropout without revealing the
> assignments.

## The problem

A basic Secret Santa draw is easy when every participant is available
and every pairing is allowed. Real exchanges have constraints: nobody
should draw themselves, a giver should not repeat the same directed
pairing from last year, and participants in the same city should not be
paired. The situation becomes harder when somebody withdraws after
assignments have been released.

The product must recover from that disruption without exposing the
secret assignment graph.

## Product solution

Santastic Sync provides: - Multiple independent Secret Santa
events. - Event budgets and shareable invitation links. - Private
participant wishlists. - Three deterministic assignment restrictions. -
A mathematically validated one-to-one draw. - Private assignment
reveal. - Post-draw dropout recovery that prioritizes a valid assignment
and minimizes unnecessary changes. - Deterministic infeasibility
diagnostics and organizer operational status without revealing secret
assignments. - Single-use invitations that expire at the draw, one
currency per event, a registration close date, and optional prior-year
recipient validation.

**Core philosophy:** Deterministic algorithms guarantee assignment
correctness; humans retain control of operational decisions.

## Baseline assignment rules

1.  No self-assignment.
2.  If A gave a gift to B last year (A → B), A → B is prohibited this
    year; B → A is allowed.
3.  A giver and recipient cannot have the same normalized
    city-and-country identity.

There are no other assignment restrictions in V1. Reciprocal assignments
are not independently prohibited.

## Technology direction

  -----------------------------------------------------------------------
  Layer                               Selected technology
  ----------------------------------- -----------------------------------
  Frontend                            React, TypeScript, Tailwind CSS

  Frontend hosting                    AWS Amplify

  Authentication                      Amazon Cognito

  API                                 API Gateway HTTP API

  Backend                             Python, FastAPI

  Compute                             AWS Lambda

  Database                            Amazon DynamoDB (multi-table)

  Infrastructure                      AWS SAM

  Tests                               Pytest

  -----------------------------------------------------------------------

The problem brief highlights Amplify, Cognito, Lambda, and DynamoDB.
This project plans to use all four functionally. The official hackathon
requirement is to use AWS and demonstrate that usage; the four
highlighted services are the selected architecture, not four
independently stated judging requirements.

## Documentation map

Start with `AGENTS.md` if using an AI coding agent.

  --------------------------------------------------------------------------
  Document                               Purpose
  -------------------------------------- -----------------------------------
  `AGENTS.md`                            Instructions and non-negotiable
                                         rules for coding agents

  `docs/PRODUCT_SPEC.md`                 Product scope and requirements

  `docs/USER_FLOWS.md`                   Organizer and participant journeys

  `docs/BUSINESS_RULES.md`               Exact assignment and event rules

  `docs/ARCHITECTURE.md`                 System architecture and portability

  `docs/TECH_STACK.md`                   Technology choices and
                                         responsibilities

  `docs/DATA_MODEL.md`                   Logical data entities and privacy

  `docs/API_SPEC.md`                     Proposed HTTP API contract

  `docs/ASSIGNMENT_ENGINE_CONTRACT.md`   Engine integration boundary

  `docs/SECURITY_PRIVACY.md`             Access control and privacy
                                         invariants

  `docs/DEPLOYMENT.md`                   AWS deployment, cost, and
                                         portability

  `docs/TESTING.md`                      Required test strategy

  `docs/DESIGN.md`                       UX principles

  `docs/DECISIONS.md`                    Locked, proposed, and open
                                         decisions

  `docs/STATUS.md`                       Current implementation state and
                                         next work

  `docs/PROGRESS_LOG.md`                 Dated project activity log

  `docs/ROADMAP.md`                      MVP and V2 boundaries

  `docs/OPEN_QUESTIONS.md`               Unresolved implementation decisions

  `docs/HACKATHON_REQUIREMENTS.md`       Hackathon brief, rules, and
                                         submission checklist

  `docs/ACCEPTANCE_CRITERIA.md`          Observable MVP acceptance criteria

  `docs/GLOSSARY.md`                     Domain terminology
  --------------------------------------------------------------------------

## Repository state

This package is a project specification and AI-coding context snapshot.
The assignment/repair engine has been implemented and tested in
`backend/assignment_and_repair_engine.py`; application integration,
frontend, AWS deployment, and end-to-end verification remain in progress.

At this snapshot: - No integrated application deployment has been established yet.
- The finalized engine module is present, but backend/API integration
  is not complete.
- Open implementation decisions are listed in `docs/OPEN_QUESTIONS.md`.

## Development setup

The pure-Python assignment engine is present, but integrated application
dependency manifests and a complete frontend/backend scaffold are not
yet established. Do not invent setup commands. Once the scaffold is
complete, add verified commands for: - Frontend installation, local
development, build, and tests. - Backend installation, local
development, and tests. - Local DynamoDB or test database setup, if
selected. - AWS SAM build, local invocation, deployment, and teardown.

## Important project constraints

-   The organizer is also a participant and must not gain access to the
    assignment graph.
-   The organizer is automatically enrolled as a participant when
    creating an event.
-   A participant can see only their own recipient and that recipient's
    wishlist.
-   Previous-year partner data is private.
-   Prior-year recipient email and assignment data are retained for one
    year; the assignment graph remains backend-only.
-   The V2 features are anonymous messaging and gift commitment
    protection.
-   AWS region must be in Asia. AWS portability is a design goal; a free
    AWS account is not a one-year hosting guarantee.

## Hackathon context

The project is being prepared for Winter Hacks 2026. See
`docs/HACKATHON_REQUIREMENTS.md` for the official event links, timing,
AWS demonstration requirement, judging criteria, and deliverables.
