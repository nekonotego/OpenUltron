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

def names():
    with auto.UIAutomationInitializerInThread():
        return [e.name for e in d._snapshot(d._window("Fake Chat"),fresh=True)][:12]
V=ctypes.c_void_p
def up(): u32.SetWindowPos(V(page),V(-1),0,0,0,0,0x13)
def down(): u32.SetWindowPos(V(page),V(-2),0,0,0,0,0x13); u32.SetWindowPos(V(page),V(1),0,0,0,0,0x13)
def wake_alpha():
    ex=u32.GetWindowLongW(page,-20); u32.SetWindowLongW(page,-20,ex|0x80000|0x20); u32.SetLayeredWindowAttributes(page,0,1,2)
    try:
        up()
        for i in range(10):
            time.sleep(.2); n=names()
            if "New chat" in n: break
        print("  alpha wake after",i,LOG[-2:])
    finally:
        down(); u32.SetWindowLongW(page,-20,ex)
    return names()
def wake_flash():
    up()
    for i in range(20):
        time.sleep(.1); n=names()
        if "New chat" in n: break
    print("  flash wake after",i,LOG[-2:]); down(); return names()

class PT(ctypes.Structure): _fields_=[("x",ctypes.c_long),("y",ctypes.c_long)]
u32.GetAncestor.restype=ctypes.c_void_p; u32.WindowFromPoint.restype=ctypes.c_void_p; u32.WindowFromPoint.argtypes=[PT]
def top(): return u32.GetAncestor(V(u32.WindowFromPoint(PT(400,300))),2)==page
def look(tag,secs=2.5):
    t=time.time(); n=[]
    while time.time()-t<secs:
        n=names()
        if "New chat" in n: break
        time.sleep(.1)
    print(f"  {tag}: on_top={top()} tree={'New chat' in n} after {time.time()-t:.1f}s vis={LOG[-1]}"); return "New chat" in n
def wakes():
    up(); 
    if look("topmost"): down(); return "topmost"
    u32.SetWindowPos(V(page),V(-1),21,20,900,650,0x10)
    if look("topmost+move"): down(); return "move"
    down(); u32.ShowWindow(page,7); time.sleep(.3); u32.ShowWindow(page,4)
    if look("min+show"): down(); return "min"
    return "none"
step("wakes",wakes)
time.sleep(3); step("names after",names)
step("list",lambda:run("desktop_elements"))
step("button",lambda:run("desktop_click",name="New chat"))
step("editor type",lambda:run("desktop_type",field="Write your prompt",text="你好 Claude"))
step("editor append",lambda:run("desktop_type",field="Write your prompt",text=" second"))
step("plain type",lambda:run("desktop_type",field="Plain field",text="東京 abc"))
step("send asks",lambda:run("desktop_click",name="Send message"))
step("send approved",lambda:d.execute("click",{"name":"Send message","app":"Fake Chat","approved":True}))
step("far section",lambda:run("desktop_click",name="Ultron project"))
step("scroll",lambda:run("desktop_keys",keys="pagedown"))
def el(name):
    with auto.UIAutomationInitializerInThread():
        w=d._window("Fake Chat"); e=d._find(w,name); return e
def ctx():
    with auto.UIAutomationInitializerInThread():
        w=d._window("Fake Chat"); c=d._handles(w,d._find(w,"New chat"))[0]
        e3=c.Element.QueryInterface(U._AutomationClient.instance().UIAutomationCore.IUIAutomationElement3); return e3.ShowContextMenu()
step("ShowContextMenu",ctx)
step("menu listed",lambda:run("desktop_elements"))
step("menu item",lambda:run("desktop_click",name="Rename"))
def child():
    found=[]
    @ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    def each(h,_):
        b=ctypes.create_unicode_buffer(80); u32.GetClassNameW(ctypes.c_void_p(h),b,80); found.append((h,b.value)); return True
    u32.EnumChildWindows(page,each,0); print("  children",found); return next((h for h,c in found if c=="Chrome_RenderWidgetHostHWND"),page)
def post_key(vk,mods=()):
    for target in (child(),page):
        for m in mods: u32.PostMessageW(target,0x100,m,1)
        u32.PostMessageW(target,0x100,vk,1); u32.PostMessageW(target,0x101,vk,0xC0000001|0)
        for m in mods: u32.PostMessageW(target,0x101,m,0xC0000001|0)
        time.sleep(.5)
step("posted F2",lambda:post_key(0x71)); step("posted ctrl+K",lambda:post_key(ord("K"),(0x11,)))
def post_drag(a,b):
    ea,eb=el(a),b if isinstance(b,tuple) else el(b); bx,by=(eb if isinstance(eb,tuple) else (eb.x,eb.y))
    h=child(); pt=(ctypes.c_long*2)(0,0); u32.ClientToScreen(h,pt)
    lp=lambda x,y:((y-pt[1])<<16)|((x-pt[0])&0xFFFF)
    u32.PostMessageW(h,0x200,0,lp(ea.x,ea.y)); u32.PostMessageW(h,0x201,1,lp(ea.x,ea.y))
    for i in range(1,11): u32.PostMessageW(h,0x200,1,lp(ea.x+(bx-ea.x)*i//10,ea.y+(by-ea.y)*i//10)); time.sleep(.03)
    u32.PostMessageW(h,0x202,0,lp(bx,by)); return (ea.x,ea.y,bx,by)
step("posted drag pointer",lambda:post_drag("Slider knob","Send message"))
step("posted drag html5",lambda:post_drag("Card one","Card two"))
u32.ShowWindow(page,6); time.sleep(1); d.focus(pad); time.sleep(1)
step("minimized click",lambda:run("desktop_click",name="New chat"))
print("ALL",LOG)
