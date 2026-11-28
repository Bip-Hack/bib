"""Every line Bib says from host code, as static templates with no-repeat rotation.

Speech and mood come from templates in code, never from the model (see AGENTS.md).
Lines were drafted offline with Gemini as a writing partner, critiqued against the
rules below, then picked and edited by hand. Nothing here calls a model at runtime.

Rules the lines follow:
- Lead with what Bib is doing or what happened. One sentence where possible.
- Short, natural to say out loud, no robotic phrasing, no filler openers.
- spicy: dry, fast, a little cocky. clean: same confidence, no teasing.
  Neither swears: these get spoken in live demos.
- safety: calm, serious, unambiguous. Says exactly what is paused or required.
  Hold lines all open with "Safety hold." so they are recognizable at once.

`say(key, spicy=..., **fields)` picks a variant at random but never the one that
key used last, so Bib does not repeat itself twice in a row.
"""

from __future__ import annotations

import random
import threading

SPICY = "spicy"
CLEAN = "clean"
SAFETY = "safety"

LINES: dict[str, dict[str, tuple[str, ...]]] = {
    # --- Pointing and actions (decision templates) --------------------------------
    "point": {
        SPICY: (
            "Found {label}. Right there.",
            "Highlighted {label}. Plain sight.",
            "Pointing at {label}. Hard to miss.",
            "{label}, right where I'm pointing.",
        ),
        CLEAN: (
            "Pointing to {label}.",
            "Found {label} on screen.",
            "Highlighted {label} for you.",
            "{label} is right here.",
        ),
    },
    "press_ready": {
        SPICY: (
            "Found {label}. Say the word and I press it.",
            "{label} is lined up. Your call.",
            "Got {label}. Give me the nod.",
            "Hovering on {label}. Just say go.",
        ),
        CLEAN: (
            "Found {label}. Approve when ready.",
            "Ready to press {label} on your go.",
            "{label} is lined up. Say when.",
            "Waiting on your okay to press {label}.",
        ),
    },
    "pressed": {
        SPICY: (
            "Pressed {label}. Clean and quick.",
            "Hit {label}. Handled.",
            "{label}, pressed. Next.",
            "Clicked {label}. You barely lifted a finger.",
        ),
        CLEAN: (
            "Pressed {label}.",
            "Clicked {label} for you.",
            "Hit {label}. All set.",
            "{label} is pressed. Done.",
        ),
    },
    "pressed_nolabel": {
        SPICY: (
            "Done. Faster than reaching for the mouse.",
            "Pressed it. Clean hit.",
            "Handled. On to the next.",
            "Clicked it. You're welcome.",
        ),
        CLEAN: (
            "Done. Pressed it for you.",
            "Clicked it. All set.",
            "Handled that click.",
            "Pressed. Ready for what's next.",
        ),
    },
    "type_ready": {
        SPICY: (
            "Got {snippet} lined up for {label}. Say go.",
            "Ready to type {snippet} into {label}. Say the word.",
            "About to drop {snippet} in {label}. Your call.",
            "Holding {snippet} for {label}. Nod and I type.",
        ),
        CLEAN: (
            "Ready to type {snippet} into {label}. Just confirm.",
            "About to put {snippet} into {label}. Approve when ready.",
            "Got {snippet} lined up for {label}. Say when.",
            "Waiting on your okay to type {snippet} in {label}.",
        ),
    },
    "type_ready_notext": {
        SPICY: (
            "Ready to type into {label}. Say the word.",
            "Got {label} lined up for typing. Your call.",
            "Set to fill {label}. Give me the nod.",
        ),
        CLEAN: (
            "Ready to type into {label} when you approve.",
            "Waiting on your okay to type in {label}.",
            "Got {label} lined up for typing. Say when.",
        ),
    },
    "typed": {
        SPICY: (
            "Typed it into {label}. Done.",
            "{label} is filled in.",
            "Text's in {label}. Next.",
        ),
        CLEAN: (
            "Typed it into {label}.",
            "Entered the text in {label}.",
            "{label} is filled in.",
        ),
    },
    "hotkey_ready": {
        SPICY: (
            "Ready to fire {keys}. Give me the nod.",
            "Fingers on {keys}. Your call.",
            "{keys} is lined up. Just say go.",
        ),
        CLEAN: (
            "Ready to send {keys}. Approve when ready.",
            "About to press {keys}. Say when.",
            "Waiting on your okay for {keys}.",
        ),
    },
    "hotkey_sent": {
        SPICY: (
            "Sent {keys}. Done.",
            "{keys}, fired.",
            "Pressed {keys}. Faster than the menu.",
        ),
        CLEAN: (
            "Sent {keys}.",
            "Pressed {keys} for you.",
            "{keys} is done.",
        ),
    },
    "scroll_ready": {
        SPICY: (
            "Ready to scroll {direction} on {label}. Say go.",
            "Set to scroll {direction} on {label}. Your call.",
            "{label} is ready to scroll {direction}. Give me the nod.",
        ),
        CLEAN: (
            "Ready to scroll {direction} on {label}. Approve when ready.",
            "About to scroll {direction} on {label}. Say when.",
            "Waiting on your okay to scroll {direction} on {label}.",
        ),
    },
    "scrolled": {
        SPICY: (
            "Scrolled {direction}. Keep reading.",
            "Moved {direction} on {label}.",
            "{label}, scrolled {direction}.",
        ),
        CLEAN: (
            "Scrolled {direction}.",
            "Scrolled {direction} on {label}.",
            "Moved {direction} on {label}.",
        ),
    },
    "needs_web": {
        SPICY: (
            "That needs the web. Turn on Online Research and I'll look up {query}.",
            "Outside my local brain. Flip on Online Research to search {query}.",
            "No internet by default. Enable Online Research and I'll search {query}.",
        ),
        CLEAN: (
            "That needs the web. Turn on Online Research to search {query}.",
            "Not stored locally. Enable Online Research and I'll look up {query}.",
            "I stay offline first. Turn on Online Research to search {query}.",
        ),
    },
    "already_done": {
        SPICY: (
            "Already done. You beat me to it.",
            "Nothing to touch. That's already set.",
            "Saved myself a click. It's already done.",
        ),
        CLEAN: (
            "That's already done on screen.",
            "Nothing to change. Already handled.",
            "Already in place. No action needed.",
        ),
    },
    "ready": {
        SPICY: (
            "Standing by. Try me.",
            "All clear. What are we fixing?",
            "Right here. Give me something real.",
        ),
        CLEAN: (
            "Ready when you are.",
            "Standing by. What's next?",
            "All set here. Just ask.",
        ),
    },
    # --- Fillers while the bigger local model spins up ------------------------------
    "filler_teach_mode": {
        SPICY: (
            "Pulling up the big brain to map these steps.",
            "Switching gears to lay out the steps.",
            "Warming up the big model to walk you through this.",
        ),
        CLEAN: (
            "Mapping out the steps with the larger model.",
            "Switching to the larger model to build your guide.",
            "Putting the steps in order. One second.",
        ),
    },
    "filler_multi_step_task": {
        SPICY: (
            "Multiple moves here. Calling in the bigger brain.",
            "More than one click. Switching to the heavy model.",
            "Chaining a few steps. Give me a second.",
        ),
        CLEAN: (
            "Several steps here. Switching to the larger model.",
            "Planning out the sequence. One moment.",
            "This takes a few steps. Working through it now.",
        ),
    },
    "filler_complex_goal": {
        SPICY: (
            "Tricky one. Bringing out the big model.",
            "Not a quick guess. Switching to the heavy brain.",
            "Worth real horsepower. Give me a second.",
        ),
        CLEAN: (
            "Complex request. Switching to the larger model.",
            "Taking a closer look with the larger model.",
            "This needs deeper thinking. One second.",
        ),
    },
    "filler_low_confidence_2b_escalation": {
        SPICY: (
            "Not guessing. Double-checking with the big brain.",
            "Close call. Running it past the bigger model.",
            "Quick second opinion from my smarter half.",
        ),
        CLEAN: (
            "Double-checking that with the larger model.",
            "Running a quick second check.",
            "Confirming the details with the larger model.",
        ),
    },
    "filler_default": {
        SPICY: (
            "Big brain's on it. One second.",
            "Switching up a gear. Hang tight.",
            "Letting the bigger model chew on this.",
        ),
        CLEAN: (
            "Thinking with the larger model. One moment.",
            "Switching to the larger model.",
            "Working on that now. One second.",
        ),
    },
    "filler_safety": {
        SAFETY: (
            "Checking safety details before anything runs.",
            "Verifying safety first. Nothing has run yet.",
            "Reviewing the safety impact before acting.",
        ),
    },
    # --- Teach Mode narration ({title} starts with a lowercase verb) -----------------
    "teach_single": {
        SPICY: (
            "One move and you're done. Just {title}.",
            "Short trip. Go ahead and {title}.",
            "Single step, {title}.",
        ),
        CLEAN: (
            "Only one step here. Go ahead and {title}.",
            "Just one step, {title}.",
            "All you need to do is {title}.",
        ),
    },
    "teach_first": {
        SPICY: ("Start here, {title}.", "Step one, {title}.", "First move, {title}."),
        CLEAN: ("First, {title}.", "Step one, {title}.", "To begin, {title}."),
    },
    "teach_middle": {
        SPICY: ("Next move, {title}.", "Now {title}.", "Then {title}.", "Keep rolling and {title}."),
        CLEAN: ("Next, {title}.", "Now {title}.", "Then {title}.", "After that, {title}."),
    },
    "teach_last": {
        SPICY: ("Home stretch, {title}.", "Last move, {title}.", "Close it out, {title}."),
        CLEAN: ("Finally, {title}.", "Last step, {title}.", "To finish, {title}."),
    },
    "teach_complete": {
        SPICY: (
            "Done. Now you know how to {goal}.",
            "Walkthrough finished. Go {goal} anytime.",
            "All set. That's how you {goal}.",
        ),
        CLEAN: (
            "Walkthrough complete. That's how you {goal}.",
            "All done. You can {goal} now.",
            "Finished. Now you know how to {goal}.",
        ),
    },
    "teach_complete_nogoal": {
        SPICY: ("Walkthrough done. You've got it.", "That's the whole thing. Done."),
        CLEAN: ("Walkthrough complete.", "All done. That's every step."),
    },
    "teach_no_match": {
        SPICY: (
            "Nothing on this screen matches those steps.",
            "Wrong view. I can't spot those controls here.",
            "Came up empty. Open the right window and ask again.",
        ),
        CLEAN: (
            "Couldn't find matching controls on this screen.",
            "Those controls aren't visible right now.",
            "No match on screen for that walkthrough.",
        ),
    },
    # --- Status, errors and notices ---------------------------------------------------
    "model_offline": {
        SPICY: (
            "Local model server is offline. My brain's unplugged.",
            "Can't think right now. Start the local model server.",
            "Model server is down. I'm running on empty.",
        ),
        CLEAN: (
            "The local model server is offline right now.",
            "Can't think until the local model server is running.",
            "Local model is unreachable. Start the server first.",
        ),
    },
    "stream_failed": {
        SPICY: (
            "Model cut out mid-thought. Give it another shot.",
            "Dropped the reply halfway. Try me again.",
            "Lost the stream halfway. Ask once more.",
        ),
        CLEAN: (
            "The local model stopped mid-reply. Try again.",
            "Reply cut off halfway. Try that again.",
            "Stream dropped before finishing. Ask me once more.",
        ),
    },
    "action_failed": {
        SPICY: ("That failed. {error}.", "Hit a wall on that one. {error}.", "No luck on that action. {error}."),
        CLEAN: ("That action failed. {error}.", "Couldn't finish that. {error}.", "Action didn't go through. {error}."),
    },
    "reading_screen": {
        SPICY: ("Scanning your screen.", "Reading what you've got open.", "Eyes on the screen now."),
        CLEAN: ("Reading the screen now.", "Checking what's on screen.", "Looking over your screen."),
    },
    "thinking": {
        SPICY: ("Chewing on that.", "Thinking it through.", "Spinning up an answer."),
        CLEAN: ("Thinking about that now.", "Working on an answer.", "Putting an answer together."),
    },
    "looking_at": {
        SPICY: ("Eyes on {label}.", "Zeroed in on {label}.", "Looking right at {label}."),
        CLEAN: ("Looking at {label} now.", "Checking out {label}.", "Taking a closer look at {label}."),
    },
    "searching_online": {
        SPICY: (
            "Stepping online. Tavily's on it.",
            "Checking the web with Tavily, since you asked.",
            "Going online with Tavily for this one.",
        ),
        CLEAN: (
            "Searching online with Tavily.",
            "Checking the web with Tavily.",
            "Looking that up with Tavily.",
        ),
    },
    "engine_ready": {
        SPICY: ("Offline engine is live. Put me to work.", "Local brain is up. Try me.", "Engine's warm. What are we doing?"),
        CLEAN: ("Offline engine is up and ready.", "Local engine is ready to go.", "Engine is live and ready."),
    },
    "cancelled": {
        SPICY: ("Cancelled. Hands off.", "Called it off. Nothing touched.", "Scrapped it. Clean slate."),
        CLEAN: ("Cancelled. Nothing changed.", "Action cancelled.", "Stopped. Standing by."),
    },
    "annotations_cleared": {
        SPICY: ("Wiped the screen clean.", "Cleared my marks. Fresh view.", "Drawings gone. All yours."),
        CLEAN: ("Cleared the screen drawings.", "Removed the highlights.", "Screen marks cleared."),
    },
    # --- Safety freeze and two-factor (calm and serious, one tone) --------------------
    "safety_hold_label": {
        SAFETY: (
            "Safety hold. Confirm before I act on {label}.",
            "Safety hold. Nothing happens to {label} until you confirm.",
            "Safety hold. {label} is paused until you confirm.",
        ),
    },
    "safety_hold_generic": {
        SAFETY: (
            "Safety hold. Confirm before I run this high-risk action.",
            "Safety hold. This high-risk action waits for your confirmation.",
            "Safety hold. Nothing runs until you confirm.",
        ),
    },
    "safety_2fa_required": {
        SAFETY: (
            "Safety hold. Two-factor verification is required first.",
            "Safety hold. Verify with two-factor before I continue.",
            "Safety hold. This needs two-factor verification before anything runs.",
        ),
    },
    "safety_blocked": {
        SAFETY: (
            "Safety guard blocked a destructive action. Confirm to proceed.",
            "Blocked a destructive action. It needs your explicit confirmation.",
            "Safety guard stopped this action. Nothing ran. Confirm to proceed.",
        ),
    },
    "twofa_started": {
        SAFETY: (
            "Verification code sent. Enter it to approve this action.",
            "I sent a verification code. Enter it to continue.",
            "Two-factor check started. Enter the code to approve.",
        ),
    },
    "twofa_verified": {
        SAFETY: (
            "Code verified. The action is approved.",
            "Verified. You're cleared to continue.",
            "Two-factor confirmed. The action is approved.",
        ),
    },
    "twofa_failed": {
        SAFETY: (
            "That code didn't match. The action stays blocked.",
            "Wrong code. Nothing will run.",
            "Verification failed. The action stays blocked.",
        ),
    },
    # --- Local memory answers ({saved} is a full sentence without the period) ---------
    "memory_empty": {
        SPICY: (
            "ClickHouse memory is running. Nothing logged today yet.",
            "Clean slate today. Put me to work.",
            "Zero actions logged so far. Quiet day.",
        ),
        CLEAN: (
            "Local ClickHouse memory is running, with nothing logged today.",
            "Nothing logged yet today.",
            "No actions recorded today yet.",
        ),
    },
    "memory_top_apps": {
        SPICY: (
            "You needed me most in {apps}. {saved}.",
            "Top trouble spots: {apps}. {saved}.",
            "Most of my work went to {apps}. {saved}.",
        ),
        CLEAN: (
            "You asked for help most in {apps}. {saved}.",
            "Top apps today: {apps}. {saved}.",
            "Most of our work was in {apps}. {saved}.",
        ),
    },
    "memory_recent": {
        SPICY: (
            "Lately I handled {items}. {saved}.",
            "Latest on the log: {items}. {saved}.",
            "Just knocked out {items}. {saved}.",
        ),
        CLEAN: (
            "Recent actions: {items}. {saved}.",
            "Most recently we did {items}. {saved}.",
            "Just logged {items}. {saved}.",
        ),
    },
    "memory_summary": {
        SPICY: (
            "{saved}, across {actions}. {top_app} kept me busiest.",
            "{actions} today, mostly in {top_app}. {saved}.",
            "Logged {actions}, led by {top_app}. {saved}.",
        ),
        CLEAN: (
            "Logged {actions} today, most in {top_app}. {saved}.",
            "{actions} so far, led by {top_app}. {saved}.",
            "{saved}, across {actions}. Top app: {top_app}.",
        ),
    },
}


