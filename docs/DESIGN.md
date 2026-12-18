# UX and Design Direction

## 1. Product identity

Use the product name **Santastic Sync** in project materials
unless the product owner chooses a new brand name.

The product should feel: - Trustworthy and private. - Simple enough for
a non-technical participant. - Festive without making the interface
visually noisy. - Clear about event status and next actions. - Calm and
explicit when an assignment cannot be made.

## 2. Visual system

### Color palette

Use the product-owner-selected palette consistently across every screen:

| Color | Hex | Primary use |
| --- | --- | --- |
| Evergreen | `#386641` | Brand surfaces, primary actions, selected navigation |
| Leaf green | `#6a994e` | Secondary actions, active controls, supportive accents |
| Light leaf | `#a7c957` | Progress, small highlights, decorative details |
| Warm cream | `#f2e8cf` | App canvas and translucent glass surfaces |
| Cranberry | `#bc4749` | Destructive actions, urgent states, restrained festive accents |

Use dark neutral text for readability and white/cream text on dark green
surfaces. Cranberry is not a success color. Do not use color alone to
communicate a status; pair color with clear labels and icons. Verify
text and control contrast in implementation, especially on translucent
surfaces.

### Typography

-   Use **Mountains of Christmas** for the wordmark and, sparingly, for
    short festive display moments such as a seasonal event title.
-   Use **Fraunces** for page and section headings to add warmth without
    making the interface feel ornamental.
-   Use **DM Sans** for body text, forms, navigation, buttons, and
    status labels.
-   Keep decorative typography out of long text and small controls.
    Provide suitable serif/sans-serif fallbacks and preserve readable
    sizing and line-height.

### Brand system

-   The wordmark is **Santastic Sync**. Keep the spelling and casing
    consistent.
-   Use a simple, original mark combining a paired ornament or holly
    detail with a subtle link/synchronization cue. Keep it legible at
    small sizes and avoid a detailed character illustration.
-   Use evergreen as the core brand color, warm cream as the grounding
    neutral, and cranberry only as a small seasonal accent.
-   Keep the overall expression calm, welcoming, and modern; avoid
    novelty Christmas graphics, noisy patterns, and excessive decoration.

### Glass surfaces and components

-   Use a warm cream canvas with subtle tonal gradients. Create depth
    through layered, translucent cream/white panels, a soft backdrop
    blur, a fine light border, and restrained diffuse shadows.
-   Keep glass effects behind content only. Text, controls, and status
    indicators must remain crisp and legible; never rely on blur to
    distinguish interactive elements.
-   Use a consistent large corner radius for major cards and a smaller,
    consistent radius for controls. Keep spacing generous and layouts
    uncluttered.
-   Use evergreen for primary calls to action, neutral glass for
    informational cards, and cranberry for destructive or urgent
    actions.

## 3. Reference adaptation and page consistency

Use the supplied sample UI as the visual reference for its rounded
modular cards, spacious dashboard composition, strong brand/header
region, clear typographic hierarchy, and prominent primary action.
Translate those patterns to event management and private gift exchange;
do not carry over travel-specific content or widgets.

Every page uses the same application shell: a consistent brand/header
bar, navigation and account controls, page-width grid, card treatment,
spacing scale, typography, form controls, buttons, and status styles.
Authentication and invitation-join screens may simplify the navigation,
but must retain the same palette, glass surfaces, type, and control
language. Pages may rearrange the shared grid to suit their content; they
must not introduce a separate visual theme.

All pages and workflows are card-based. Group related information and
controls into the same shared card patterns; do not create isolated
one-off visual treatments for forms, settings, or participant tools.

Adapt the sample's dashboard composition to the product:

-   Feature the current event or next action in a prominent card.
-   Use supporting cards for event readiness, participant counts, and
    safe draw/recovery status.
-   Keep event switching and create/join actions easy to find.
-   Show a participant only their own current recipient in the
    assignment view; never use a graph or layout that reveals other
    pairings.
-   On narrow screens, stack cards in a clear reading order and keep the
    primary action visible without horizontal scrolling.

## 4. Main application areas

### Authentication

-   Sign in / sign up through Cognito.
-   Clear return path to invitation/event.

### Events dashboard

-   List events the user belongs to.
-   Distinguish organizer and participant capabilities.
-   Show event status and next action.
-   Let event members open the display-name roster for events they have
    joined.

### Event creation

-   Event name.
-   Gift budget and one currency for the event; shipping is excluded.
-   Registration close date; no other event date fields in V1.
-   Create one single-use invitation link per invitee; each expires when
    the draw is performed.
-   Automatically include the organizer as a participant.

### Join event

-   Display event name and budget.
-   Collect participant profile with separate city and country inputs;
    country uses an ISO 3166-1 alpha-2 code.
-   Optionally collect the previous-year recipient email and explain
    that it means the person they gifted to last year. If supplied, it
    must match the prior-year participant registry.
-   Provide a privacy explanation.

### Wishlist

-   Private, event-specific wishlist.
-   Support text, links, and optional images uploaded by the wishlist
    owner.
-   When an item has no uploaded image, show the first letter of its
    title as its icon.
-   Explain that only the assigned Santa can view it after the draw.

### Organizer dashboard

-   Participant count and readiness.
-   Draw status.
-   Safe deterministic infeasibility and recovery status.
-   Show the participant roster only to members of that event. Keep the
    roster to participant display names; do not show private fields.
-   Never show assignment graph or secret participant fields.

### Participant assignment view

-   Reveal only the participant's current recipient.
-   Show recipient's permitted profile details and wishlist.
-   If reassigned, clearly indicate that the assignment has been
    updated, without revealing other people's changes.
-   At the top of the reveal, show a brief animation featuring a
    laughing Santa icon. Respect reduced-motion preferences and do not
    make the animation block access to the assignment.

### Participant dashboard notifications

-   Present assignment-available and assignment-changed notifications
    in the participant dashboard.
-   Keep notification text free of recipient names and other assignment
    details; link to the participant's own assignment view instead.

## 5. Interaction principles

-   Mobile-responsive first.
-   One clear primary action per screen.
-   Explain why city/country and previous-year recipient email are
    requested.
-   Distinguish event configuration from participant-private data.
-   Use explicit confirmation for the draw and other consequential
    actions, but not withdrawal: clicking **Withdraw/Drop Out** takes
    effect immediately.
-   Do not imply a draw succeeded until the backend confirms a published
    assignment version.
-   Make infeasibility actionable and understandable.
-   Never show internal assignment graph visualizations in the
    production organizer UI.

## 6. Privacy-oriented copy

Suggested explanation for previous-year input:

> Enter the email address of the person you gave a gift to last year. We
> use this only to avoid repeating the same giver-to-recipient pairing.

Suggested wishlist privacy copy:

> Your wishlist is private. After the draw, only the person assigned to
> gift you can view it.

Suggested assignment privacy copy:

> You can see only the person you are gifting to. The identity of your
> Secret Santa remains private.

Suggested recovery copy:

> Your assignment has changed because the event needed a valid redraw.
> Open your current assignment to see the updated recipient.

## 7. Accessibility

-   Keyboard-operable forms and dialogs.
-   Visible focus indicators.
-   Labels associated with inputs.
-   Accessible error text.
-   Sufficient contrast, including over glass surfaces and gradients.
-   Do not use color alone to communicate status.
-   Support screen-reader announcement when an assignment changes.

