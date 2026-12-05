"""
Factorio action schema and response parser.

ACTIONS defines what the LLM is allowed to return and what fields are required.
validate() filters an action list down to only well-formed actions, logging
anything dropped so problems are visible without crashing the bridge.

parse_response() extracts a JSON action array from raw LLM output, handling
the common cases: plain JSON array, markdown code fences, and JSON embedded
in prose.
"""

import json
import logging
import re

log = logging.getLogger(__name__)

# Action schema: required fields per action type.
# The LLM must include all required fields; optional fields are passed through as-is.
ACTIONS: dict[str, list[str]] = {
    "move":         ["direction"],
    "mine":         [],
    "place":        ["item", "position"],
    "set_recipe":   ["recipe", "position"],
    "craft":        ["recipe", "count"],
    "pickup":       [],
    "shoot":        ["position"],
    "chat":         ["message"],
    "insert":       ["item", "count", "position"],
    "take":         ["item", "count", "position"],
    "summary":      ["text"],
    "create_todo":  ["title", "items"],
    "add_todo":     ["title", "text"],
    "complete_todo":["title", "index"],
    "view_todo":    [],
    "add_note":     ["text"],
    "view_notes":   [],
    "wait":         [],
}

# Skill schema (Tier-1): required params per skill. Mirrors mod skills.lua REGISTRY.
SKILLS: dict[str, list[str]] = {
    "build_ghosts":  [],
    "deconstruct":   [],
    "gather":        ["item"],
    "build_miner":   [],
    "build_smelter": [],
    "fuel_all":      [],
    "loot_chests":   [],
    "deposit_to_chest": [],
    "return_home":   [],
    "research":      [],
    "goto":          ["position"],
}

# Directions the move action accepts
VALID_DIRECTIONS = {"north", "south", "east", "west",
                    "northeast", "northwest", "southeast", "southwest"}

# Factorio defines.direction numeric values → string names
_NUMERIC_DIRECTIONS = {
    "0": "north", "1": "northeast", "2": "east",    "3": "southeast",
    "4": "south", "5": "southwest", "6": "west",    "7": "northwest",
}


def _coerce_kind(action: dict, i: int) -> dict:
    """
    Repair a skill/primitive filed under the wrong key (GitHub issue #2).

    The skill/primitive split is a mod implementation detail; models routinely
    emit {"skill": "craft", ...} or {"action": "gather", ...}. When the name is
    unknown under its key but valid under the other, move it across instead of
    dropping an otherwise-correct entry. SKILLS and ACTIONS share no names, so
    the coercion is unambiguous. The old key is removed because the mod's
    executor dispatches on `skill` before `action`.
    """
    if "skill" in action and "action" not in action:
        name = action.get("skill")
        if isinstance(name, str) and name.lower() not in SKILLS and name.lower() in ACTIONS:
            fixed = {k: v for k, v in action.items() if k != "skill"}
            fixed["action"] = name.lower()
            log.info("Entry %d: '%s' sent as a skill, treating it as an action", i, name)
            return fixed
    elif "action" in action and "skill" not in action:
        name = action.get("action")
        if isinstance(name, str) and name.lower() not in ACTIONS and name.lower() in SKILLS:
            fixed = {k: v for k, v in action.items() if k != "action"}
            fixed["skill"] = name.lower()
            log.info("Entry %d: '%s' sent as an action, treating it as a skill", i, name)
            return fixed
    return action


def _known_names() -> str:
    return ("skills: " + ", ".join(sorted(SKILLS))
            + "; actions: " + ", ".join(sorted(ACTIONS)))


# Entries that change where the character is. A repeat of an earlier entry is
# legitimate after one of these (gather wood, goto elsewhere, gather wood).
_MOVEMENT = {"goto", "return_home", "move"}

# Entries whose repeats do something new each time, so they are never collapsed:
# move is a relative step (two norths go twice as far); mine/pickup act on
# whatever is nearest; shoot repeats fire.
_REPEATABLE = {"move", "mine", "pickup", "shoot"}


def _entry_key(entry: dict) -> str:
    return json.dumps(entry, sort_keys=True, default=str)


