# bridge/dev — developer scripts

Not used by the bridge at runtime. Run from the repo root with the Python that has the bridge's packages installed.

| Script | What it does | Needs |
|---|---|---|
| `test_rejections.py` | Offline checks for rejection feedback: reasons from `validate()`/`parse_response()`, no double counting across JSON snippets, and a three-turn agent run with a fake model showing `[REJECTED]` lines reach the next prompt. | Nothing |
| `test_dupes.py` | Offline checks for the duplicate guard: the real 16x qwen3.5-2b reply collapses; repeats after movement are kept; `move`/`mine`/`pickup`/`shoot` are never collapsed. | Nothing |
| `live_rejection_test.py <model> [runs]` | A/B against a real model: the same prompt with and without the `[REJECTED]` lines, then counts per arm: replies with new rejections, repeats of the unknown skill, crafts resent with a `count`, and average latency. Use it to compare local models. | LM Studio (or the provider in `bridge/.env`) serving `<model>` |

Both offline scripts print PASS/FAIL per check and end with `N failure(s)`.

```sh
python3 bridge/dev/test_rejections.py
python3 bridge/dev/test_dupes.py
python3 bridge/dev/live_rejection_test.py glm-5.3-flash 4
```
