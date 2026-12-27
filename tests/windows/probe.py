"""First look: is there a usable desktop here, and what does Windows really allow?"""
import ctypes, subprocess, time, uiautomation as auto
print("size", ctypes.windll.user32.GetSystemMetrics(0), ctypes.windll.user32.GetSystemMetrics(1))
subprocess.Popen(["notepad"]); time.sleep(4)
print("front", auto.GetForegroundControl())
for w in auto.GetRootControl().GetChildren(): print(repr(w.Name), w.ClassName, w.BoundingRectangle)
