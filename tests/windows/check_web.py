"""Three real pages at once in an invisible Edge: no window may appear, the front stays.
Real sites change, so only the first two must work. Run: python check_web.py"""

import ctypes
import json
import subprocess
import sys
import time

from ultron.server import web_reader as w

u32 = ctypes.windll.user32
subprocess.Popen(["notepad"])
time.sleep(3)
front = u32.GetForegroundWindow()
urls = [
    "https://example.com/",
    "https://www.python.org/downloads/",
    "https://kakaku.com/item/K0001806567/",
    "https://www.gigabyte.com/Laptop/GIGABYTE-GAMING-A16-GA65H/sp",
]
w.know(urls)
t = time.time()
ask = {"urls": urls, "look_for": "Python 3 価格 円 在庫 Memory DDR5"}
pages = w.run("read_pages", ask, "")["data"]
print(f"{len(pages)} pages in {time.time() - t:.1f} s")
for p in pages:
    print("  ", json.dumps(p, ensure_ascii=False)[:500])
ok = "Example Domain" in str(pages[0]) and "Python 3" in str(pages[1])
print("ok  " if ok else "FAIL", "pages read in the background")
kept = u32.GetForegroundWindow() == front
print("ok  " if kept else "FAIL", "your window stayed in front")
sys.exit(not (ok and kept))
