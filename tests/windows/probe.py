"""Ultron's hands against a chat-like page in a real Edge, covered by Notepad."""
import ctypes, http.server, json, subprocess, sys, tempfile, threading, time, traceback
from pathlib import Path
import uiautomation as auto
from uiautomation import uiautomation as U
from ultron.server import desktop_control as d
u32 = ctypes.windll.user32
LOG = []
class H(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(200); self.send_header("content-type","text/html"); self.end_headers()
        self.wfile.write((Path(__file__).with_name("page.html")).read_bytes())
    def do_POST(self):
        LOG.append(json.loads(self.rfile.read(int(self.headers["content-length"])))); self.send_response(204); self.end_headers()
    def log_message(self,*a): pass
threading.Thread(target=http.server.ThreadingHTTPServer(("127.0.0.1",8765),H).serve_forever,daemon=True).start()
EDGE = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
subprocess.Popen([EDGE,"--no-first-run","--no-default-browser-check","--user-data-dir="+tempfile.mkdtemp(),"--window-size=900,650","--window-position=20,20","--app=http://127.0.0.1:8765/"])
time.sleep(12)
subprocess.Popen(["notepad"]); time.sleep(3)
with auto.UIAutomationInitializerInThread():
    pad = d._find_hwnd("notepad","notepad"); page = d._find_hwnd("fake chat","fake chat")
u32.MoveWindow(pad,0,0,1024,720,True); d.focus(pad); time.sleep(1)
def pos():
    p=(ctypes.c_long*2)(); u32.GetCursorPos(p); return p[0],p[1]
def step(name, fn):
    n=len(LOG); before=(u32.GetForegroundWindow(),pos()); t=time.time()
    try: out=fn()
    except Exception as e: out="EXC "+repr(e)
    took=time.time()-t; time.sleep(1)
    print(f"\n### {name} [{took:.1f}s] front_kept={u32.GetForegroundWindow()==before[0]} mouse_kept={pos()==before[1]}\n  -> {str(out)[:900]}\n  page: {LOG[n:]}",flush=True)
    return out
run=lambda n,**a: d.run(n,{"app":"Fake Chat",**a},"")
print("pad",pad,"page",page,"log",LOG)

V=ctypes.c_void_p
def cover():
    """page behind a full Notepad again, asleep"""
    d.focus(pad); u32.SetWindowPos(V(page),V(1),0,0,0,0,0x13); time.sleep(1.2)
def bg(name,fn): cover(); return step(name,fn)
bg("list",lambda:len(run("desktop_elements")["page"]["elements"]))
bg("button",lambda:run("desktop_click",name="New chat"))
bg("editor type",lambda:run("desktop_type",field="Write your prompt",text="你好 Claude"))
bg("editor append",lambda:run("desktop_type",field="Write your prompt",text=" second"))
bg("plain type",lambda:run("desktop_type",field="Plain field",text="東京 abc"))
bg("send approved",lambda:d.execute("click",{"name":"Send message","app":"Fake Chat","approved":True}))
bg("far section",lambda:run("desktop_click",name="Ultron project"))
bg("scroll",lambda:run("desktop_keys",keys="pageup"))
bg("right lists page menu",lambda:run("desktop_click",name="New chat",right=True))
bg("right chooses",lambda:run("desktop_click",name="New chat",right=True,menu="Rename"))
bg("right native lists",lambda:run("desktop_click",name="Plain field",right=True))
bg("right native chooses",lambda:run("desktop_click",name="Plain field",right=True,menu="Select all"))
bg("right risky",lambda:run("desktop_click",name="New chat",right=True,menu="Delete"))
bg("ctrl+k",lambda:run("desktop_keys",keys="ctrl+k")); bg("shift+f2",lambda:run("desktop_keys",keys="shift+f2"))
bg("enter asks",lambda:run("desktop_keys",keys="enter")); bg("enter approved",lambda:d.execute("keys",{"keys":"enter","app":"Fake Chat","front":False}))
bg("drag pointer",lambda:run("desktop_drag",name="Slider knob",to_name="Send message"))
bg("drag pointer approved",lambda:d.execute("drag",run("desktop_drag",name="Slider knob",to_name="Send message")["args"]))
bg("drag html5",lambda:run("desktop_drag",name="Card one",to_name="Card two"))
u32.ShowWindow(V(page),3); time.sleep(1); 
def state(): return ("zoomed",u32.IsZoomed(V(page)),"iconic",u32.IsIconic(V(page)))
bg("maximized click",lambda:(state(),run("desktop_click",name="New chat"),state()))
u32.ShowWindow(V(page),6); bg("minimized click",lambda:run("desktop_click",name="New chat"))
# a plain Windows program behind: Notepad itself, with Edge in front
def back(name,fn): d.focus(page); time.sleep(1); return step(name,fn)
def txt():
    with auto.UIAutomationInitializerInThread(): return d._handles(w:=d._window("notepad"),d._find(w,"Text Editor"))[0].GetPattern(10002).Value
pad_run=lambda n,**a:(d.run(n,{"app":"notepad",**a},""),txt())
back("notepad type",lambda:pad_run("desktop_type",field="Text Editor",text="line one"))
back("notepad type more",lambda:pad_run("desktop_type",field="Text Editor",text=" two"))
back("notepad f5",lambda:pad_run("desktop_keys",keys="f5"))
def dbg():
    with auto.UIAutomationInitializerInThread():
        w=d._window("notepad"); e=d._find(w,"Text Editor"); r=[]
        for c in d._handles(w,e):
            try: r.append(("ctx",c.ClassName,c.Element.QueryInterface(U._AutomationClient.instance().UIAutomationCore.IUIAutomationElement3).ShowContextMenu()))
            except Exception as x: r.append(("exc",c.ClassName,repr(x)[:120]))
        time.sleep(.5); r.append([(t.Name,t.ClassName,t.ControlTypeName,t.ProcessId) for t in auto.GetRootControl().GetChildren()]); r.append([(n,c.ProcessId) for n,c in d._menu_items(w)]); r.append(w.ProcessId)
    d.press("esc"); return r
back("notepad dbg",dbg)
back("notepad menu",lambda:pad_run("desktop_click",name="Text Editor",right=True,menu="Select All"))
back("notepad ctrl+x",lambda:pad_run("desktop_keys",keys="ctrl+x"))
from ultron.server import pc_control as pc
print("store:",pc._store_app("setting"),pc._store_app("paint"),pc._store_app("zzz"))
import os
s1=pc._store_app("setting") or pc._store_app("magnif")
if s1: os.startfile(s1[1]); time.sleep(4); print("opened:",s1[0],[w.Name for w in auto.GetRootControl().GetChildren()][:6])
