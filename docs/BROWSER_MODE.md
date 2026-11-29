# Bib browser mode

When the Mac has Wi-Fi, Bib can drive Safari and Chrome: open sites, search, scroll, find text, click links and buttons, fill fields and read the page.
Everything that only needs the page already on screen keeps working offline.

## How it works

1. `engine/browser.py` parses the prompt deterministically into one browser intent.
   The local decision model and its frozen Contract v2 schema are unchanged.
2. Bib picks the browser: the frontmost one, else the one named in the prompt ("in Safari"), else a running one, else the default browser.
   `plov-ax browser-pick` skips headless automation Chromes that share Chrome's bundle id, so Bib always drives the window the person can see.
3. Navigation runs through Accessibility on that exact process.
   `plov-ax web-nav` raises the window, writes the URL into the address bar and presses Return.
   `web-tabs` lists and selects tabs, and `web-history` presses the toolbar Back, Forward and Reload buttons, which works on every keyboard layout.
   AppleScript is only a fallback when exactly one instance of the browser runs, and it receives URLs as arguments, never as script text.
4. Page content comes from the browser's own accessibility tree (`AXWebArea`) through `plov-ax web-dump`, with batched attribute reads and node and time budgets.
   Chrome and Safari ship with "Allow JavaScript from Apple Events" switched off, so Bib needs no developer setting.
5. `plov-ax web-act` re-finds an element by its child-index path, checks its role and label, and falls back to a label search when the page changed.

## Online and offline

| Works offline on a loaded page | Needs Wi-Fi |
|---|---|
| summarize (local Qwen), read, scroll, find, list and switch tabs, click, fill, submit | open a site, search, new tab with a site, guides that open a site, back, forward, reload |

Every result carries a `source_label`, for example `Online · Google Chrome` or `Offline · Safari page, on-device`.
When the Mac is offline, online-only commands answer with `Online only · <browser> · Mac is offline` and do nothing.
Bib itself uploads nothing in browser mode (`bytes_sent_cloud: 0`); the browser loads the pages the person asked for.

## Settings

The Settings window (Safety tab, "Browser Mode" card) controls browser mode through `POST /api/settings`:

- "Control Safari & Chrome" turns browser routing on or off (`browser_mode_enabled`); when off, browser prompts go to the normal desktop pipeline.
- "Form Name" and "Form Email" (`browser_profile_name`, `browser_profile_email`) win over `BIB_USER_NAME` / `BIB_USER_EMAIL` and the macOS account name.
- Offline-Only Mode (Privacy & Partners) keeps browser mode on loaded pages only, and the answer is labelled `Online only · <browser> · Offline-Only Mode is on`.
- When macOS reports no network (`network_online: false`), online-only commands are refused the same way as with the built-in probe.
- Dry-Run Mode previews navigation and actions without touching the browser.
- The approval policy does not loosen browser mode: clicks, fills and submits always ask first.

## Safety rules

- Clicks, field fills and form submits never run directly: they come back as an approval card (`requires_approval: true`).
- Payments, orders, sending or posting, destructive actions, account security changes and submits on pages with password or card fields also require 2FA (`requires_confirmation: true`); approving without confirmation returns HTTP 403.
- Bib never types into password, passcode, PIN, one-time code, card number, CVV or IBAN fields, even when asked; `plov-ax web-act` refuses them as well.
- Form filling uses only local details: the Settings window name and email, else `BIB_USER_NAME` (default: the macOS account's full name) and `BIB_USER_EMAIL` from `.env`.
- Filling never submits; submitting is a separate, approval-gated step.
- Page text is treated as untrusted content in the summary prompt.
- Keystrokes (find bar) are only sent after `app-front` confirms the browser is frontmost.

## Demo script (8 scenarios)

Open the Bib HUD with the browser in front and type or say each prompt.
Approve cards with Return.

| # | Prompt | What Bib does |
|---|---|---|
| 1 | `open Gmail and show me how to make a filter` | Opens Gmail, waits for the inbox, flies to the search-options button and lists the three filter steps. Signed out, it points at the sign-in link and says it never types passwords. |
| 2 | `search flights Berlin to Paris on Google Flights` | Opens Google Flights with the route filled in. |
| 3 | `summarize this page` | Reads the visible page through AX and summarizes it with the local model, labelled offline. |
| 4 | `go to httpbin.org/forms/post`, then `fill this form with my name` | Shows an approval card with each field and value, then fills the customer name and does not submit. |
| 5 | `submit this form` | Finds "Submit order", classifies it as an order, and holds it behind 2FA. |
| 6 | `open a new tab with wikipedia`, then `scroll down`, `scroll to the top` | Opens a tab and scrolls with the scroll wheel, whatever has focus. |
| 7 | `find 'did you know' on this page` | Uses the browser's find bar, then points at the match. |
| 8 | `what tabs do I have open?`, `switch to tab 1`, `go back` | Lists tabs, selects one through AX, presses the toolbar Back button. |

Also supported: `click Sign in`, `type hello into the search box`, `next tab`, `reload`, `read this page`, `google best pizza berlin`, `search youtube for lofi beats`, and German forms such as `öffne gmail`.
`open Safari and go to apple.com` runs the second part in that browser, while `open Safari` alone is left to the desktop pipeline, which launches the app.
`go to apple.com and click Store` opens the page and points at "Store"; the click stays a separate command behind the approval card.
Other chained desktop requests ("new tab, then ...") go to the multi-step planner.

## Verified on the Mac Studio

All eight scenarios ran end to end against a live engine on Chrome 158 and Safari 27 (macOS 27) on 28 Nov 2026.
Typical latencies: open or search 1.5 to 3 s including page load, summary 1.5 to 2 s, fill plan 0.2 s, tab list 0.1 to 0.3 s.

## Known limits

- Pure canvas pages without accessibility (some games and whiteboards) expose no elements to click.
- An app-modal Chrome dialog, such as "Allow remote debugging?", blocks all input to that Chrome process until it is answered; Bib reports the failure instead of acting elsewhere.
- Guides are curated for Gmail filters, Gmail compose and YouTube search; other "show me how" goals fall back to the local decision model pointing at one starting element.