class LineRotator:
    """Random variant per key, never the same one twice in a row."""

    def __init__(self, rng: random.Random | None = None) -> None:
        self._rng = rng or random.Random()
        self._last: dict[str, int] = {}
        self._lock = threading.Lock()

    def pick(self, key: str, pool: tuple[str, ...]) -> str:
        if len(pool) == 1:
            return pool[0]
        with self._lock:
            last = self._last.get(key)
            choices = [i for i in range(len(pool)) if i != last]
            index = self._rng.choice(choices)
            self._last[key] = index
        return pool[index]


_rotator = LineRotator()


def pool_for(key: str, *, spicy: bool = True) -> tuple[str, tuple[str, ...]]:
    """Return (tone, templates) for a line key; safety keys ignore the spicy flag."""
    tones = LINES[key]
    if SAFETY in tones:
        return SAFETY, tones[SAFETY]
    tone = SPICY if spicy else CLEAN
    return tone, tones.get(tone) or tones[CLEAN if tone == SPICY else SPICY]


def say(key: str, *, spicy: bool = True, **fields: object) -> str:
    """Render one rotated line for `key` with its placeholder `fields` filled in."""
    tone, pool = pool_for(key, spicy=spicy)
    template = _rotator.pick(f"{key}.{tone}", pool)
    return template.format(**fields)


def join_spoken_list(items: list[str]) -> str:
    """['Finder', 'Safari', 'Mail'] -> 'Finder, Safari and Mail'."""
    cleaned = [item.strip() for item in items if item and item.strip()]
    if len(cleaned) <= 1:
        return "".join(cleaned)
    return ", ".join(cleaned[:-1]) + " and " + cleaned[-1]
