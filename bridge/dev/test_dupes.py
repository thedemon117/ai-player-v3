import sys, logging
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
logging.basicConfig(level=logging.ERROR)
from bridge.factorio.api import validate
from bridge.prompt import _rejected_lines
fails = 0
def check(c, m):
    global fails; print(("PASS " if c else "FAIL ") + m); fails += 0 if c else 1
names = lambda v: [e.get("skill") or e.get("action") for e in v]

# The real qwen3.5-2b reply (abridged order kept): research automation x16 around a chat + place
R = {"skill": "research", "tech": "automation"}
reply = ([{"action": "chat", "message": "a"}, {"skill": "goto", "position": {"x": 0, "y": 0}},
          {"skill": "gather", "item": "stone", "count": 14}, {"skill": "gather", "item": "stone", "count": 14}]
         + [R] * 6 + [{"action": "chat", "message": "b"}, {"action": "place", "item": "lab", "position": {"x": -1, "y": 0}}]
         + [R] * 10)
rej = []; v = validate(reply, rej)
check(names(v) == ["chat", "goto", "gather", "research", "chat", "place"], f"2B spam collapsed -> {names(v)}")
check(len(rej) == 2, f"one REJECTED line per distinct duplicate ({len(rej)})")
check(any("sent 16x in one reply" in r["reason"] for r in rej), "research reported as sent 16x")
check(any("sent 2x" in r["reason"] for r in rej), "gather stone reported as sent 2x")

rej = []; v = validate([{"skill": "gather", "item": "wood"}, {"skill": "goto", "position": {"x": 5, "y": 5}},
                        {"skill": "gather", "item": "wood"}], rej)
check(names(v) == ["gather", "goto", "gather"] and not rej, "repeat after movement is kept")

v = validate([{"skill": "goto", "position": {"x": 5, "y": 5}}, {"skill": "goto", "position": {"y": 5, "x": 5}}])
check(names(v) == ["goto"], "goto to the same spot twice collapses (key order ignored)")

v = validate([{"skill": "craft", "recipe": "iron-gear-wheel", "count": 5},
              {"action": "craft", "recipe": "iron-gear-wheel", "count": 5}])
check(names(v) == ["craft"], "coerced + normal identical craft collapse")

v = validate([{"action": "craft", "recipe": "iron-gear-wheel", "count": 5},
              {"action": "craft", "recipe": "iron-gear-wheel", "count": 10}])
check(len(v) == 2, "different params are not duplicates")

v = validate([{"action": "move", "direction": "north"}, {"action": "move", "direction": "north"}])
check(len(v) == 2, "move north twice is kept (relative steps)")
v = validate([{"action": "mine"}, {"action": "mine"}, {"action": "pickup"}, {"action": "pickup"}])
check(len(v) == 4, "repeated mine/pickup kept (each acts on the next nearest thing)")

v = validate([{"action": "chat", "message": "hi"}, {"action": "wait"}, {"action": "chat", "message": "hi"}])
check(names(v) == ["chat", "wait"], "repeated chat message dropped (no chat spam)")

print("\nprompt lines for the 2B reply:")
rej = []; validate(reply, rej); print("\n".join(_rejected_lines(rej)))
print(f"\n{fails} failure(s)"); sys.exit(1 if fails else 0)
