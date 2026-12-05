import sys, logging, tempfile, dataclasses
from pathlib import Path
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
logging.basicConfig(level=logging.ERROR)
import bridge.agent as agent_mod
from bridge.config import BridgeConfig
from bridge.factorio.watcher import PendingRequest
from bridge.factorio.api import parse_response

fails = 0
def check(cond, msg):
    global fails
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond: fails += 1

# --- parse_response unit checks ---
r = []
out = parse_response('[{"skill":"craft","recipe":"x"},{"skill":"fly"},{"action":"move","direction":"up"},{"action":"wait"},"hi",{"foo":1}]', r)
check(out == [{"action": "wait"}], "valid entry kept")
reasons = [x["reason"] for x in r]
check(len(r) == 5, f"5 rejections recorded ({len(r)})")
check("craft' is missing count" in reasons[0], "missing-field reason: " + reasons[0])
check("unknown skill/action 'fly'" in reasons[1] and "actions:" in reasons[1], "unknown lists valid names")
check("direction 'up' is invalid" in reasons[2], "bad direction reason")
check("not a JSON object" in reasons[3], "non-object reason")
check("neither a 'skill' nor an 'action'" in reasons[4], "no-key reason")

r = []
out = parse_response('Plan: ```json\n[{"skill":"gather","item":"wood"},{"skill":"fly"}]\n```', r)
check(len(r) == 1, f"fenced + duplicate array spans: rejection not double-counted ({len(r)})")

r = []
out = parse_response('[{"skill":"fly"},{"skill":"craft"}]', r)
check(out is None and len(r) == 2, "all-rejected reply: None returned, rejections still reported")

r = []
parse_response('[{"skill":"craft","recipe":"a","count":1}]', r)
check(r == [], "coerced entry is not reported as rejected")

# --- Agent end-to-end: rejections from turn 1 appear in turn 2's prompt only ---
replies = iter([
    '[{"skill":"craft","recipe":"iron-gear-wheel"},{"skill":"build_furnace"},{"action":"wait"}]',
    '[{"action":"wait"}]',
    '[{"action":"wait"}]',
])
prompts = []
def fake_provider(cfg):
    def complete(messages, provider_cfg):
        prompts.append(messages[-1]["content"])
        return next(replies)
    return complete
agent_mod.get_provider = fake_provider

out = Path(tempfile.mkdtemp())
cfg = dataclasses.replace(BridgeConfig(), output_dir=out)
a = agent_mod.Agent()
payload = {"perception": {"game_phase": 0}, "memory": {"last_action_results": [{"action": "wait", "ok": True, "detail": "waited"}]}}
for n in range(3):
    a.decide(PendingRequest(req_id=f"t{n}", payload=payload, path=out / "x"), cfg)

check("[REJECTED]" not in prompts[0], "turn 1 prompt has no REJECTED lines")
check("[REJECTED] {\"skill\":\"craft\",\"recipe\":\"iron-gear-wheel\"} — action 'craft' is missing count" in prompts[1], "turn 2 shows craft rejection")
check("unknown skill/action 'build_furnace'" in prompts[1], "turn 2 shows unknown-name rejection")
check("[OK] waited" in prompts[1], "turn 2 still shows the mod's results")
check("[REJECTED]" not in prompts[2], "turn 3: rejections shown once, then cleared")
print("\n--- turn 2 results block ---")
blk = prompts[1][prompts[1].index("Results of your last"):]
print(blk[:blk.find("\n\n") if "\n\n" in blk else 900])
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
