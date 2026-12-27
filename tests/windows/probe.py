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
bg("scroll",lambda:run("desktop_keys",keys="pagedown"))
def el(name):
    with auto.UIAutomationInitializerInThread(): return d._find(d._window("Fake Chat"),name)
def ctx():
    with auto.UIAutomationInitializerInThread():
        w=d._window("Fake Chat"); c=d._handles(w,d._find(w,"New chat"))[0]
        return c.Element.QueryInterface(U._AutomationClient.instance().UIAutomationCore.IUIAutomationElement3).ShowContextMenu()
bg("ShowContextMenu",ctx); bg("menu item",lambda:run("desktop_click",name="Rename"))
def child(root,want):
    found=[]
    @ctypes.WINFUNCTYPE(ctypes.c_bool,ctypes.c_void_p,ctypes.c_void_p)
    def each(h,_):
        b=ctypes.create_unicode_buffer(80); u32.GetClassNameW(V(h),b,80); found.append((h,b.value)); return True
    u32.EnumChildWindows(V(root),each,0); print("  children",found); return next((h for h,c in found if c in want),root)
def post_key(h,vk,mods=()):
    tid=u32.GetWindowThreadProcessId(V(h),None); me=ctypes.windll.kernel32.GetCurrentThreadId()
    ok=u32.AttachThreadInput(me,tid,True); ks=(ctypes.c_ubyte*256)(); u32.GetKeyboardState(ks); keep=bytes(ks)
    for m in mods: ks[m]=0x80
    u32.SetKeyboardState(ks)
    scan=u32.MapVirtualKeyW(vk,0)
    u32.PostMessageW(V(h),0x100,V(vk),V(1|scan<<16)); u32.PostMessageW(V(h),0x101,V(vk),V(0xC0000001|scan<<16)); time.sleep(.25)
    u32.SetKeyboardState((ctypes.c_ubyte*256)(*keep)); u32.AttachThreadInput(me,tid,False); return "attached" if ok else "not attached"
R=("Chrome_RenderWidgetHostHWND",)
bg("posted F2",lambda:post_key(child(page,R),0x71)); bg("posted ctrl+K",lambda:post_key(child(page,R),ord("K"),(0x11,)))
bg("posted enter",lambda:post_key(child(page,R),0x0D))
def post_drag(a,b):
    ea,eb=el(a),el(b); h=child(page,R); pt=(ctypes.c_long*2)(0,0); u32.ClientToScreen(V(h),pt)
    lp=lambda x,y:V(((y-pt[1])<<16)|((x-pt[0])&0xFFFF))
    u32.PostMessageW(V(h),0x200,V(0),lp(ea.x,ea.y)); u32.PostMessageW(V(h),0x201,V(1),lp(ea.x,ea.y))
    for i in range(1,11): u32.PostMessageW(V(h),0x200,V(1),lp(ea.x+(eb.x-ea.x)*i//10,ea.y+(eb.y-ea.y)*i//10)); time.sleep(.03)
    u32.PostMessageW(V(h),0x202,V(0),lp(eb.x,eb.y)); return tuple(ea[2:4]),tuple(eb[2:4])
bg("posted drag pointer",lambda:post_drag("Slider knob","Send message")); bg("posted drag html5",lambda:post_drag("Card one","Card two"))
u32.ShowWindow(V(page),3); time.sleep(1); 
def state(): return ("zoomed",u32.IsZoomed(V(page)),"iconic",u32.IsIconic(V(page)))
bg("maximized click",lambda:(state(),run("desktop_click",name="New chat"),state()))
u32.ShowWindow(V(page),6); bg("minimized click",lambda:run("desktop_click",name="New chat"))
# a plain Windows program behind: Notepad itself, with Edge in front
def edit_text():
    e=child(pad,("Edit","RichEditD2DPT")); b=ctypes.create_unicode_buffer(300); u32.SendMessageW(V(e),0xD,V(300),b); return b.value
d.focus(page); time.sleep(1)
step("notepad type behind",lambda:(d.run("desktop_elements",{"app":"notepad"},"")["page"]["elements"],))
step("notepad F5 posted",lambda:(post_key(child(pad,("Edit","RichEditD2DPT")),0x74),time.sleep(.5),edit_text()))
step("notepad ctrl+a posted, x",lambda:(post_key(child(pad,("Edit","RichEditD2DPT")),ord("A"),(0x11,)),post_key(child(pad,("Edit","RichEditD2DPT")),0x2E),time.sleep(.5),edit_text()))
