# Progress Log

Append entries in reverse chronological order or chronological order
consistently. Current convention: chronological order.

## 2026-12-18 --- Assignment/repair engine finalized

### Completed

-   Received and documented the finalized pure-Python engine in
    `backend/assignment_and_repair_engine.py`.
-   Aligned `DATA_MODEL.md` and `ASSIGNMENT_ENGINE_CONTRACT.md` with the
    actual public functions, canonical location key, recovery payload,
    wishlist filtering, and hashed invitation helpers.
-   Removed arbitrary custom-exclusion entities and feature assumptions
    from the V1 design; V1 remains limited to the three locked rules.
-   Updated implementation status and open questions.

## 2026-12-17 --- Product and architecture specification

### Completed

-   Captured the Santastic Sync problem statement.
-   Defined the end-to-end event workflow.
-   Confirmed support for multiple independent events.
-   Locked exactly three assignment restrictions:
    1.  No self-assignment.
    2.  No repeat of the same directed giver-to-recipient pairing from
        last year.
    3.  No pairing within the same city and country.
-   Clarified that if A → B occurred last year, A → B is prohibited this
    year but B → A is allowed by the previous-year rule.
-   Selected email as the identifier for the person the participant
    gifted to last year.
-   Confirmed international city/country support.
-   Confirmed post-draw recovery may change already-viewed assignments;
    validity takes priority.
-   Confirmed privacy and mystery must be preserved.
-   Confirmed organizer is also a participant and must not see the
    assignment graph.
-   Confirmed React, TypeScript, Tailwind, Python, FastAPI, Amplify,
    Cognito, API Gateway, Lambda, DynamoDB, and AWS SAM direction.
-   Confirmed manual distribution of invitation links.
-   Deferred anonymous messaging and gift commitment protection to V2.
-   Documented AWS Free Tier caveats with official links.

### Current implementation status

-   No integrated application repository, frontend, backend, or AWS
    deployment exists.
-   Assignment-engine implementation/testing is in progress.
-   Backend integration is pending.

### Next

-   Confirm engine input/output interface.
-   Create repository scaffold.
-   Resolve open implementation decisions.
-   Build authentication and event foundation.
-   Integrate and validate the assignment engine.
-   Complete draw and recovery workflows.

## 2026-12-17 --- Product scope update

### Completed

-   Removed the optional exception-advice capability from product scope
    and aligned the product, architecture, and delivery documentation.

### Decisions

-   Record that the product relies on deterministic diagnostics and
    human operational decisions.

## 2026-12-17 --- Product name update

### Decisions

-   Updated the product name to Santastic Sync throughout the project
    documentation.

## 2026-12-17 --- Visual design direction

### Decisions

-   Set the app-wide color palette, Christmas-inspired typography and
    brand system, and consistent glassmorphic UI direction based on the
    supplied dashboard reference.

## 2026-12-17 --- Participant experience decisions

### Decisions

-   Allow event members to see the display-name roster only for events
    they have joined.
-   Support optional owner-uploaded wishlist item images, with an
    item-title initial as the no-image icon.
-   Use an animated laughing Santa icon for assignment reveal, with a
    reduced-motion alternative.
-   Show safe assignment status notifications in the participant
    dashboard.
-   Require consistent card-based UI across application pages.

## 2026-12-17 --- Product-owner decisions resolved

### Decisions

-   Set one currency per event and exclude shipping from the gift budget.
-   Make registration close date the only V1 event date; omit delivery,
    draw, and exchange dates.
-   Automatically enroll the organizer as a participant.
-   Make invitation links single-use and expire them when the draw is
    performed.
-   Make previous-year recipient email optional and validate supplied
    addresses against a private prior-year participant registry.
-   Collect city and country separately, use ISO 3166-1 alpha-2 country
    codes, and disallow location changes after the draw in V1.
-   Limit withdrawal to the participant themselves and make
    **Withdraw/Drop Out** immediate.
-   Allow human recovery actions to add a participant, postpone, cancel,
    or propose a formally approved waiver; never allow automatic
    waivers or organizer removal of another participant.
-   Retain previous-year recipient emails, the prior-year registry, and
    assignment data for one year while keeping the assignment graph
    backend-only.
-   Select an Asia AWS region, API Gateway HTTP API, and multi-table
    DynamoDB design. Require regular backups/exports and tested
    restoration.
-   Defer the exact post-Free-Tier migration choice between another AWS
    account and a portable server-hosted architecture.
-   Finalize assignment-engine integration documentation against the
    delivered pure-Python implementation.

### Open items

-   Numeric event capacity must be validated against Free Tier limits
    and real workload assumptions.
-   Engine integration details, formal waiver consent/approval,
    detailed DynamoDB schema, exact region, other-data retention,
    backup cadence, and eventual migration route remain open.

## Future entries

Use this template:

### YYYY-MM-DD --- Short title

**Completed** - ...

**Decisions** - ...

**Tests** - ...

**Blockers** - ...

**Next** - ...