def validate(actions: list, rejected: list | None = None) -> list[dict]:
    """
    Filter a parsed action list to only well-formed entries.
    Logs and drops anything that can't be executed by the mod.
    Returns a list (possibly empty) of valid action dicts.

    If `rejected` is given, each dropped entry is appended to it as
    {"entry": <original>, "reason": <model-facing explanation>} so the caller
    can show the model what was thrown away and why (GitHub issue #2).

    Exact duplicates are collapsed: an entry identical to an earlier one, with
    no movement entry in between, runs once. Small models spam repeats (e.g.
    the same research call 16 times), which wastes turns and floods chat.
    """
    def reject(entry, reason: str) -> None:
        log.warning("Entry %d dropped: %s", i, reason)
        if rejected is not None:
            rejected.append({"entry": entry, "reason": reason})

    seen: set[str] = set()            # keys since the last movement entry
    dupes: dict[str, list] = {}       # key -> [entry, extra copies dropped]

    def add(entry: dict) -> None:
        nonlocal seen
        key = _entry_key(entry)
        kind = entry.get("skill") or entry.get("action")
        if key in seen and kind not in _REPEATABLE:
            if key in dupes:
                dupes[key][1] += 1
            else:
                dupes[key] = [entry, 1]
            return
        valid.append(entry)
        if kind in _MOVEMENT:
            seen = {key}
        else:
            seen.add(key)

    if not isinstance(actions, list):
        log.warning("validate: expected list, got %s", type(actions).__name__)
        return []

    valid = []
    for i, action in enumerate(actions):
        if not isinstance(action, dict):
            reject(action, "not a JSON object — each entry must be {\"skill\": ...} or {\"action\": ...}")
            continue

        original = action
        action = _coerce_kind(action, i)

        # Skill entry {skill: name, ...params} — validated separately and passed through.
        if "skill" in action and "action" not in action:
            sname = action.get("skill")
            if not isinstance(sname, str) or sname.lower() not in SKILLS:
                reject(original, f"unknown skill/action '{sname}' ({_known_names()})")
                continue
            sname = sname.lower()
            missing = [f for f in SKILLS[sname] if f not in action]
            if missing:
                reject(original, f"skill '{sname}' is missing {', '.join(missing)}")
                continue
            entry = dict(action)
            entry["skill"] = sname
            add(entry)
            continue

        if "action" not in action:
            reject(original, "has neither a 'skill' nor an 'action' key")
            continue

        name = action.get("action")
        if not isinstance(name, str):
            reject(original, "'action' must be a string name")
            continue

        name = name.lower()
        if name not in ACTIONS:
            reject(original, f"unknown skill/action '{name}' ({_known_names()})")
            continue

        required = ACTIONS[name]
        missing = [f for f in required if f not in action]
        if missing:
            reject(original, f"action '{name}' is missing {', '.join(missing)}")
            continue

        # Normalise action name to lowercase in output
        action = dict(action)
        action["action"] = name

        # Validate direction for move actions
        if name == "move":
            direction = str(action.get("direction", "")).lower()
            direction = _NUMERIC_DIRECTIONS.get(direction, direction)
            if direction not in VALID_DIRECTIONS:
                reject(original, f"move direction '{action.get('direction')}' is invalid "
                                 f"(use one of: {', '.join(sorted(VALID_DIRECTIONS))})")
                continue
            action["direction"] = direction

        add(action)

    for entry, extra in dupes.values():
        msg = (f"sent {extra + 1}x in one reply with no movement between — it ran once. "
               f"Send each step once (use count for more)")
        log.info("Collapsed %d duplicate(s) of %s", extra, _entry_key(entry))
        if rejected is not None:
            rejected.append({"entry": entry, "reason": msg})

    if len(valid) < len(actions):
        log.info("validate: kept %d/%d actions", len(valid), len(actions))

    return valid


def parse_response(content: str, rejected: list | None = None) -> list[dict] | None:
    """
    Extract a validated JSON action list from raw LLM output.

    Robust to the ways local models wrap their answers:
      - Plain JSON array:                 [{...}, ...]
      - Markdown fenced:                  ```json\\n[...]\\n```
      - Array embedded in prose:          "Here are my actions: [{...}]"
      - A stray bracket before the array: "Step [1]: ... [{...}]"
      - A single action object:           {"action": "wait"}
      - Object-wrapped array:             {"actions": [{...}]}
      - Reasoning model output:           <think>...</think>[{...}]

    Strategy: gather every plausible JSON snippet (fenced blocks, then every
    balanced [...] and {...} span, then the whole string) and return the first
    that validates to at least one well-formed action. Returns None only if
    nothing parses — the caller then sends a fallback.

    If `rejected` is given, it receives the entries validate() dropped from the
    snippet that was used — or, when nothing validates, from the first snippet
    that parsed as entries, so the model still learns why the turn was empty.
    """
    if not content or not content.strip():
        log.warning("parse_response: empty content")
        return None

    # Strip reasoning/thinking tags produced by local reasoning models
    cleaned = re.sub(r"<think>.*?</think>", "", content, flags=re.DOTALL).strip()

    candidates: list[str] = []
    # Fenced code blocks first (highest signal)
    for m in re.finditer(r"```(?:json)?\s*(.*?)\s*```", cleaned, re.DOTALL):
        candidates.append(m.group(1))
    # Every balanced array, then every balanced object (handles wrong-bracket
    # and wrapper cases), then the whole string as a last resort.
    candidates.extend(_balanced_spans(cleaned, "[", "]"))
    candidates.extend(_balanced_spans(cleaned, "{", "}"))
    candidates.append(cleaned)

    first_rejections: list | None = None
    for snippet in candidates:
        snippet_rejections: list = []
        result, parsed = _try_parse(snippet, snippet_rejections)
        if result:
            if rejected is not None:
                rejected.extend(snippet_rejections)
            return result
        if parsed and first_rejections is None:
            first_rejections = snippet_rejections
    if rejected is not None and first_rejections:
        rejected.extend(first_rejections)

    log.warning("parse_response: no valid action array found. Raw content: %s", content[:600])
    return None


def _balanced_spans(text: str, open_ch: str, close_ch: str) -> list[str]:
    """Return every top-level balanced open_ch..close_ch substring, in order."""
    spans: list[str] = []
    depth = 0
    start = -1
    for i, ch in enumerate(text):
        if ch == open_ch:
            if depth == 0:
                start = i
            depth += 1
        elif ch == close_ch and depth > 0:
            depth -= 1
            if depth == 0 and start != -1:
                spans.append(text[start : i + 1])
                start = -1
    return spans


def _try_parse(text: str, rejected: list) -> tuple[list[dict] | None, bool]:
    """Parse one snippet into a validated action list.

    Returns (entries or None, whether the snippet parsed as an entry list at all).
    """
    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        return None, False

    # Accept a bare list, a single action object, or an {"actions": [...]} wrapper.
    if isinstance(parsed, dict):
        if isinstance(parsed.get("actions"), list):
            parsed = parsed["actions"]
        elif "action" in parsed or "skill" in parsed:
            parsed = [parsed]
        else:
            return None, False

    if not isinstance(parsed, list):
        return None, False

    result = validate(parsed, rejected)
    return (result or None), True
