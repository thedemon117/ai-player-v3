"""A/B: does showing [REJECTED] lines make a real local model fix its mistake?
Usage: python3 bridge/dev/live_rejection_test.py <model> [runs]"""
import sys, copy, time, dataclasses, logging, json
sys.path.insert(0, str(__import__("pathlib").Path(__file__).resolve().parents[2]))
logging.basicConfig(level=logging.ERROR)
from bridge.config import ConfigLoader
from bridge.providers import get_provider
from bridge.prompt import build_messages
from bridge.factorio.api import parse_response
from bridge.benchmark import _SAMPLE_PAYLOAD

model = sys.argv[1]; runs = int(sys.argv[2]) if len(sys.argv) > 2 else 4
cfg = ConfigLoader().get()
pc = dataclasses.replace(cfg.to_provider_config(), model=model)
complete = get_provider(pc)

# Previous turn: model sent gather (ran OK) + craft w/o count + made-up skill (both dropped).
payload = copy.deepcopy(_SAMPLE_PAYLOAD)
payload.setdefault("memory", {})["last_action_results"] = [
    {"action": "skill:gather", "ok": True, "detail": "gathered 20 wood (now have 20)"}]
prev_rejected = []
parse_response('[{"skill":"gather","item":"wood","count":20},'
               '{"skill":"craft","recipe":"iron-gear-wheel"},{"skill":"build_furnace"}]', prev_rejected)

def run(arm):
    rej = prev_rejected if arm == "B" else None
    msgs = build_messages(payload, cfg.system_prefix, rej)
    t = time.monotonic(); content = complete(msgs, pc); dt = time.monotonic() - t
    if content is None: return {"arm": arm, "dt": dt, "error": "no response"}
    new_rej = []; entries = parse_response(content, new_rej) or []
    names = [e.get("skill") or e.get("action") for e in entries]
    crafts = [e for e in entries if e.get("action") == "craft"]
    return {"arm": arm, "dt": round(dt, 1), "entries": names,
            "rejected_now": [r["reason"][:70] for r in new_rej],
            "repeated_build_furnace": "build_furnace" in content,
            "craft_with_count": any("count" in c for c in crafts)}

print(f"model={model} runs/arm={runs}")
print("B prompt results block:\n" + [m for m in build_messages(payload, cfg.system_prefix, prev_rejected)
      if m["role"] == "user"][-1]["content"].split("Results of your last actions")[1][:420] + "\n")
res = []
for i in range(runs):
    for arm in ("A", "B"):
        r = run(arm); res.append(r); print(json.dumps(r))
for arm in ("A", "B"):
    rs = [r for r in res if r["arm"] == arm and "error" not in r]
    print(f"arm {arm} ({'no feedback' if arm=='A' else 'REJECTED shown'}): n={len(rs)} "
          f"replies w/ new rejections={sum(1 for r in rs if r['rejected_now'])} "
          f"repeated build_furnace={sum(r['repeated_build_furnace'] for r in rs)} "
          f"craft w/ count={sum(r['craft_with_count'] for r in rs)} "
          f"avg {sum(r['dt'] for r in rs)/max(len(rs),1):.1f}s")
