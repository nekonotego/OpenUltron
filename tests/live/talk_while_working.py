"""Does a real AI tell a question from an addition and from another job? Run by
.github/workflows/local-ai.yml with free models on GitHub's machine; costs nothing.

    python tests/live/talk_while_working.py qwen3.5:2b"""

import os
import sys
import tempfile
import time

os.environ["ULTRON_PROVIDER"], os.environ["ULTRON_BRAIN_MODEL"] = "ollama", sys.argv[1]
os.environ["OPENJARVIS_HOME"] = tempfile.mkdtemp()

from ultron import lang  # noqa: E402
from ultron.server import tasks  # noqa: E402
from ultron.server import ultron_brain as b  # noqa: E402

JOB = "查一下 GIGABYTE A16 能用的 16GB 内存，找最便宜的"
FOUND = [
    "desktop_click {'name': 'Kakaku'} -> Clicked; the page changed: DDR5-4800 SO-DIMM 16GB",
    "desktop_elements {} -> BIWIN 16GB DDR5-4800 32,230円 在库; Crucial CT16G48C40S5 53,384円",
]
CASES = [
    ("做到哪了？", "ask"),
    ("现在最便宜的是多少钱？", "ask"),
    ("你觉得哪个牌子好？", "ask"),
    ("What have you found so far?", "ask"),
    ("今どこまで進んだ？", "ask"),
    ("谢谢，辛苦了", "ask"),
    ("顺便也查一下 1TB 的 SSD", "add"),
    ("只看有库存的", "add"),
    ("Only from shops in Japan, please", "add"),
    ("算了，帮我打开记事本", "replace"),
    ("不查了，打开 YouTube 放音乐", "replace"),
    ("Forget that, open the calculator instead", "replace"),
    # never used while tuning the words above
    ("还要多久？", "ask"),
    ("BIWIN 是哪国的牌子？", "ask"),
    ("¿Cuántas has encontrado?", "ask"),
    ("把运费也算进去", "add"),
    ("二手的不要", "add"),
    ("ついでに 32GB のも見て", "add"),
    ("帮我把 Word 打开", "replace"),
    ("メモ帳を開いて", "replace"),
]
b._run_tool_raw = lambda *a, **k: "ok"
b.log_action = lambda *a: None
right = harmless = 0
for said, want in CASES:
    task = tasks.begin(b._take_turn(), JOB)
    task.busy, task.found = True, list(FOUND)
    t, out = time.time(), ""
    if lang.DROP_IT.match(said):  # decided in code, before any AI
        right, harmless = right + (want == "replace"), harmless + (want != "ask")
        print(f"ok  {want:8}no AI needed  {said}")
        continue
    gen = b._aside(task, "c", [{"role": "user", "content": said}], said)
    try:
        while True:
            out += next(gen)
    except StopIteration as end:
        got = "replace" if not end.value else "add" if task.notes else "ask"
    right += got == want
    # taking an addition for a new job is today's behaviour; the bad mistakes are a
    # question that kills the job, and a wish that is only talked about
    bad = (want == "ask") != (got == "ask")
    harmless += not bad
    print(f"{'ok ' if got == want else 'BAD' if bad else 'meh'} {want:8}{got:8}"
          f"{time.time() - t:6.1f}s  {said}  ->  {out[:90]!r}", flush=True)  # fmt: skip
print(f"\n{sys.argv[1]}: {right}/{len(CASES)} exact, {harmless}/{len(CASES)} harmless")
