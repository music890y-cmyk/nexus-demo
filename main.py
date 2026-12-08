"""
NEXUS v14 — Final Complete Edition
"""
from fastapi import FastAPI, WebSocket, WebSocketDisconnect, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
import uvicorn, uuid, json, math, random, os, time

app = FastAPI()
if not os.path.exists("public"): os.makedirs("public")
app.mount("/static", StaticFiles(directory="public"), name="static")

STORIES = {}
POSTS = {}

class Hub:
    def __init__(self):
        self.ws = {}; self.pf = {}; self.wait = []
        self.room = {}; self.rooms = {}
    async def join(self, uid, ws):
        await ws.accept(); self.ws[uid] = ws; self.pf[uid] = {}
    def partner(self, uid):
        r = self.room.get(uid)
        if not r or r not in self.rooms: return None
        for x in self.rooms[r]:
            if x != uid: return x
        return None
    def leave(self, uid):
        p = self.partner(uid)
        self.ws.pop(uid, None); self.pf.pop(uid, None)
        if uid in self.wait: self.wait.remove(uid)
        r = self.room.pop(uid, None)
        if r and r in self.rooms:
            self.rooms[r] = [x for x in self.rooms[r] if x != uid]
            if not self.rooms[r]: del self.rooms[r]
        return p
    async def send(self, uid, data):
        w = self.ws.get(uid)
        if w:
            try: await w.send_text(json.dumps(data, ensure_ascii=False))
            except: pass
    async def relay(self, uid, data):
        p = self.partner(uid)
        if p: await self.send(p, data)
        return p
    def count(self): return max(1, len(self.ws))

hub = Hub()

def km(a, b):
    if not a.get('lat') or not b.get('lat'): return None
    try:
        R = 6371
        d1 = math.radians(float(b['lat']) - float(a['lat']))
        d2 = math.radians(float(b['lng']) - float(a['lng']))
        h = math.sin(d1/2)**2 + math.cos(math.radians(float(a['lat'])))*math.cos(math.radians(float(b['lat'])))*math.sin(d2/2)**2
        return round(2*R*math.asin(math.sqrt(h)), 1)
    except: return None

def ok_radius(a, b):
    d = km(a, b)
    if d is None: return True
    return d <= min(a.get('radius', 1000), b.get('radius', 1000))

def shared_interest(a, b):
    return list(set(a.get('interests', [])) & set(b.get('interests', [])))

def is_blocked(a_pf, b_pf):
    return a_pf.get('pid') in set(b_pf.get('blocks', [])) or b_pf.get('pid') in set(a_pf.get('blocks', []))

@app.websocket("/ws/{uid}")
async def ws_ep(ws: WebSocket, uid: str):
    await hub.join(uid, ws)
    try:
        while True:
            m = json.loads(await ws.receive_text())
            t = m.get("type")
            if t == "join":
                hub.pf[uid] = m.get("profile", {})
                me = hub.pf[uid]
                mate = None
                for c in list(hub.wait):
                    if c == uid or c not in hub.ws: continue
                    other = hub.pf.get(c, {})
                    if ok_radius(me, other) and not is_blocked(me, other):
                        mate = c; break
                if mate:
                    hub.wait = [x for x in hub.wait if x != mate]
                    rid = str(uuid.uuid4())
                    hub.rooms[rid] = [uid, mate]
                    hub.room[uid] = rid; hub.room[mate] = rid
                    for a, b in [(uid, mate), (mate, uid)]:
                        d = km(hub.pf[a], hub.pf[b])
                        sh = shared_interest(hub.pf[a], hub.pf[b])
                        await hub.send(a, {"type":"matched","partner":hub.pf[b],"distance":d,"shared":sh,"count":hub.count()})
                else:
                    if uid not in hub.wait: hub.wait.append(uid)
                    await hub.send(uid, {"type":"waiting","count":hub.count()})
            elif t == "msg": await hub.relay(uid, {"type":"msg","text":m.get("text","")})
            elif t == "img": await hub.relay(uid, {"type":"img","data":m.get("data","")})
            elif t == "voice": await hub.relay(uid, {"type":"voice","data":m.get("data",""),"dur":m.get("dur",0)})
            elif t == "sticker": await hub.relay(uid, {"type":"sticker","emoji":m.get("emoji","")})
            elif t == "typing": await hub.relay(uid, {"type":"typing","on":m.get("on",False)})
            elif t in ("call-offer","call-answer","call-ice","call-end","call-reject"): await hub.relay(uid, m)
            elif t == "blind-start":
                await hub.relay(uid, {"type":"blind-start","sec":m.get("sec",180)})
                await hub.send(uid, {"type":"blind-start","sec":m.get("sec",180)})
            elif t == "report":
                p = await hub.relay(uid, {"type":"left"})
                if p: await hub.send(p, {"type":"reported"})
                if p:
                    r = hub.room.pop(p, None)
                    if r: hub.rooms.pop(r, None)
                hub.room.pop(uid, None); hub.wait.append(uid)
                await hub.send(uid, {"type":"waiting","count":hub.count()})
            elif t == "block":
                pid = m.get("pid")
                if pid: hub.pf[uid].setdefault('blocks', []).append(pid)
            elif t == "game":
                game = m.get("game")
                move = m.get("move") or {}
                p = hub.partner(uid)
                if game in ("mafia", "dexter"):
                    if move.get("action") == "assign_role":
                        if p:
                            k = random.choice([True, False])
                            await hub.send(uid, {"type":"game","game":game,"move":{"action":"assign_role","role":"killer" if k else "detective"}})
                            await hub.send(p, {"type":"game","game":game,"move":{"action":"assign_role","role":"detective" if k else "killer"}})
                    elif move.get("action") == "vote":
                        if p: await hub.send(p, {"type":"game","game":game,"move":{"action":"vote","vote":move.get("vote", False)}})
                else:
                    await hub.relay(uid, {"type":"game","game":game,"move":move})
            elif t == "next":
                p = hub.partner(uid)
                if p:
                    await hub.send(p, {"type":"left"})
                    r = hub.room.pop(p, None)
                    if r: hub.rooms.pop(r, None)
                    hub.room.pop(uid, None)
                    if p in hub.ws:
                        hub.wait.append(p)
                        await hub.send(p, {"type":"waiting","count":hub.count()})
                hub.wait.append(uid)
                await hub.send(uid, {"type":"waiting","count":hub.count()})
    except WebSocketDisconnect:
        p = hub.leave(uid)
        if p: await hub.send(p, {"type":"left"})
    except Exception:
        p = hub.leave(uid)
        if p: await hub.send(p, {"type":"left"})

# ============ API ROUTES ============
@app.post("/api/story")
async def add_story(request: Request):
    data = await request.json()
    sid = str(uuid.uuid4())
    STORIES[sid] = {"id": sid, "image": data.get("image",""), "created_at": time.time()}
    return {"ok": True}

@app.get("/api/stories")
async def get_stories():
    return {"stories": list(STORIES.values())}

@app.post("/api/post")
async def add_post(request: Request):
    data = await request.json()
    pid = str(uuid.uuid4())
    POSTS[pid] = {"id": pid, "image": data.get("image",""), "caption": data.get("caption",""), "likes": 0}
    return {"ok": True}

@app.get("/api/posts")
async def get_posts():
    return {"posts": list(POSTS.values())}

@app.post("/api/like/{pid}")
async def like_post(pid: str):
    if pid in POSTS:
        POSTS[pid]["likes"] += 1
        return {"ok": True, "likes": POSTS[pid]["likes"]}
    return {"ok": False}

# ============ YOUTUBE SEARCH API (Spotify Style) ============
@app.get("/api/search_music")
async def search_music(q: str):
    import urllib.request, urllib.parse, re
    url = f"https://www.youtube.com/results?search_query={urllib.parse.quote(q)}"
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
    try:
        with urllib.request.urlopen(req) as response:
            html = response.read().decode('utf-8')
        pattern = re.compile(r'"videoRenderer":\{"videoId":"([^"]+)".*?"title":\{"runs":\[\{"text":"([^"]+)"\}\].*?"ownerText":\{"runs":\[\{"text":"([^"]+)"')
        matches = pattern.findall(html)
        results = []
        for vid, title, author in matches[:10]:
            results.append({
                "id": vid,
                "title": title,
                "artist": author,
                "thumb": f"https://img.youtube.com/vi/{vid}/default.jpg"
            })
        return {"results": results}
    except:
        return {"results": []}

PAGE = r"""<!DOCTYPE html>
<html lang="mn">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,user-scalable=no,viewport-fit=cover">
<title>NEXUS — Ultimate</title>
<meta name="theme-color" content="#0a0a0a">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800;900&family=Space+Grotesk:wght@500;600;700&family=JetBrains+Mono:wght@400;700&display=swap" rel="stylesheet">
<style>
*{box-sizing:border-box;margin:0;padding:0;-webkit-tap-highlight-color:transparent}
:root{
  --bg:#2A0C1B; --card:rgba(42,12,27,.85); --border:rgba(255,224,235,.12);
  --text:#FFE0EB; --muted:rgba(255,224,235,.55); --muted2:rgba(255,224,235,.7);
  --accent:#BE2C55; --accent2:#BE2C55; --accent-text:#FFE0EB;
  --success:#22c55e; --danger:#ef4444;
  --t1:rgba(190,44,85,.35); --t2:rgba(42,12,27,.3);
  --font-body:'Inter',-apple-system,system-ui,sans-serif;
  --font-head:'Space Grotesk',sans-serif;
  --font-mono:'JetBrains Mono',monospace;
}
html,body{height:100%}
body{background:var(--bg);color:var(--text);font-family:var(--font-body);overflow:hidden;line-height:1.5;-webkit-font-smoothing:antialiased;transition:background-color .6s ease,color .3s ease;padding:env(safe-area-inset-top) env(safe-area-inset-right) env(safe-area-inset-bottom) env(safe-area-inset-left)}

/* ============ BACKGROUND ============ */
.bg-wrap{position:fixed;inset:0;z-index:0;overflow:hidden;pointer-events:none}
.bg-orb{position:absolute;border-radius:50%;filter:blur(60px);opacity:.4;mix-blend-mode:screen}
.bg-orb.o1{width:400px;height:400px;background:var(--accent);top:-100px;left:-100px;animation:orbFloat1 15s ease-in-out infinite}
.bg-orb.o2{width:350px;height:350px;background:var(--accent2);bottom:-100px;right:-100px;animation:orbFloat2 18s ease-in-out infinite}
.bg-orb.o3{width:250px;height:250px;background:var(--accent);top:40%;left:60%;animation:orbFloat3 20s ease-in-out infinite}
@keyframes orbFloat1{0%,100%{transform:translate(0,0) scale(1)}33%{transform:translate(80px,60px) scale(1.2)}66%{transform:translate(-40px,100px) scale(.9)}}
@keyframes orbFloat2{0%,100%{transform:translate(0,0) scale(1)}33%{transform:translate(-100px,-80px) scale(1.15)}66%{transform:translate(50px,-50px) scale(1.1)}}
@keyframes orbFloat3{0%,100%{transform:translate(0,0) rotate(0)}50%{transform:translate(-80px,60px) rotate(180deg)}}
.bg-grid{position:absolute;inset:0;background-image:linear-gradient(var(--t1) 1px,transparent 1px),linear-gradient(90deg,var(--t1) 1px,transparent 1px);background-size:60px 60px;opacity:.15;animation:gridMove 30s linear infinite;mask-image:radial-gradient(circle at 50% 50%,black 30%,transparent 80%)}
@keyframes gridMove{from{background-position:0 0}to{background-position:60px 60px}}
.bg-scanline{position:fixed;inset:0;pointer-events:none;z-index:1;background:repeating-linear-gradient(0deg,rgba(0,0,0,.03) 0,rgba(0,0,0,.03) 1px,transparent 1px,transparent 3px);opacity:.6}

/* ============ SPLASH ============ */
#splash{position:fixed;inset:0;z-index:9999;background:radial-gradient(circle at 50% 50%,#1a0512 0%,#050208 100%);display:flex;flex-direction:column;align-items:center;justify-content:center;transition:opacity .8s,visibility .8s;overflow:hidden}
#splash.hide{opacity:0;visibility:hidden}
.splash-logo{position:relative;z-index:2;display:flex;gap:6px;margin-bottom:24px}
.splash-letter{font-family:var(--font-head);font-size:clamp(48px,12vw,96px);font-weight:700;letter-spacing:-3px;color:transparent;background:linear-gradient(135deg,var(--accent) 0%,#ffb8d0 50%,var(--accent) 100%);background-size:200% 200%;-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;animation:letterIn .8s cubic-bezier(.34,1.56,.64,1) both,letterShine 3s ease-in-out infinite 1s;filter:drop-shadow(0 0 20px var(--accent))}
.splash-letter:nth-child(1){animation-delay:.1s,.1s}
.splash-letter:nth-child(2){animation-delay:.25s,.1s}
.splash-letter:nth-child(3){animation-delay:.4s,.1s}
.splash-letter:nth-child(4){animation-delay:.55s,.1s}
.splash-letter:nth-child(5){animation-delay:.7s,.1s}
@keyframes letterIn{from{opacity:0;transform:translateY(40px) scale(.5) rotateX(90deg)}to{opacity:1;transform:translateY(0) scale(1) rotateX(0)}}
@keyframes letterShine{0%,100%{background-position:0% 50%}50%{background-position:100% 50%}}
.splash-tag{color:rgba(255,224,235,.7);font-size:12px;letter-spacing:6px;font-weight:600;text-transform:uppercase;font-family:var(--font-mono);opacity:0;animation:tagIn .8s ease both .9s;margin-bottom:40px}
@keyframes tagIn{from{opacity:0;letter-spacing:20px}to{opacity:.7;letter-spacing:6px}}
.splash-bar{position:relative;z-index:2;width:200px;height:3px;background:rgba(255,224,235,.1);border-radius:99px;overflow:hidden;margin-top:20px}
.splash-bar-fill{height:100%;background:linear-gradient(90deg,var(--accent),#ffb8d0,var(--accent));background-size:200% 100%;width:0%;animation:barLoad 2.5s cubic-bezier(.4,0,.2,1) forwards,barShine 1.5s linear infinite;box-shadow:0 0 15px var(--accent)}
@keyframes barLoad{to{width:100%}}
@keyframes barShine{from{background-position:0% 50%}to{background-position:200% 50%}}
.splash-status{color:rgba(255,224,235,.5);font-size:10px;letter-spacing:4px;font-family:var(--font-mono);margin-top:16px;opacity:0;animation:tagIn .5s ease both 1.2s;position:relative;z-index:2}

/* ============ SCREENS ============ */
.screen{display:none;height:100vh;flex-direction:column;position:relative;z-index:2;overflow:hidden}
.screen.on{display:flex;animation:fadeScreen .6s cubic-bezier(.4,0,.2,1)}
@keyframes fadeScreen{from{opacity:0;transform:translateY(10px)}to{opacity:1;transform:translateY(0)}}
.wrap{flex:1;overflow-y:auto;padding:24px 20px;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center}
.wrap.top{justify-content:flex-start;padding-top:40px}
::-webkit-scrollbar{width:8px;height:8px}
::-webkit-scrollbar-track{background:transparent}
::-webkit-scrollbar-thumb{background:var(--border);border-radius:4px}
::-webkit-scrollbar-thumb:hover{background:var(--accent)}

/* ============ TEXT ============ */
.grad-text{background:linear-gradient(90deg,var(--accent),var(--text),var(--accent),var(--accent2),var(--accent));background-size:300% 100%;-webkit-background-clip:text;-webkit-text-fill-color:transparent;background-clip:text;animation:gradFlow 5s linear infinite;font-weight:900}
@keyframes gradFlow{from{background-position:0% 50%}to{background-position:300% 50%}}
h1{font-family:var(--font-head);font-size:28px;font-weight:700;letter-spacing:-.7px;line-height:1.15;margin-bottom:8px}
h1.xl{font-size:clamp(38px,10vw,64px);letter-spacing:-2px;line-height:1.05;font-weight:700}
h2{font-family:var(--font-head);font-size:22px;font-weight:700;letter-spacing:-.5px;margin-bottom:12px}
.text-muted{color:var(--muted);font-size:13px;line-height:1.6}
.text-purple{color:var(--accent)}
.text-lime{color:var(--accent2)}

/* ============ STAGGER ============ */
.stag > *{opacity:0;animation:stagIn .7s cubic-bezier(.34,1.56,.64,1) forwards}
@keyframes stagIn{from{opacity:0;transform:translateY(30px) scale(.95)}to{opacity:1;transform:translateY(0) scale(1)}}
.stag > *:nth-child(1){animation-delay:.05s}
.stag > *:nth-child(2){animation-delay:.15s}
.stag > *:nth-child(3){animation-delay:.25s}
.stag > *:nth-child(4){animation-delay:.35s}
.stag > *:nth-child(5){animation-delay:.45s}
.stag > *:nth-child(6){animation-delay:.55s}
.stag > *:nth-child(7){animation-delay:.65s}

.typewriter{overflow:hidden;white-space:nowrap;border-right:3px solid var(--accent);animation:typeW 3.5s steps(40,end) both,blinkBorder 1s step-end infinite;max-width:fit-content;margin:0 auto;display:inline-block}
@keyframes typeW{from{width:0}to{width:100%}}
@keyframes blinkBorder{0%,100%{border-color:transparent}50%{border-color:var(--accent)}}

.badge{display:inline-flex;align-items:center;gap:6px;padding:6px 14px;border-radius:99px;font-size:11px;font-weight:600;letter-spacing:.5px;font-family:var(--font-mono)}
.badge-green{background:rgba(34,197,94,.12);border:1px solid rgba(34,197,94,.3);color:#4ade80;animation:badgePulse 2s ease-in-out infinite}
@keyframes badgePulse{0%,100%{box-shadow:0 0 0 0 rgba(34,197,94,.4)}50%{box-shadow:0 0 0 8px rgba(34,197,94,0)}}
.badge .d{width:6px;height:6px;border-radius:50%;background:currentColor;animation:pulse 1.5s infinite}
@keyframes pulse{0%,100%{opacity:1}50%{opacity:.3}}

/* ============ CARD ============ */
.card{position:relative;background:var(--card);border:1px solid var(--border);border-radius:22px;padding:24px;max-width:460px;width:100%;box-shadow:0 24px 60px rgba(0,0,0,.45);backdrop-filter:blur(20px);overflow:hidden}
.card::before{content:'';position:absolute;top:-50%;left:-50%;width:200%;height:200%;background:conic-gradient(from 0deg,transparent 0deg,var(--accent) 40deg,transparent 80deg,transparent 360deg);animation:rotBorder 6s linear infinite;opacity:.5;z-index:-1}
@keyframes rotBorder{to{transform:rotate(360deg)}}
.card::after{content:'';position:absolute;inset:1px;background:var(--card);border-radius:21px;z-index:-1}

/* ============ BUTTONS ============ */
.btn{position:relative;width:100%;padding:14px 20px;border:none;border-radius:14px;font-size:15px;font-weight:700;cursor:pointer;background:linear-gradient(135deg,var(--accent),var(--accent2));color:var(--accent-text);margin-top:8px;transition:transform .25s cubic-bezier(.34,1.56,.64,1),box-shadow .3s;letter-spacing:.3px;overflow:hidden;font-family:var(--font-body);box-shadow:0 8px 25px rgba(0,0,0,.3),0 0 0 var(--accent)}
.btn::before{content:'';position:absolute;inset:-2px;border-radius:15px;background:linear-gradient(135deg,var(--accent),var(--accent2));filter:blur(12px);opacity:0;transition:opacity .3s;z-index:-1}
.btn:hover{transform:translateY(-3px) scale(1.02)}
.btn:hover::before{opacity:.8}
.btn:active{transform:translateY(-1px) scale(.99);animation:bounceTap .3s}
@keyframes bounceTap{0%{transform:scale(.99)}50%{transform:scale(.96)}100%{transform:scale(.99)}}
.btn.dark{background:rgba(255,255,255,.08);color:var(--text)}
.btn.dark:hover{background:rgba(255,255,255,.15)}
.btn.dark::before{display:none}
.btn:disabled{opacity:.4;cursor:not-allowed;transform:none!important;box-shadow:none!important}

/* ============ FIELDS ============ */
.field{margin-top:16px;text-align:left}
.field label{display:block;color:var(--muted2);font-size:11px;font-weight:700;letter-spacing:1.2px;text-transform:uppercase;margin-bottom:8px;font-family:var(--font-mono)}
.field input{width:100%;padding:14px 16px;background:rgba(0,0,0,.35);border:1px solid var(--border);color:var(--text);border-radius:12px;font-size:15px;outline:none;font-family:var(--font-body);transition:.25s}
.field input:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--t1),0 0 20px var(--accent);background:rgba(0,0,0,.5);transform:scale(1.01)}

.gender-row{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:8px}
.g-btn{padding:16px 12px;background:rgba(0,0,0,.35);border:1.5px solid var(--border);color:var(--muted2);border-radius:14px;cursor:pointer;font-size:13px;font-weight:700;transition:.3s cubic-bezier(.34,1.56,.64,1);display:flex;flex-direction:column;align-items:center;gap:6px;font-family:var(--font-body)}
.g-btn .icon{font-size:22px;transition:.3s}
.g-btn:hover{border-color:rgba(255,255,255,.3);color:#fff;transform:translateY(-3px) scale(1.03)}
.g-btn.sel{border-color:var(--accent);background:var(--accent);color:var(--accent-text);box-shadow:0 0 25px var(--accent);transform:translateY(-2px)}
.g-btn.sel.lgbtq{border-color:#a855f7;background:linear-gradient(135deg,rgba(239,68,68,.35),rgba(234,179,8,.35),rgba(34,197,94,.35),rgba(59,130,246,.35),rgba(168,85,247,.35));color:#fff;box-shadow:0 0 25px rgba(168,85,247,.5)}

.check-row{display:flex;align-items:center;gap:10px;padding:14px;background:rgba(0,0,0,.35);border:1px solid var(--border);border-radius:12px;margin-top:12px;cursor:pointer;transition:.2s}
.check-row:hover{border-color:rgba(255,255,255,.2);transform:translateX(3px)}
.check-row input{accent-color:var(--accent);width:16px;height:16px;cursor:pointer}
.check-row span{font-size:13px;color:var(--muted2);flex:1}

.chips{display:flex;flex-wrap:wrap;gap:8px;margin-top:8px}
.chip{padding:8px 14px;background:rgba(0,0,0,.35);border:1px solid var(--border);color:var(--muted2);border-radius:99px;font-size:12px;font-weight:600;cursor:pointer;transition:.3s cubic-bezier(.34,1.56,.64,1);font-family:var(--font-body)}
.chip:hover{border-color:rgba(255,255,255,.3);transform:translateY(-3px) rotate(-2deg)}
.chip.sel{background:var(--accent);color:var(--accent-text);border-color:var(--accent);transform:scale(1.08);box-shadow:0 0 15px var(--accent)}

.zigrid{display:grid;grid-template-columns:repeat(4,1fr);gap:6px;margin-top:8px}
.zigrid button{padding:10px 4px;background:rgba(0,0,0,.35);border:1px solid var(--border);color:var(--muted2);border-radius:10px;cursor:pointer;font-size:10px;font-weight:700;transition:.25s cubic-bezier(.34,1.56,.64,1);font-family:var(--font-body)}
.zigrid button:hover{border-color:rgba(255,255,255,.3);color:#fff;transform:translateY(-3px) scale(1.05)}
.zigrid button.sel{background:var(--accent);color:var(--accent-text);border-color:var(--accent);box-shadow:0 0 15px var(--accent)}

.stats{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin:24px 0;max-width:520px;width:100%}
.stat{position:relative;background:var(--card);border:1px solid var(--border);border-radius:16px;padding:16px 8px;text-align:center;backdrop-filter:blur(20px);transition:.3s;overflow:hidden;cursor:default}
.stat:hover{transform:translateY(-6px) scale(1.03);border-color:var(--accent);box-shadow:0 15px 40px rgba(0,0,0,.4),0 0 25px var(--accent)}
.stat .v{font-size:22px;font-weight:900;letter-spacing:-.5px;font-family:var(--font-head)}
.stat .l{font-size:10px;color:var(--muted);letter-spacing:1px;margin-top:4px;text-transform:uppercase;font-family:var(--font-mono)}

.themes{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:12px;max-height:300px;overflow-y:auto;padding:4px 6px 4px 4px}
.theme-item{position:relative;aspect-ratio:1;border-radius:16px;cursor:pointer;border:2px solid transparent;transition:all .4s cubic-bezier(.34,1.56,.64,1);overflow:hidden;box-shadow:0 4px 12px rgba(0,0,0,.3)}
.theme-item:hover{transform:translateY(-8px) scale(1.1) rotate(2deg);box-shadow:0 15px 40px rgba(0,0,0,.5),0 0 30px var(--accent);z-index:5}
.theme-item.sel{border-color:#fff;box-shadow:0 0 0 2px var(--bg),0 0 0 4px var(--accent),0 8px 20px rgba(0,0,0,.5);transform:scale(1.06)}
.theme-item .swatches{position:absolute;inset:0;display:grid;grid-template-areas:"a a" "b c";grid-template-columns:1fr 1fr;grid-template-rows:1fr 1fr}
.theme-item .swatches .s-a{grid-area:a}
.theme-item .swatches .s-b{grid-area:b}
.theme-item .swatches .s-c{grid-area:c}
.theme-item .theme-name{position:absolute;left:0;right:0;bottom:0;padding:8px 6px 6px;background:linear-gradient(to top,rgba(0,0,0,.9),transparent);color:#fff;font-size:9px;font-weight:900;letter-spacing:.5px;text-align:center;text-transform:uppercase;opacity:0;transform:translateY(6px);transition:.3s;font-family:var(--font-mono);white-space:nowrap;overflow:hidden;text-overflow:ellipsis;z-index:2}
.theme-item:hover .theme-name,.theme-item.sel .theme-name{opacity:1;transform:translateY(0)}
.theme-item .theme-check{position:absolute;top:6px;right:6px;width:18px;height:18px;background:#fff;border-radius:50%;color:#000;display:flex;align-items:center;justify-content:center;font-size:11px;font-weight:900;z-index:3;opacity:0;transform:scale(0);transition:.3s}
.theme-item.sel .theme-check{opacity:1;transform:scale(1)}

/* ============ CHAT ============ */
.chat{display:flex;flex-direction:column;height:100vh}
.chat-head{padding:14px 18px;display:flex;justify-content:space-between;align-items:center;background:rgba(0,0,0,.55);backdrop-filter:blur(24px);border-bottom:1px solid var(--border);z-index:10;flex-shrink:0}
.chat-head .info{display:flex;align-items:center;gap:12px;flex:1;min-width:0}
.avatar{width:46px;height:46px;border-radius:50%;background:linear-gradient(135deg,var(--accent),var(--accent2));display:flex;align-items:center;justify-content:center;font-size:20px;flex-shrink:0;overflow:hidden;font-weight:900;color:var(--accent-text);box-shadow:0 0 20px var(--accent);position:relative}
.avatar img{width:100%;height:100%;object-fit:cover}
.chat-head .name{font-weight:800;font-size:15px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.chat-head .sub{font-size:10px;color:var(--muted);letter-spacing:1.5px;display:flex;align-items:center;gap:5px;margin-top:2px;font-family:var(--font-mono)}
.dot{width:6px;height:6px;border-radius:50%;background:var(--success);animation:pulse 1.5s infinite;box-shadow:0 0 8px var(--success)}

.sidebar{position:fixed;left:14px;top:50%;transform:translateY(-50%);display:flex;flex-direction:column;gap:8px;z-index:15}
.sbtn{width:46px;height:46px;border-radius:14px;background:rgba(0,0,0,.55);border:1px solid var(--border);color:var(--muted2);display:flex;align-items:center;justify-content:center;font-size:18px;cursor:pointer;transition:.3s cubic-bezier(.34,1.56,.64,1);backdrop-filter:blur(15px);position:relative}
.sbtn:hover{border-color:var(--accent);color:var(--accent);transform:scale(1.15) rotate(8deg);box-shadow:0 0 25px var(--accent)}

.msgs{flex:1;overflow-y:auto;padding:20px 20px 20px 72px;display:flex;flex-direction:column;gap:10px;scroll-behavior:smooth}
.msg{max-width:78%;padding:12px 16px;border-radius:18px;font-size:14px;line-height:1.5;word-wrap:break-word;animation:msgIn .4s cubic-bezier(.34,1.56,.64,1) both;position:relative}
@keyframes msgIn{from{opacity:0;transform:scale(.7) translateY(20px)}to{opacity:1;transform:scale(1) translateY(0)}}
.msg.u{align-self:flex-end;background:linear-gradient(135deg,var(--accent),var(--accent2));color:var(--accent-text);border-bottom-right-radius:4px;box-shadow:0 4px 15px var(--t1)}
.msg.p{align-self:flex-start;background:rgba(0,0,0,.45);border:1px solid var(--border);border-bottom-left-radius:4px;backdrop-filter:blur(10px)}
.msg img{max-width:100%;border-radius:12px;display:block}
.msg .lbl{font-size:10px;opacity:.75;display:block;margin-bottom:3px;font-weight:700;font-family:var(--font-mono);letter-spacing:.5px}
.msg .sticker{font-size:60px;line-height:1;display:block;padding:2px;animation:stickerIn .5s cubic-bezier(.34,1.56,.64,1)}
@keyframes stickerIn{from{transform:scale(0) rotate(-40deg)}to{transform:scale(1) rotate(0)}}
.msg audio{max-width:100%;margin-top:4px;border-radius:20px}
.sys{text-align:center;color:var(--muted);font-size:12px;padding:8px;font-style:italic;animation:msgIn .4s ease;letter-spacing:.3px}
.tag-shared{display:inline-block;background:rgba(34,197,94,.15);color:#4ade80;border:1px solid rgba(34,197,94,.3);padding:2px 10px;border-radius:99px;font-size:10px;margin:0 3px;font-family:var(--font-mono);font-weight:700}

.typing{padding:4px 72px 4px;font-size:11px;color:var(--muted);font-style:italic;flex-shrink:0;height:26px;display:flex;align-items:center;gap:8px}
.typing-dots{display:inline-flex;gap:3px}
.typing-dots span{width:5px;height:5px;border-radius:50%;background:var(--accent);animation:typingBounce 1.4s infinite}
.typing-dots span:nth-child(2){animation-delay:.2s}
.typing-dots span:nth-child(3){animation-delay:.4s}
@keyframes typingBounce{0%,60%,100%{transform:translateY(0);opacity:.4}30%{transform:translateY(-6px);opacity:1}}

.chat-foot{padding:14px 20px 14px 72px;background:rgba(0,0,0,.55);backdrop-filter:blur(24px);border-top:1px solid var(--border);flex-shrink:0}
.inputs{display:flex;gap:8px;align-items:center;max-width:900px;margin:0 auto}
.inputs input[type=text]{flex:1;padding:14px 18px;background:rgba(0,0,0,.45);border:1px solid var(--border);color:var(--text);border-radius:24px;font-size:14px;outline:none;font-family:var(--font-body);transition:.25s}
.inputs input[type=text]:focus{border-color:var(--accent);box-shadow:0 0 0 3px var(--t1),0 0 20px var(--accent);transform:scale(1.01)}
.icon-btn{width:46px;height:46px;padding:0;background:rgba(0,0,0,.45);border:1px solid var(--border);color:var(--muted2);border-radius:50%;cursor:pointer;font-size:17px;display:flex;align-items:center;justify-content:center;transition:.3s cubic-bezier(.34,1.56,.64,1);flex-shrink:0}
.icon-btn:hover{border-color:var(--accent);color:var(--accent);transform:scale(1.15) rotate(-8deg);box-shadow:0 0 20px var(--accent)}
.icon-btn.rec{background:var(--danger);color:#fff;border-color:var(--danger);animation:pulse 1s infinite;box-shadow:0 0 25px var(--danger)}
.send-btn{width:46px;height:46px;padding:0;background:linear-gradient(135deg,var(--accent),var(--accent2));border:none;border-radius:50%;color:var(--accent-text);cursor:pointer;font-size:17px;display:flex;align-items:center;justify-content:center;transition:.3s cubic-bezier(.34,1.56,.64,1);flex-shrink:0;box-shadow:0 0 20px var(--accent)}
.send-btn:hover{transform:scale(1.2) rotate(45deg);box-shadow:0 0 35px var(--accent)}

.coins{position:fixed;top:calc(14px + env(safe-area-inset-top));right:14px;z-index:30;background:rgba(0,0,0,.7);border:1.5px solid var(--accent);padding:8px 16px;border-radius:99px;font-size:14px;font-weight:900;color:var(--accent);display:flex;align-items:center;gap:6px;backdrop-filter:blur(15px);box-shadow:0 0 20px var(--accent);transition:.3s;font-family:var(--font-mono);animation:coinFloat 3s ease-in-out infinite}
@keyframes coinFloat{0%,100%{transform:translateY(0)}50%{transform:translateY(-4px)}}
.coins:hover{transform:scale(1.08)}

.stickers{position:absolute;bottom:90px;left:72px;right:20px;background:var(--card);border:1px solid var(--border);border-radius:20px;padding:14px;backdrop-filter:blur(20px);display:none;max-width:400px;z-index:20;box-shadow:0 20px 60px rgba(0,0,0,.6)}
.stickers.on{display:block}
.stickers-grid{display:grid;grid-template-columns:repeat(6,1fr);gap:6px}
.stickers-grid button{font-size:26px;background:transparent;border:none;cursor:pointer;padding:6px;border-radius:10px;transition:.25s cubic-bezier(.34,1.56,.64,1)}
.stickers-grid button:hover{background:rgba(255,255,255,.1);transform:scale(1.35) rotate(-12deg)}

.radar{width:160px;height:160px;margin:0 auto 20px;position:relative}
.radar::before,.radar::after{content:'';position:absolute;inset:0;border-radius:50%;border:1.5px solid var(--accent);opacity:.4;animation:radar 2s ease-out infinite}
.radar::after{animation-delay:1s}
@keyframes radar{0%{transform:scale(.3);opacity:.6}100%{transform:scale(1);opacity:0}}
.radar .core{position:absolute;inset:45px;border-radius:50%;background:linear-gradient(135deg,var(--accent),var(--accent2));display:flex;align-items:center;justify-content:center;font-size:36px;color:var(--accent-text);box-shadow:0 0 50px var(--accent),inset 0 0 20px rgba(255,255,255,.2);animation:float 3s ease-in-out infinite}
@keyframes float{0%,100%{transform:translateY(0)}50%{transform:translateY(-10px)}}

.modal{position:fixed;inset:0;z-index:100;background:rgba(0,0,0,.88);backdrop-filter:blur(10px);display:none;align-items:center;justify-content:center;padding:20px}
.modal.on{display:flex;animation:fadeIn .3s}
@keyframes fadeIn{from{opacity:0}to{opacity:1}}
.mbox{background:var(--bg);border:1px solid var(--border);border-radius:26px;padding:28px;max-width:440px;width:100%;text-align:center;animation:mboxIn .5s cubic-bezier(.34,1.56,.64,1);max-height:90vh;overflow-y:auto;box-shadow:0 30px 80px rgba(0,0,0,.7)}
@keyframes mboxIn{from{opacity:0;transform:scale(.75) translateY(40px)}to{opacity:1;transform:scale(1) translateY(0)}}

.games-grid{display:grid;grid-template-columns:repeat(3,1fr);gap:10px;margin-top:16px}
.game-card{background:rgba(0,0,0,.35);border:1px solid var(--border);border-radius:16px;padding:16px 8px;text-align:center;cursor:pointer;transition:.35s cubic-bezier(.34,1.56,.64,1);position:relative;overflow:hidden}
.game-card:hover{transform:translateY(-8px) scale(1.05);border-color:var(--accent);background:rgba(255,255,255,.08);box-shadow:0 15px 40px rgba(0,0,0,.4),0 0 25px var(--accent)}
.game-card .gi{font-size:32px;display:block;margin-bottom:6px;transition:.35s}
.game-card:hover .gi{transform:scale(1.3) rotate(-15deg)}
.game-card .gn{font-size:11px;font-weight:800}
.game-card .gc{font-size:10px;color:var(--accent);margin-top:4px;background:rgba(0,0,0,.5);padding:2px 8px;border-radius:99px;display:inline-block;font-weight:700;font-family:var(--font-mono)}
.game-card.big{grid-column:span 3}
.game-card.big.mafia{background:linear-gradient(135deg,rgba(239,68,68,.2),rgba(15,15,15,.7));border-color:#ef4444}
.game-card.big.dexter{background:linear-gradient(135deg,rgba(168,85,247,.25),rgba(15,15,15,.7));border-color:#a855f7}

.board{display:grid;gap:3px;margin:16px auto;justify-content:center;user-select:none}
.board.ttt{grid-template-columns:repeat(3,72px);gap:6px}
.cell{aspect-ratio:1;display:flex;align-items:center;justify-content:center;font-size:28px;cursor:pointer;border-radius:6px;transition:.25s cubic-bezier(.34,1.56,.64,1);font-weight:900;position:relative}
.cell.empty{background:rgba(0,0,0,.4);border:1px solid var(--border);border-radius:10px;color:var(--text)}
.cell:hover{box-shadow:0 0 15px var(--accent);transform:scale(1.08);z-index:2}

.call{position:fixed;inset:0;z-index:150;background:#000;display:none;flex-direction:column}
.call.on{display:flex;animation:fadeIn .3s}
.call-video{flex:1;position:relative}
.call-video video{position:absolute;inset:0;width:100%;height:100%;object-fit:cover}
.call-video video#localV{width:110px;height:150px;bottom:20px;right:20px;left:auto;top:auto;border-radius:16px;border:2px solid var(--accent);z-index:2;box-shadow:0 0 25px var(--accent)}
.call-info{position:absolute;top:20px;left:20px;right:20px;display:flex;justify-content:space-between;align-items:center;background:rgba(0,0,0,.6);padding:12px 20px;border-radius:16px;backdrop-filter:blur(15px);z-index:3;font-size:14px;font-weight:700}
.call-timer{font-family:var(--font-mono);font-size:16px;color:var(--accent)}
.call-ctrl{padding:20px;display:flex;justify-content:center;gap:16px;background:var(--card);border-top:1px solid var(--border)}
.cbtn{width:60px;height:60px;border-radius:50%;border:none;cursor:pointer;font-size:24px;background:rgba(255,255,255,.1);color:var(--text);transition:.3s cubic-bezier(.34,1.56,.64,1)}
.cbtn:hover{transform:scale(1.15) rotate(-8deg)}
.cbtn.end{background:var(--danger)}
.cbtn.mute{background:#eab308;color:#000}

.hist{position:fixed;top:0;right:0;bottom:0;width:340px;max-width:88vw;background:var(--bg);border-left:1px solid var(--border);z-index:120;transform:translateX(100%);transition:.4s cubic-bezier(.34,1.56,.64,1);display:flex;flex-direction:column;box-shadow:-15px 0 40px rgba(0,0,0,.5)}
.hist.on{transform:translateX(0)}
.hist-head{padding:18px;border-bottom:1px solid var(--border);display:flex;justify-content:space-between;align-items:center;font-weight:900;font-size:15px;font-family:var(--font-head)}
.hist-body{flex:1;overflow-y:auto;padding:12px}
.hitem{padding:14px;border-bottom:1px solid var(--border);font-size:13px;border-radius:10px;transition:.25s;cursor:pointer}
.hitem:hover{background:rgba(255,255,255,.05);transform:translateX(-8px)}
.hitem .hn{font-weight:800;color:var(--accent);margin-bottom:4px}
.hitem .ht{color:var(--muted);font-size:11px;font-family:var(--font-mono)}

.toast{position:fixed;top:calc(20px + env(safe-area-inset-top));left:50%;transform:translateX(-50%) translateY(-100px);background:var(--bg);border:1px solid var(--accent);color:var(--text);padding:14px 24px;border-radius:14px;font-size:13px;font-weight:700;z-index:200;opacity:0;transition:.4s cubic-bezier(.34,1.56,.64,1);pointer-events:none;backdrop-filter:blur(20px);box-shadow:0 15px 40px rgba(0,0,0,.5),0 0 20px var(--accent);display:flex;align-items:center;gap:10px;max-width:90vw}
.toast.on{opacity:1;transform:translateX(-50%) translateY(0)}
.toast .t-icon{font-size:18px}

.timer{position:fixed;top:calc(70px + env(safe-area-inset-top));left:50%;transform:translateX(-50%);background:var(--card);border:2px solid var(--accent);padding:10px 24px;border-radius:99px;font-family:var(--font-mono);font-size:16px;font-weight:900;color:var(--accent);z-index:40;display:none;backdrop-filter:blur(15px);box-shadow:0 0 30px var(--accent)}
.timer.on{display:block}
.timer.warn{border-color:var(--danger);color:var(--danger);animation:pulse 1s infinite;box-shadow:0 0 30px var(--danger)}

/* ============ SPOTIFY MUSIC ============ */
.music-modal{position:fixed;inset:0;z-index:200;background:#121212;display:none;flex-direction:column;color:#fff}
.music-modal.on{display:flex}
.music-head{padding:20px;display:flex;align-items:center;gap:16px;background:linear-gradient(180deg,#1DB954 0%,#121212 100%);flex-shrink:0}
.music-head h2{font-size:24px;font-weight:800;color:#fff;margin:0}
.music-body{flex:1;overflow-y:auto;padding:20px}
.music-search{display:flex;gap:10px;margin-bottom:20px}
.music-search input{flex:1;padding:14px 18px;background:#282828;border:none;border-radius:24px;color:#fff;font-size:14px;outline:none}
.music-search input::placeholder{color:#b3b3b3}
.music-search button{background:#1DB954;color:#000;border:none;padding:0 24px;border-radius:24px;font-weight:800;cursor:pointer;transition:.2s}
.music-search button:hover{transform:scale(1.05);background:#1ed760}
.music-section-title{font-size:16px;font-weight:700;margin-bottom:12px;margin-top:24px;display:flex;justify-content:space-between;align-items:center}
.song-list{display:flex;flex-direction:column;gap:4px}
.song-item{display:flex;align-items:center;gap:12px;padding:10px;border-radius:8px;cursor:pointer;transition:.2s}
.song-item:hover{background:rgba(255,255,255,.1)}
.song-item.active{background:rgba(29,185,84,.2)}
.song-cover{width:48px;height:48px;border-radius:6px;background:linear-gradient(135deg,#1DB954,#191414);display:flex;align-items:center;justify-content:center;font-size:20px;flex-shrink:0}
.song-info{flex:1;min-width:0}
.song-title{font-size:14px;font-weight:700;color:#fff;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.song-artist{font-size:12px;color:#b3b3b3;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.song-del{background:none;border:none;color:#b3b3b3;font-size:18px;cursor:pointer;padding:8px;opacity:0;transition:.2s}
.song-item:hover .song-del{opacity:1}
.song-del:hover{color:#ff4444}
.empty-msg{text-align:center;color:#b3b3b3;padding:40px 20px;font-size:14px}

.spotify-player{position:fixed;bottom:0;left:0;right:0;z-index:210;background:linear-gradient(180deg,#181818 0%,#000 100%);border-top:1px solid #282828;padding:10px 16px;transform:translateY(100%);transition:.4s cubic-bezier(.34,1.56,.64,1)}
.spotify-player.on{transform:translateY(0)}
.sp-info{display:flex;align-items:center;gap:12px;margin-bottom:10px}
.sp-cover{width:44px;height:44px;border-radius:6px;background:linear-gradient(135deg,#1DB954,#191414);display:flex;align-items:center;justify-content:center;font-size:20px;flex-shrink:0}
.sp-text{flex:1;min-width:0}
.sp-title{font-size:13px;font-weight:700;color:#fff;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.sp-artist{font-size:11px;color:#b3b3b3}
.sp-controls{display:flex;justify-content:center;align-items:center;gap:24px}
.sp-btn{background:none;border:none;color:#fff;font-size:20px;cursor:pointer;padding:6px;transition:.2s}
.sp-btn:hover{color:#1DB954;transform:scale(1.1)}
.sp-btn.play{width:44px;height:44px;border-radius:50%;background:#fff;color:#000;font-size:18px;display:flex;align-items:center;justify-content:center}
.sp-btn.play:hover{transform:scale(1.1);background:#1DB954;color:#fff}

@media(max-width:600px){
  h1.xl{font-size:38px}
  .card{padding:20px;border-radius:18px}
  .sidebar{left:8px;gap:6px}
  .sbtn{width:42px;height:42px;font-size:16px}
  .msgs{padding:16px 14px 16px 58px}
  .chat-foot{padding:12px 14px 12px 58px}
  .typing{padding-left:58px}
  .stickers{left:58px;right:14px;bottom:80px}
  .board.ttt{grid-template-columns:repeat(3,64px)}
  .coins{font-size:12px;padding:6px 14px}
}
</style>
</head>
<body>

<!-- BACKGROUND -->
<div class="bg-wrap">
  <div class="bg-orb o1"></div>
  <div class="bg-orb o2"></div>
  <div class="bg-orb o3"></div>
  <div class="bg-grid"></div>
</div>
<div class="bg-scanline"></div>

<!-- SPLASH -->
<div id="splash">
  <div class="splash-logo">
    <span class="splash-letter">N</span>
    <span class="splash-letter">E</span>
    <span class="splash-letter">X</span>
    <span class="splash-letter">U</span>
    <span class="splash-letter">S</span>
  </div>
  <div class="splash-tag">ANONYMOUS CHAT & GAMES</div>
  <div class="splash-bar"><div class="splash-bar-fill"></div></div>
  <div class="splash-status">Loading<span class="splash-dot">.</span><span class="splash-dot">.</span><span class="splash-dot">.</span></div>
</div>

<!-- LANDING -->
<div id="s-land" class="screen on">
  <div class="wrap">
    <div class="stag" style="max-width:520px;width:100%;display:flex;flex-direction:column;align-items:center">
      <div class="badge badge-green"><span class="d"></span>НЭРГҮЙ · БҮРТГЭЛГҮЙ</div>
      <h1 class="xl" style="margin-top:20px">
        <span class="typewriter">Танихгүй нэгэнтэй</span><br>
        <span class="grad-text">танилц. Тоглоом</span><br>
        <span class="grad-text">тоглож, хөгжилдөөрэй.</span>
      </h1>
      <p class="text-muted" style="max-width:480px;margin:18px 0">Ганцаардсан, бүрэн нууц чат. Реакц, хариулт, зураг — таалагдсан хүнээ найзаараа нэм.</p>
      <div class="stats">
        <div class="stat"><div class="v" data-target="1034">0</div><div class="l">ЧАТ/ЦАГ</div></div>
        <div class="stat"><div class="v" data-target="8">0</div><div class="l">ТОГЛООМ</div></div>
        <div class="stat"><div class="v" data-target="38">0</div><div class="l">ЗАГВАР</div></div>
      </div>
      <div class="card" style="max-width:400px">
        <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:12px">
          <div style="font-weight:900;font-size:16px">10 секундэд эхэл</div>
          <div class="badge badge-green">ҮНЭГҮЙ</div>
        </div>
        <button class="btn" onclick="go('s-age')">Чат эхлүүлэх →</button>
      </div>
    </div>
  </div>
</div>

<!-- 18+ -->
<div id="s-age" class="screen">
  <div class="wrap">
    <div class="card stag" style="text-align:center;max-width:400px">
      <div style="font-size:64px;margin-bottom:16px;animation:float 3s ease-in-out infinite">🛡️</div>
      <h1>18+ Насны хязгаарлалт</h1>
      <p class="text-muted">Энэхүү апп нь зөвхөн насанд хүрэгчдэд зориулагдсан.</p>
      <div style="display:grid;grid-template-columns:1fr 1fr;gap:8px;margin-top:20px">
        <button class="btn" onclick="go('s-terms')">✓ Тийм</button>
        <button class="btn dark" onclick="alert('Уучлаарай')">✗ Үгүй</button>
      </div>
    </div>
  </div>
</div>

<!-- TERMS -->
<div id="s-terms" class="screen">
  <div class="wrap">
    <div class="card stag">
      <h1 style="margin-bottom:16px">Үйлчилгээний нөхцөл</h1>
      <div style="background:rgba(239,68,68,.12);border:1px solid rgba(239,68,68,.35);border-radius:12px;padding:14px;font-size:12px;color:#fca5a5;text-align:left;line-height:1.6">
        ⚠️ <b>Сануулга:</b> NEXUS бол зөвхөн цэвэр харилцаа, ярианы орон зай. Зүй бус мессежийг репортловол модератор шалгана.
      </div>
      <label class="check-row" style="margin-top:14px">
        <input type="checkbox" id="agree" onchange="document.getElementById('terms-btn').disabled=!this.checked">
        <span>Би 18+ настай бөгөөд <u>Үйлчилгээний нөхцөл</u>-г зөвшөөрч байна.</span>
      </label>
      <button class="btn" id="terms-btn" disabled onclick="go('s-profile')" style="margin-top:16px">Үргэлжлүүлэх →</button>
      <button class="btn dark" onclick="go('s-land')">← Буцах</button>
    </div>
  </div>
</div>

<!-- PROFILE -->
<div id="s-profile" class="screen">
  <div class="wrap top">
    <div style="max-width:460px;width:100%">
      <h1>Танилцуулга <span class="text-purple">бөглөөд</span> эхэл</h1>
      <p class="text-muted" style="margin-bottom:18px">Бүх мэдээлэл нэргүй хадгалагдана</p>
      <div class="card">
        <label for="av" style="display:block;cursor:pointer">
          <div class="avatar" id="avEl" style="width:92px;height:92px;font-size:38px;margin:0 auto 8px">
            <span id="avEmoji">📷</span>
          </div>
        </label>
        <input type="file" id="av" accept="image/*" style="display:none">
        <div class="text-muted" style="text-align:center;margin-bottom:18px;font-size:10px;letter-spacing:1.2px;font-family:var(--font-mono)">ЗУРАГ ОРУУЛАХ</div>
        <div class="field">
          <label>НЭР (NICKNAME)</label>
          <input type="text" id="nick" placeholder="Нууцлаг Т..." maxlength="20">
        </div>
        <div class="field">
          <label>1 · ХҮЙС</label>
          <div class="gender-row">
            <button class="g-btn" onclick="pick('male',this)"><span class="icon">♂</span>Эрэгтэй</button>
            <button class="g-btn" onclick="pick('female',this)"><span class="icon">♀</span>Эмэгтэй</button>
          </div>
          <button class="g-btn lgbtq" id="lgbtqBtn" onclick="toggleLgbtq()" style="width:100%;margin-top:10px;flex-direction:row;justify-content:center"><span class="icon">🏳️‍🌈</span>LGBTQ+</button>
        </div>
        <label class="check-row">
          <input type="checkbox" checked disabled>
          <span>Хүйсээ харилцагчид харуулах</span>
        </label>
        <div class="field">
          <label>2 · НАС</label>
          <input type="number" id="age" min="18" max="99" value="19">
        </div>
        <div class="field">
          <label>3 · ЗУРХАЙ</label>
          <div class="zigrid" id="zg"></div>
        </div>
        <div class="field">
          <label>4 · СОНИРХОЛ (2-5)</label>
          <div class="chips" id="chips"></div>
        </div>
        <div class="field">
          <label>5 · РАДИУС: <span class="text-lime" id="radVal" style="font-weight:900">1000</span> КМ</label>
          <input type="range" id="radius" min="5" max="5000" value="1000" step="5" style="width:100%;accent-color:var(--accent)" oninput="document.getElementById('radVal').textContent=this.value">
        </div>
        <div class="field">
          <label>6 · ӨНГӨНИЙ ЗАГВАР</label>
          <div class="themes" id="themes"></div>
        </div>
        <button class="btn" style="margin-top:20px" onclick="start()">✨ Чат эхлүүлэх</button>
        <div class="text-muted" style="text-align:center;margin-top:10px;font-size:10px;letter-spacing:1.2px;font-family:var(--font-mono)">1 ЧАТ = 5 ЗООС · 80 ЗООС ҮНЭГҮЙ</div>
      </div>
    </div>
  </div>
</div>

<!-- CHAT -->
<div id="s-chat" class="screen">
  <div class="chat">
    <div class="coins">🪙 <span id="coins">80</span></div>
    <div class="chat-head">
      <div class="info">
        <div class="avatar" id="pav">⚡</div>
        <div style="min-width:0;flex:1">
          <div class="name" id="pname">Хайж байна...</div>
          <div class="sub" id="psub"><span class="dot"></span>ХАЙЛТ</div>
        </div>
      </div>
      <button class="sbtn" id="distBtn" style="width:auto;padding:8px 14px;border-radius:14px;font-size:11px;font-weight:700;font-family:var(--font-mono)">📍 --</button>
    </div>
    <div class="sidebar">
      <button class="sbtn" onclick="openGames()" title="Тоглоом">🎮</button>
      <button class="sbtn" onclick="blindStart()" title="Blind Date">💘</button>
      <button class="sbtn" onclick="startCall()" title="Видео">📹</button>
      <button class="sbtn" onclick="openHist()" title="Түүх">📜</button>
      <button class="sbtn" onclick="openStoryModal()" title="Story & Пост">📸</button>
      <button class="sbtn" onclick="openMusic()" title="Хөгжим">🎵</button>
      <button class="sbtn" onclick="nextP()" title="Дараах">🔄</button>
      <button class="sbtn" onclick="reportP()" title="Мэдэгдэх" style="color:#fca5a5">⚠️</button>
      <button class="sbtn" onclick="blockP()" title="Блоклох" style="color:#fca5a5">🚫</button>
    </div>
    <div class="timer" id="timer"></div>
    <div class="msgs" id="msgs"></div>
    <div class="typing" id="typing"></div>
    <div class="chat-foot">
      <div class="inputs">
        <input type="file" id="file" accept="image/*" style="display:none" onchange="sendImg(event)">
        <button class="icon-btn" onclick="document.getElementById('file').click()">📎</button>
        <button class="icon-btn" id="recBtn" onclick="toggleRec()">🎤</button>
        <button class="icon-btn" onclick="toggleStickers()">😀</button>
        <input type="text" id="msg" placeholder="Мессеж бичих..." onkeydown="if(event.key==='Enter')send()" oninput="onTyping()">
        <button class="send-btn" onclick="send()">➤</button>
      </div>
    </div>
    <div class="stickers" id="stickers"><div class="stickers-grid" id="stickerGrid"></div></div>
  </div>
</div>

<!-- HISTORY -->
<div class="hist" id="hist">
  <div class="hist-head">
    <div>📜 Чат түүх</div>
    <button class="sbtn" onclick="closeHist()" style="width:34px;height:34px;font-size:14px">✗</button>
  </div>
  <div class="hist-body" id="histBody"></div>
  <div style="padding:14px;border-top:1px solid var(--border)">
    <button class="btn dark" onclick="clearHist()">Бүх түүхийг устгах</button>
  </div>
</div>

<!-- CALL -->
<div class="call" id="call">
  <div class="call-video">
    <video id="remoteV" autoplay playsinline></video>
    <video id="localV" autoplay playsinline muted></video>
    <div class="call-info">
      <div id="callName">Холбогдож байна...</div>
      <div class="call-timer" id="callTimer">00:00</div>
    </div>
  </div>
  <div class="call-ctrl">
    <button class="cbtn mute" id="muteBtn" onclick="toggleMute()">🎤</button>
    <button class="cbtn end" onclick="endCall()">📞</button>
    <button class="cbtn" id="camBtn" onclick="toggleCam()">📹</button>
  </div>
</div>

<!-- GAMES -->
<div class="modal" id="gamesModal">
  <div class="mbox" style="max-width:520px">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:16px">
      <div style="font-size:20px;font-weight:900;font-family:var(--font-head)">🎮 Тоглоом</div>
      <button class="sbtn" onclick="closeGames()" style="width:34px;height:34px;font-size:14px">✗</button>
    </div>
    <p class="text-muted" style="margin-bottom:12px;font-size:12px">Тоглоом бүр зоос зарцуулна.</p>
    <div class="games-grid">
      <div class="game-card" onclick="startGame('chess')"><span class="gi">♟️</span><span class="gn">Шатар</span><span class="gc">10</span></div>
      <div class="game-card" onclick="startGame('checkers')"><span class="gi">⚫</span><span class="gn">Даам</span><span class="gc">5</span></div>
      <div class="game-card" onclick="startGame('tictactoe')"><span class="gi">❌</span><span class="gn">X-O</span><span class="gc">3</span></div>
      <div class="game-card" onclick="startGame('truth')"><span class="gi">💬</span><span class="gn">Үнэн/Зориг</span><span class="gc">5</span></div>
      <div class="game-card" onclick="startGame('wyr')"><span class="gi">🤔</span><span class="gn">Аль нь дээр?</span><span class="gc">3</span></div>
      <div class="game-card" onclick="startGame('riddle')"><span class="gi">🧩</span><span class="gn">Оньсого</span><span class="gc">4</span></div>
      <div class="game-card big mafia" onclick="startGame('mafia')"><span class="gi">🕵️</span><span class="gn">АЛУУРЧИН ХЭН БЭ?</span><span class="gc">10</span></div>
      <div class="game-card big dexter" onclick="startGame('dexter')"><span class="gi">🔪</span><span class="gn">DEXTER MODE</span><span class="gc">15</span></div>
    </div>
  </div>
</div>

<!-- PAY -->
<div class="modal" id="payModal">
  <div class="mbox" style="max-width:400px; text-align:left;">
    <div style="text-align:center; margin-bottom:15px;">
      <div style="font-size:52px;margin-bottom:12px;animation:coinSpin 2s linear infinite;display:inline-block">🪙</div>
      <h2 style="margin:0; font-family:var(--font-head)">Зоос дууссан</h2>
      <p class="text-muted" style="font-size:12px; margin-top:5px;">Үргэлжлүүлэхийн тулд 25,000₮ шилжүүлж 100 зоос авна уу.</p>
    </div>
    <div style="background:rgba(0,0,0,.4); border-radius:12px; padding:16px; margin-bottom:12px; font-family:var(--font-body);">
      <div style="margin-bottom:10px">
        <div style="font-size:10px; color:var(--muted); letter-spacing:1px;">БАНК</div>
        <div style="font-weight:700; font-size:15px">Хаан банк</div>
      </div>
      <div style="margin-bottom:10px">
        <div style="font-size:10px; color:var(--muted); letter-spacing:1px;">ДАНСНЫ ДУГААР</div>
        <div style="font-weight:700; font-size:16px">5403609611</div>
      </div>
      <div style="margin-bottom:10px">
        <div style="font-size:10px; color:var(--muted); letter-spacing:1px;">ХҮЛЭЭН АВАГЧ</div>
        <div style="font-weight:700; font-size:15px" id="payName">Анударь Дарьсүрэн</div>
      </div>
      <div style="margin-bottom:10px">
        <div style="font-size:10px; color:var(--muted); letter-spacing:1px;">ДҮН</div>
        <div style="font-weight:700; font-size:16px; color:var(--accent)">25,000₮</div>
      </div>
      <div>
        <div style="font-size:10px; color:var(--muted); letter-spacing:1px;">ГҮЙЛГЭЭНИЙ УТГА (Автомат)</div>
        <div style="font-family:var(--font-mono); font-size:13px; font-weight:700; color:var(--text); margin-top:4px" id="payRef">coin-...</div>
      </div>
    </div>
    <button class="btn" style="background:#eab308; color:#000; font-weight:900; padding:16px;" onclick="payViaBankApp()">
      💳 Хаан банкны апп-аар төлөх
    </button>
    <div style="text-align:center; font-size:10px; color:var(--muted); margin-top:12px; margin-bottom:8px;">
      Товч дээр дарахад мэдээлэл хуулагдаж, банкны апп нээгдэнэ.
    </div>
    <button class="btn dark" onclick="closePay()">Болих</button>
  </div>
</div>

<!-- STORY MODAL -->
<div class="modal" id="storyModal">
  <div class="mbox" style="max-width:520px">
    <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:16px">
      <div style="font-size:20px;font-weight:900;font-family:var(--font-head)">📸 Story & Пост</div>
      <button class="sbtn" onclick="closeStoryModal()" style="width:34px;height:34px;font-size:14px">✗</button>
    </div>
    <div style="display:flex;gap:10px;margin-bottom:16px">
      <button class="btn" style="flex:1" onclick="uploadStory()">📷 Story оруулах</button>
      <button class="btn dark" style="flex:1" onclick="uploadPost()">🖼️ Пост оруулах</button>
    </div>
    <div id="storyContent" style="max-height:300px;overflow-y:auto"></div>
  </div>
</div>

<!-- MUSIC FULL SCREEN -->
<div class="music-modal" id="musicModal">
  <div class="music-head">
    <button onclick="closeMusicModal()" style="background:rgba(0,0,0,.5);border:none;color:#fff;width:40px;height:40px;border-radius:50%;font-size:18px;cursor:pointer">←</button>
    <h2>🎵 Хөгжим</h2>
  </div>
  <div class="music-body">
    <div class="music-search">
      <input type="text" id="searchInput" placeholder="Дууны нэр бичих..." onkeydown="if(event.key==='Enter')searchMusic()">
      <button onclick="searchMusic()">Хайх</button>
    </div>
    <div class="music-section-title"><span>Хайлтын үр дүн</span></div>
    <div class="song-list" id="searchResults"><div class="empty-msg">Дуу хайх...</div></div>
    <div class="music-section-title"><span>Миний жагсаалт</span><span style="font-size:12px;color:#b3b3b3" id="songCount">0 дуу</span></div>
    <div class="song-list" id="songList"><div class="empty-msg">Жагсаалт хоосон байна. Хайлтаас нэмнэ үү.</div></div>
  </div>
</div>

<!-- SPOTIFY PLAYER -->
<div class="spotify-player" id="spotifyPlayer">
  <div class="sp-info">
    <div class="sp-cover" id="spCover">🎵</div>
    <div class="sp-text">
      <div class="sp-title" id="spTitle">Дуу сонгоно уу</div>
      <div class="sp-artist" id="spArtist">-</div>
    </div>
    <button class="sbtn" onclick="closePlayer()" style="background:none;border:none;color:#b3b3b3;font-size:14px">✕</button>
  </div>
  <div class="sp-controls">
    <button class="sp-btn" onclick="prevSong()">⏮</button>
    <button class="sp-btn play" id="spPlayBtn" onclick="togglePlayAudio()">▶</button>
    <button class="sp-btn" onclick="nextSong()">⏭</button>
  </div>
</div>

<!-- YOUTUBE IFRAME HOLDER -->
<div id="ytHolder" style="position:fixed;bottom:-9999px;left:-9999px;width:1px;height:1px;overflow:hidden;"></div>

<div class="toast" id="toast"><span class="t-icon">✨</span><span class="t-msg"></span></div>

<script>
// ============ STATE ============
let WS = null, ME = { pid: localStorage.getItem('nexus_pid') || 'u_' + Math.random().toString(36).slice(2, 10) };
localStorage.setItem('nexus_pid', ME.pid);
let PARTNER = null, COINS = parseInt(localStorage.getItem('nexus_coins') || '80');
document.getElementById('coins').textContent = COINS;

// ============ THEMES ============
const THEMES = {
  black_cherry: { name:'Black Cherry', c1:'#2A0C1B', c2:'#BE2C55', c3:'#FFE0EB', text:'#FFE0EB', accent:'#BE2C55', accentText:'#FFE0EB' },
  vault_gold: { name:'Vault Gold', c1:'#111111', c2:'#C8A96E', c3:'#8B7355', text:'#F5F0E8', accent:'#C8A96E', accentText:'#111111' },
  crimson: { name:'Crimson', c1:'#DC143C', c2:'#F2EFE7', c3:'#8B0A1F', text:'#F2EFE7', accent:'#DC143C', accentText:'#F2EFE7' },
  abyss: { name:'Abyss Frost', c1:'#0A0F1E', c2:'#E4F0F6', c3:'#4A6B8A', text:'#E4F0F6', accent:'#7FB0D0', accentText:'#0A0F1E' },
  ember: { name:'Midnight Ember', c1:'#0D1117', c2:'#FF6B35', c3:'#B8480A', text:'#FFE8D0', accent:'#FF6B35', accentText:'#0D1117' },
  noir_rose: { name:'Noir Rose', c1:'#1A0A0A', c2:'#E8729A', c3:'#A03060', text:'#FFE0EC', accent:'#E8729A', accentText:'#1A0A0A' },
  persian: { name:'Persian Plum', c1:'#701C1C', c2:'#F0EAD6', c3:'#A03030', text:'#F0EAD6', accent:'#F0EAD6', accentText:'#701C1C' },
  kiwi: { name:'Night Kiwi', c1:'#222222', c2:'#89E900', c3:'#4A7A00', text:'#E8FFB0', accent:'#89E900', accentText:'#222222' },
  sand: { name:'Sand Cyprus', c1:'#F0EDE5', c2:'#004643', c3:'#006B66', text:'#004643', accent:'#004643', accentText:'#F0EDE5' },
  imperial: { name:'Imperial', c1:'#FB3640', c2:'#000F08', c3:'#8B1A20', text:'#FB3640', accent:'#FB3640', accentText:'#000F08' },
  perfect_rose: { name:'Perfect Rose', c1:'#BE2C55', c2:'#2A0C1B', c3:'#FFE0EB', text:'#FFE0EB', accent:'#FFE0EB', accentText:'#BE2C55' },
  carousel: { name:'Carousel Pink', c1:'#FFE0EB', c2:'#BE2C55', c3:'#2A0C1B', text:'#2A0C1B', accent:'#BE2C55', accentText:'#FFE0EB' },
  orange_grove: { name:'Orange Grove', c1:'#E88C2B', c2:'#4E0401', c3:'#FEFBF3', text:'#4E0401', accent:'#4E0401', accentText:'#FEFBF3' },
  maroon: { name:'Dark Maroon', c1:'#4E0401', c2:'#E88C2B', c3:'#FEFBF3', text:'#FEFBF3', accent:'#E88C2B', accentText:'#4E0401' },
  orange_pop: { name:'Orange Pop', c1:'#FC7D14', c2:'#012F25', c3:'#FAF2A0', text:'#FAF2A0', accent:'#FC7D14', accentText:'#012F25' },
  pastel_orange: { name:'Pastel Orange', c1:'#FFBD65', c2:'#02A0A0', c3:'#071317', text:'#071317', accent:'#02A0A0', accentText:'#FFBD65' },
  summer: { name:'Summer Orange', c1:'#F59E71', c2:'#002B4C', c3:'#C0EBFF', text:'#002B4C', accent:'#002B4C', accentText:'#F59E71' },
  fluorescent: { name:'Fluorescent', c1:'#50E8F4', c2:'#001619', c3:'#C7F8FE', text:'#001619', accent:'#001619', accentText:'#50E8F4' },
  aquatic: { name:'Aquatic Frost', c1:'#58D4F9', c2:'#0C1433', c3:'#C7F8FE', text:'#0C1433', accent:'#0C1433', accentText:'#58D4F9' },
  liberty: { name:'Liberty Blue', c1:'#0C1433', c2:'#36D2FF', c3:'#58D4F9', text:'#C7F8FE', accent:'#36D2FF', accentText:'#0C1433' },
  dark_ocean: { name:'Dark Ocean', c1:'#002B4C', c2:'#F59E71', c3:'#C0EBFF', text:'#C0EBFF', accent:'#F59E71', accentText:'#002B4C' },
  ice: { name:'Ice Effect', c1:'#C0EBFF', c2:'#002B4C', c3:'#F59E71', text:'#002B4C', accent:'#F59E71', accentText:'#C0EBFF' },
  candy_blue: { name:'Candy Blue', c1:'#B2D5E5', c2:'#36255C', c3:'#020202', text:'#020202', accent:'#36255C', accentText:'#B2D5E5' },
  midnight: { name:'Midnight Edit', c1:'#071317', c2:'#FFBD65', c3:'#02A0A0', text:'#C0EBFF', accent:'#FFBD65', accentText:'#071317' },
  pitch: { name:'Pitch Forest', c1:'#012F25', c2:'#FC7D14', c3:'#FAF2A0', text:'#FAF2A0', accent:'#FC7D14', accentText:'#012F25' },
  yippie: { name:'Yippie Yellow', c1:'#FAF2A0', c2:'#012F25', c3:'#FC7D14', text:'#012F25', accent:'#FC7D14', accentText:'#FAF2A0' },
  turquoise: { name:'Turquoise', c1:'#40E0D0', c2:'#001F3F', c3:'#F0F8FF', text:'#001F3F', accent:'#001F3F', accentText:'#40E0D0' },
  gold_black: { name:'Gold Black', c1:'#FFD700', c2:'#000000', c3:'#1A1A1A', text:'#FFD700', accent:'#FFD700', accentText:'#000000' },
  neon_pink: { name:'Neon Pink', c1:'#FF1493', c2:'#000000', c3:'#1A0010', text:'#FF69B4', accent:'#FF1493', accentText:'#000000' },
  cyberpunk: { name:'Cyberpunk', c1:'#00F0FF', c2:'#0D0221', c3:'#FF00AA', text:'#00F0FF', accent:'#FF00AA', accentText:'#0D0221' },
  matrix: { name:'Matrix', c1:'#00FF00', c2:'#000000', c3:'#003300', text:'#00FF00', accent:'#00FF00', accentText:'#000000' },
  sunset: { name:'Sunset', c1:'#FF6B35', c2:'#F7931E', c3:'#FFD700', text:'#1A0A00', accent:'#FF6B35', accentText:'#FFD700' },
  lavender: { name:'Lavender', c1:'#B57EDC', c2:'#E6E6FA', c3:'#4B0082', text:'#4B0082', accent:'#B57EDC', accentText:'#E6E6FA' },
  forest: { name:'Forest', c1:'#228B22', c2:'#0B3D0B', c3:'#90EE90', text:'#90EE90', accent:'#228B22', accentText:'#0B3D0B' },
  blood: { name:'Blood Red', c1:'#8B0000', c2:'#1A0000', c3:'#FF0000', text:'#FF6666', accent:'#FF0000', accentText:'#1A0000' },
  ocean: { name:'Deep Ocean', c1:'#006994', c2:'#000B18', c3:'#00BFFF', text:'#00BFFF', accent:'#006994', accentText:'#000B18' },
  royal: { name:'Royal Purple', c1:'#7851A9', c2:'#2E0854', c3:'#FFD700', text:'#FFD700', accent:'#7851A9', accentText:'#2E0854' },
  neon_city: { name:'Neon City', c1:'#FF00FF', c2:'#000000', c3:'#00FFFF', text:'#FF00FF', accent:'#00FFFF', accentText:'#000000' },
  copper: { name:'Copper', c1:'#B87333', c2:'#1A0A00', c3:'#FFDAB9', text:'#FFDAB9', accent:'#B87333', accentText:'#1A0A00' },
};

function hexToRgb(hex) {
  hex = hex.replace('#','');
  if (hex.length === 3) hex = hex.split('').map(c => c+c).join('');
  const n = parseInt(hex,16);
  return ((n>>16)&255) + ',' + ((n>>8)&255) + ',' + (n&255);
}

function applyTheme(key) {
  const t = THEMES[key]; if (!t) return;
  const r = document.documentElement.style;
  r.setProperty('--bg', t.c1);
  r.setProperty('--card', 'rgba(' + hexToRgb(t.c1) + ',.85)');
  r.setProperty('--text', t.text);
  r.setProperty('--muted', 'rgba(' + hexToRgb(t.text) + ',.55)');
  r.setProperty('--muted2', 'rgba(' + hexToRgb(t.text) + ',.7)');
  r.setProperty('--border', 'rgba(' + hexToRgb(t.text) + ',.12)');
  r.setProperty('--accent', t.accent);
  r.setProperty('--accent2', t.c2);
  r.setProperty('--accent-text', t.accentText);
  r.setProperty('--t1', 'rgba(' + hexToRgb(t.accent) + ',.35)');
  r.setProperty('--t2', 'rgba(' + hexToRgb(t.c1) + ',.3)');
  document.querySelector('meta[name=theme-color]').content = t.c1;
  document.querySelectorAll('.theme-item').forEach(x => x.classList.toggle('sel', x.dataset.theme === key));
  localStorage.setItem('nexus_theme', key);
}

const themesEl = document.getElementById('themes');
Object.entries(THEMES).forEach(([k,t]) => {
  const d = document.createElement('div');
  d.className = 'theme-item';
  d.dataset.theme = k;
  d.innerHTML = `<div class="swatches"><div class="s-a" style="background:${t.c1}"></div><div class="s-b" style="background:${t.c2}"></div><div class="s-c" style="background:${t.c3}"></div></div><div class="theme-name">${t.name}</div><div class="theme-check">✓</div>`;
  d.onclick = () => applyTheme(k);
  themesEl.appendChild(d);
});
applyTheme(localStorage.getItem('nexus_theme') || 'black_cherry');

// ============ PROFILE ============
const ZODIAC = ['🐏','🐂','👯','🦀','🦁','👰','⚖️','🦂','🏹','🐐','🏺','🐟'];
const INTERESTS = ['Хөгжим','Кино','Тоглоом','Спорт','Аялал','Хоол','Урлаг','Ном','Технологи','Бүжиг','Фитнес','Амьтан','Байгаль','Зураг'];
let selectedGender = '', isLGBTQ = false, selectedInterests = [], selectedZodiac = '';

const zg = document.getElementById('zg');
ZODIAC.forEach(z => {
  const b = document.createElement('button');
  b.textContent = z;
  b.onclick = () => {
    document.querySelectorAll('#zg button').forEach(x => x.classList.remove('sel'));
    b.classList.add('sel'); selectedZodiac = z;
  };
  zg.appendChild(b);
});

const chipsEl = document.getElementById('chips');
INTERESTS.forEach(i => {
  const c = document.createElement('div');
  c.className = 'chip'; c.textContent = i;
  c.onclick = () => {
    if (c.classList.contains('sel')) { c.classList.remove('sel'); selectedInterests = selectedInterests.filter(x => x !== i); }
    else { if (selectedInterests.length >= 5) return; c.classList.add('sel'); selectedInterests.push(i); }
  };
  chipsEl.appendChild(c);
});

function pick(g, el) { selectedGender = g; document.querySelectorAll('.gender-row .g-btn').forEach(b => b.classList.remove('sel')); el.classList.add('sel'); }
function toggleLgbtq() { isLGBTQ = !isLGBTQ; document.getElementById('lgbtqBtn').classList.toggle('sel', isLGBTQ); }

document.getElementById('av').onchange = (e) => {
  const f = e.target.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = ev => { document.getElementById('avEl').innerHTML = `<img src="${ev.target.result}" style="width:100%;height:100%;object-fit:cover;border-radius:50%">`; window._avatar = ev.target.result; };
  r.readAsDataURL(f);
};
document.getElementById('agree').onchange = (e) => { document.getElementById('terms-btn').disabled = !e.target.checked; };

// ============ START ============
function start() {
  ME.nick = document.getElementById('nick').value.trim() || 'Нууцлаг Т';
  ME.age = parseInt(document.getElementById('age').value) || 19;
  ME.gender = selectedGender; ME.lgbtq = isLGBTQ;
  ME.interests = selectedInterests; ME.zodiac = selectedZodiac;
  ME.radius = parseInt(document.getElementById('radius').value) || 1000;
  ME.avatar = window._avatar || '';
  if (navigator.geolocation) {
    navigator.geolocation.getCurrentPosition(
      p => { ME.lat = p.coords.latitude; ME.lng = p.coords.longitude; connectWS(); },
      () => connectWS()
    );
  } else connectWS();
  go('s-chat'); addSys('🔍 Хайж байна...');
}

function connectWS() {
  const proto = location.protocol === 'https:' ? 'wss' : 'ws';
  WS = new WebSocket(`${proto}://${location.host}/ws/${ME.pid}`);
  WS.onopen = () => WS.send(JSON.stringify({ type:'join', profile:ME }));
  WS.onmessage = e => handleWs(JSON.parse(e.data));
  WS.onclose = () => setTimeout(connectWS, 2000);
}

function handleWs(m) {
  switch(m.type) {
    case 'waiting':
      document.getElementById('pname').textContent = 'Хайж байна...';
      document.getElementById('psub').innerHTML = '<span class="dot"></span>ХАЙЛТ · ' + (m.count || 1) + ' онлайн';
      break;
    case 'matched':
      PARTNER = m.partner;
      document.getElementById('pname').textContent = PARTNER.nick || 'Хэрэглэгч';
      document.getElementById('pav').innerHTML = PARTNER.avatar ? `<img src="${PARTNER.avatar}">` : '⚡';
      document.getElementById('psub').innerHTML = '<span class="dot"></span>ХОЛБОГДСОН';
      document.getElementById('distBtn').textContent = '📍 ' + (m.distance != null ? m.distance + ' км' : 'ойролцоо');
      if (m.shared && m.shared.length) addSys('🎯 Нийтлэг сонирхол: ' + m.shared.map(s => `<span class="tag-shared">${s}</span>`).join(''));
      addSys('✨ Холбогдлоо! Сайн уу гэж хэлээрэй.');
      playSound('match'); vibrate([30,50,30]); fireConfetti(40);
      break;
    case 'msg': addMsg(m.text, 'p'); playSound('msg'); vibrate(15); break;
    case 'img': addImg(m.data, 'p'); playSound('msg'); break;
    case 'voice': addVoice(m.data, m.dur, 'p'); playSound('msg'); break;
    case 'sticker': addSticker(m.emoji, 'p'); playSound('msg'); break;
    case 'typing':
      if (m.on) {
        document.getElementById('typing').innerHTML = '<span class="typing-dots"><span></span><span></span><span></span></span> бичиж байна...';
        clearTimeout(window._typingT);
        window._typingT = setTimeout(() => document.getElementById('typing').innerHTML = '', 3000);
      } else document.getElementById('typing').innerHTML = '';
      break;
    case 'left':
      addSys('👋 Холбогдол тасарлаа.');
      document.getElementById('pname').textContent = 'Хайж байна...';
      document.getElementById('psub').innerHTML = '<span class="dot"></span>ХАЙЛТ';
      PARTNER = null;
      break;
    case 'blind-start': startBlindTimer(m.sec); addSys('💘 Blind Date эхэллээ! ' + m.sec + ' секунд'); break;
    case 'game': handleGameMsg(m); break;
    case 'call-offer': if (confirm('📹 Видео дуудлага ирлээ. Хүлээн авах уу?')) startCall(m.sdp); break;
    case 'call-answer': if (peer) peer.signal(m.sdp); break;
    case 'call-ice': if (peer) peer.signal(m.candidate); break;
    case 'call-end': endCall(); break;
    case 'call-reject': endCall(); showToast('Дуудлага татгалзсан', '📵'); break;
    case 'reported': addSys('⚠️ Таныг репортлосон.'); break;
  }
}

function addMsg(text, cls = 'u') { const d = document.createElement('div'); d.className = 'msg ' + cls; d.textContent = text; document.getElementById('msgs').appendChild(d); document.getElementById('msgs').scrollTop = document.getElementById('msgs').scrollHeight; }
function addImg(data, cls = 'u') { const d = document.createElement('div'); d.className = 'msg ' + cls; d.innerHTML = `<img src="${data}">`; document.getElementById('msgs').appendChild(d); document.getElementById('msgs').scrollTop = document.getElementById('msgs').scrollHeight; }
function addVoice(data, dur, cls = 'u') { const d = document.createElement('div'); d.className = 'msg ' + cls; d.innerHTML = `<span class="lbl">🎤 ${dur}с</span><audio controls src="${data}"></audio>`; document.getElementById('msgs').appendChild(d); document.getElementById('msgs').scrollTop = document.getElementById('msgs').scrollHeight; }
function addSticker(emoji, cls = 'u') { const d = document.createElement('div'); d.className = 'msg ' + cls; d.innerHTML = `<span class="sticker">${emoji}</span>`; document.getElementById('msgs').appendChild(d); document.getElementById('msgs').scrollTop = document.getElementById('msgs').scrollHeight; }
function addSys(text) { const d = document.createElement('div'); d.className = 'sys'; d.innerHTML = text; document.getElementById('msgs').appendChild(d); document.getElementById('msgs').scrollTop = document.getElementById('msgs').scrollHeight; }

function send() {
  const text = document.getElementById('msg').value.trim(); if (!text) return;
  if (!WS || !PARTNER) { showToast('Хүлээн авагч байхгүй', '⚠️'); return; }
  WS.send(JSON.stringify({ type:'msg', text })); addMsg(text, 'u');
  document.getElementById('msg').value = ''; WS.send(JSON.stringify({ type:'typing', on:false })); playSound('click');
}
function sendImg(e) {
  const f = e.target.files[0]; if (!f) return;
  const r = new FileReader();
  r.onload = ev => { if (!WS || !PARTNER) return; WS.send(JSON.stringify({ type:'img', data:ev.target.result })); addImg(ev.target.result, 'u'); };
  r.readAsDataURL(f);
}
function toggleStickers() { document.getElementById('stickers').classList.toggle('on'); }
function sendSticker(emoji) { if (!WS || !PARTNER) return; WS.send(JSON.stringify({ type:'sticker', emoji })); addSticker(emoji, 'u'); document.getElementById('stickers').classList.remove('on'); }
let typingTimeout = null, lastTyping = 0;
function onTyping() {
  if (!WS || !PARTNER) return;
  const now = Date.now();
  if (now - lastTyping > 1000) { WS.send(JSON.stringify({ type:'typing', on:true })); lastTyping = now; }
  clearTimeout(typingTimeout);
  typingTimeout = setTimeout(() => WS.send(JSON.stringify({ type:'typing', on:false })), 2000);
}

let recorder = null, chunks = [];
async function toggleRec() {
  if (recorder && recorder.state === 'recording') { recorder.stop(); return; }
  try {
    const stream = await navigator.mediaDevices.getUserMedia({ audio:true });
    chunks = []; recorder = new MediaRecorder(stream);
    recorder.ondataavailable = e => chunks.push(e.data);
    recorder.onstop = () => {
      const blob = new Blob(chunks, { type:'audio/webm' });
      const r = new FileReader();
      r.onload = ev => { if (WS && PARTNER) { WS.send(JSON.stringify({ type:'voice', data:ev.target.result, dur:5 })); addVoice(ev.target.result, 5, 'u'); } };
      r.readAsDataURL(blob); stream.getTracks().forEach(t => t.stop());
      document.getElementById('recBtn').classList.remove('rec');
    };
    recorder.start(); document.getElementById('recBtn').classList.add('rec');
    setTimeout(() => { if (recorder && recorder.state === 'recording') recorder.stop(); }, 5000);
  } catch(err) { showToast('Микрофон ашиглах боломжгүй', '⚠️'); }
}

let bTimer = null;
function blindStart() {
  if (!WS || !PARTNER) { showToast('Эхлээд хүнтэй холбогдоно уу', '⚠️'); return; }
  WS.send(JSON.stringify({ type:'blind-start', sec:180 })); startBlindTimer(180);
}
function startBlindTimer(sec) {
  let left = sec; const t = document.getElementById('timer');
  t.classList.add('on'); t.classList.remove('warn'); t.textContent = '💘 ' + formatTime(left);
  clearInterval(bTimer);
  bTimer = setInterval(() => {
    left--;
    if (left <= 0) { clearInterval(bTimer); t.classList.remove('on'); addSys('💘 Blind Date дууслаа!'); return; }
    t.textContent = '💘 ' + formatTime(left); if (left <= 30) t.classList.add('warn');
  }, 1000);
}
function formatTime(s) { return String(Math.floor(s/60)).padStart(2,'0') + ':' + String(s%60).padStart(2,'0'); }

function reportP() { if (!WS || !PARTNER) return; if (confirm('Энэ хэрэглэгчийг репортлох уу?')) { WS.send(JSON.stringify({ type:'report' })); addSys('⚠️ Репорт илгээгдлээ.'); } }
function blockP() { if (!WS || !PARTNER) return; if (confirm('Энэ хэрэглэгчийг блоклох уу?')) { WS.send(JSON.stringify({ type:'block', pid:PARTNER.pid })); WS.send(JSON.stringify({ type:'next' })); } }
function nextP() { if (!WS) return; WS.send(JSON.stringify({ type:'next' })); document.getElementById('msgs').innerHTML = ''; addSys('🔄 Дараагийн хүн хайж байна...'); PARTNER = null; document.getElementById('timer').classList.remove('on'); clearInterval(bTimer); }

function openHist() {
  document.getElementById('hist').classList.add('on');
  const body = document.getElementById('histBody');
  const hist = JSON.parse(localStorage.getItem('nexus_chat_hist') || '[]');
  if (!hist.length) { body.innerHTML = '<div style="padding:20px;text-align:center;color:var(--muted);font-size:12px">Түүх байхгүй</div>'; return; }
  body.innerHTML = hist.slice(-50).reverse().map(h => `<div class="hitem"><div class="hn">${h.partner || 'Хэрэглэгч'}</div><div class="ht">${h.text ? h.text.slice(0,60) : '...'} · ${new Date(h.ts * 1000).toLocaleString()}</div></div>`).join('');
}
function closeHist() { document.getElementById('hist').classList.remove('on'); }
function clearHist() { localStorage.removeItem('nexus_chat_hist'); openHist(); showToast('Түүх устгагдлаа', '🗑️'); }

let peer = null, localStream = null, callTimer = null;
async function startCall(sdp) {
  document.getElementById('call').classList.add('on');
  document.getElementById('callName').textContent = PARTNER ? (PARTNER.nick || 'Хэрэглэгч') : 'Хэрэглэгч';
  try {
    localStream = await navigator.mediaDevices.getUserMedia({ video:true, audio:true });
    document.getElementById('localV').srcObject = localStream;
    peer = new RTCPeerConnection({ iceServers:[{ urls:'stun:stun.l.google.com:19302' }] });
    localStream.getTracks().forEach(t => peer.addTrack(t, localStream));
    peer.onicecandidate = e => { if (e.candidate) WS.send(JSON.stringify({ type:'call-ice', candidate:e.candidate })); };
    peer.ontrack = e => { document.getElementById('remoteV').srcObject = e.streams[0]; };
    if (sdp) { await peer.setRemoteDescription(new RTCSessionDescription(sdp)); const answer = await peer.createAnswer(); await peer.setLocalDescription(answer); WS.send(JSON.stringify({ type:'call-answer', sdp:answer })); }
    else { const offer = await peer.createOffer(); await peer.setLocalDescription(offer); WS.send(JSON.stringify({ type:'call-offer', sdp:offer })); }
    let s = 0; clearInterval(callTimer);
    callTimer = setInterval(() => { s++; document.getElementById('callTimer').textContent = formatTime(s); }, 1000);
  } catch(err) { showToast('Камер/микрофон ашиглах боломжгүй', '⚠️'); endCall(); }
}
function endCall() { document.getElementById('call').classList.remove('on'); clearInterval(callTimer); if (peer) { peer.close(); peer = null; } if (localStream) { localStream.getTracks().forEach(t => t.stop()); localStream = null; } if (WS) WS.send(JSON.stringify({ type:'call-end' })); }
function toggleMute() { if (!localStream) return; const t = localStream.getAudioTracks()[0]; if (t) { t.enabled = !t.enabled; document.getElementById('muteBtn').classList.toggle('mute', !t.enabled); } }
function toggleCam() { if (!localStream) return; const t = localStream.getVideoTracks()[0]; if (t) { t.enabled = !t.enabled; document.getElementById('camBtn').style.opacity = t.enabled ? '1' : '0.5'; } }

function openGames() { document.getElementById('gamesModal').classList.add('on'); }
function closeGames() { document.getElementById('gamesModal').classList.remove('on'); }
function startGame(game) {
  const cost = { chess:10, checkers:5, tictactoe:3, truth:5, wyr:3, riddle:4, mafia:10, dexter:15 }[game] || 5;
  if (COINS < cost) { closeGames(); openPay(); return; }
  COINS -= cost; localStorage.setItem('nexus_coins', COINS); document.getElementById('coins').textContent = COINS; closeGames();
  if (game === 'tictactoe') startTTT();
  else if (game === 'truth') { const truths = ['Хамгийн ичмээр зүйл юу вэ?','Хэзээ нэгэнт хийсэн хамгийн том алдаа?','Хамгийн сүүлд хэзээ уйлсан бэ?']; addSys('💬 Үнэн: ' + truths[Math.floor(Math.random()*truths.length)]); }
  else if (game === 'wyr') addSys('🤔 Аль нь дээр: Мөнгөтэй эсвэл хайртай байх уу?');
  else if (game === 'riddle') addSys('🧩 Оньсого: Хэдий чинээ их авна, төдий чинээ томорно. Юу вэ?');
  else if (game === 'mafia' || game === 'dexter') { addSys('🕵️ ' + game + ' эхэллээ! Үүрэг оноож байна...'); WS.send(JSON.stringify({ type:'game', game, move:{ action:'assign_role' } })); }
  else addSys('♟️ ' + game + ' тоглоом эхэллээ! (дэмо)');
}

let tttBoard = Array(9).fill(''), tttMyTurn = true;
function startTTT() { tttBoard = Array(9).fill(''); tttMyTurn = true; document.getElementById('msgs').innerHTML = ''; addSys('❌ X-O тоглоом эхэллээ! Таны ээлж.'); renderTTT(); }
function renderTTT() {
  const wrap = document.createElement('div'); wrap.className = 'board ttt'; wrap.style.margin = '16px auto';
  tttBoard.forEach((v,i) => {
    const c = document.createElement('div'); c.className = 'cell empty'; c.textContent = v;
    c.onclick = () => { if (!tttMyTurn || v) return; tttBoard[i] = '❌'; tttMyTurn = false; WS.send(JSON.stringify({ type:'game', game:'tictactoe', move:{ index:i, symbol:'❌' } })); renderTTT(); checkTTT(); };
    wrap.appendChild(c);
  });
  const msgs = document.getElementById('msgs'); const old = msgs.querySelector('.board.ttt'); if (old) old.remove(); msgs.appendChild(wrap);
}
function checkTTT() {
  const win = [[0,1,2],[3,4,5],[6,7,8],[0,3,6],[1,4,7],[2,5,8],[0,4,8],[2,4,6]];
  for (const [a,b,c] of win) { if (tttBoard[a] && tttBoard[a] === tttBoard[b] && tttBoard[a] === tttBoard[c]) { addSys(`🏆 ${tttBoard[a]} хожлоо!`); fireConfetti(30); playSound('win'); return; } }
  if (tttBoard.every(v => v)) addSys('🤝 Тэнцлээ!');
}
function handleGameMsg(m) {
  if (m.game === 'tictactoe' && m.move) { tttBoard[m.move.index] = m.move.symbol; tttMyTurn = true; renderTTT(); checkTTT(); }
  else if ((m.game === 'mafia' || m.game === 'dexter') && m.move) { if (m.move.action === 'assign_role') { addSys(`Таны үүрэг: ${m.move.role === 'killer' ? '🔪 Алуурчин' : '🔍 Detective'}`); } }
}

function openPay() { document.getElementById('payModal').classList.add('on'); document.getElementById('payRef').textContent = "coin-" + (ME.pid || 'guest'); }
function closePay() { document.getElementById('payModal').classList.remove('on'); }
function payViaBankApp() {
  const account = "5403609611"; const name = "Анударь Дарьсүрэн"; const amount = "25000"; const memo = "coin-" + (ME.pid || 'guest');
  const textToCopy = `Данс: ${account}\nНэр: ${name}\nДүн: ${amount}\nУтга: ${memo}`;
  navigator.clipboard.writeText(textToCopy).then(() => showToast('Гүйлгээний мэдээлэл хуулагдлаа!', '📋')).catch(() => {});
  const ua = navigator.userAgent || navigator.vendor || window.opera;
  if (/android/i.test(ua)) window.location.href = "intent://transfer#Intent;scheme=khanbank;package=mn.khanbank.mobile;end";
  else if (/iPad|iPhone|iPod/.test(ua)) window.location.href = "khanbank://";
  else showToast('Утаснаасаа нээнэ үү. Мэдээлэл хуулагдсан.', '📱');
  setTimeout(() => { document.getElementById('payModal').classList.remove('on'); showToast('Гүйлгээний хүсэлт илгээгдлээ. Админ шалгаж, зоос нэмнэ.', '⏳'); }, 2000);
}

function openStoryModal() { document.getElementById('storyModal').classList.add('on'); renderStoryContent(); }
function closeStoryModal() { document.getElementById('storyModal').classList.remove('on'); }
async function uploadStory() {
  const input = document.createElement('input'); input.type = 'file'; input.accept = 'image/*';
  input.onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const r = new FileReader();
    r.onload = async ev => { await fetch('/api/story', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ image:ev.target.result }) }); showToast('Story нэмэгдлээ', '📸'); renderStoryContent(); };
    r.readAsDataURL(f);
  }; input.click();
}
async function uploadPost() {
  const input = document.createElement('input'); input.type = 'file'; input.accept = 'image/*';
  input.onchange = async e => {
    const f = e.target.files[0]; if (!f) return;
    const caption = prompt('Тайлбар бичих:') || '';
    const r = new FileReader();
    r.onload = async ev => { await fetch('/api/post', { method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({ image:ev.target.result, caption }) }); showToast('Пост нэмэгдлээ', '🖼️'); renderStoryContent(); };
    r.readAsDataURL(f);
  }; input.click();
}
async function renderStoryContent() {
  const el = document.getElementById('storyContent');
  const stories = (await (await fetch('/api/stories')).json()).stories || [];
  const posts = (await (await fetch('/api/posts')).json()).posts || [];
  el.innerHTML = '';
  stories.forEach(s => { const d = document.createElement('div'); d.style.cssText = 'display:inline-block;width:70px;height:70px;margin:4px;border-radius:50%;overflow:hidden;border:2px solid var(--accent)'; d.innerHTML = `<img src="${s.image}" style="width:100%;height:100%;object-fit:cover">`; el.appendChild(d); });
  posts.forEach(p => { const d = document.createElement('div'); d.className = 'post'; d.innerHTML = `<img src="${p.image}" style="width:100%;max-height:200px;object-fit:cover;border-radius:8px"><div class="p-caption" style="padding:8px">${p.caption || ''}</div><div class="p-meta" style="font-size:11px;color:var(--muted);padding:0 8px 8px">❤️ ${p.likes}</div>`; el.appendChild(d); });
}

// ============ SPOTIFY MUSIC ============
let YT_PLAYER = null;
let YT_READY = false;
let MY_PLAYLIST = JSON.parse(localStorage.getItem('nexus_playlist') || '[]');
let CURRENT_SONG_IDX = -1;
let IS_PLAYING = false;

const tag = document.createElement('script');
tag.src = "https://www.youtube.com/iframe_api";
document.head.appendChild(tag);

window.onYouTubeIframeAPIReady = function() {
  YT_PLAYER = new YT.Player('ytHolder', {
    height: '1', width: '1',
    playerVars: { 'autoplay': 0, 'controls': 0, 'disablekb': 1 },
    events: { 'onReady': () => { YT_READY = true; }, 'onStateChange': onPlayerStateChange }
  });
};

function onPlayerStateChange(event) {
  if (event.data === YT.PlayerState.PLAYING) { IS_PLAYING = true; document.getElementById('spPlayBtn').textContent = '⏸'; }
  else if (event.data === YT.PlayerState.PAUSED) { IS_PLAYING = false; document.getElementById('spPlayBtn').textContent = '▶'; }
  else if (event.data === YT.PlayerState.ENDED) { nextSong(); }
}

function openMusic() { document.getElementById('musicModal').classList.add('on'); renderPlaylist(); }
function closeMusicModal() { document.getElementById('musicModal').classList.remove('on'); }

async function searchMusic() {
  const q = document.getElementById('searchInput').value.trim(); if (!q) return;
  const resultsEl = document.getElementById('searchResults'); resultsEl.innerHTML = '<div class="empty-msg">Хайж байна...</div>';
  try {
    const res = await fetch(`/api/search_music?q=${encodeURIComponent(q)}`);
    const data = await res.json();
    const results = data.results || [];
    if (results.length === 0) { resultsEl.innerHTML = '<div class="empty-msg">Илэрц олдсонгүй. Өөр үгээр хайна уу.</div>'; return; }
    resultsEl.innerHTML = '';
    results.forEach(r => {
      const div = document.createElement('div'); div.className = 'song-item';
      div.innerHTML = `<img src="${r.thumb}" style="width:48px;height:48px;border-radius:6px;object-fit:cover"><div class="song-info"><div class="song-title">${r.title}</div><div class="song-artist">${r.artist}</div></div><button class="song-del" style="opacity:1">➕</button>`;
      div.onclick = () => addToPlaylist(r.id, r.title, r.artist);
      resultsEl.appendChild(div);
    });
  } catch (e) { resultsEl.innerHTML = '<div class="empty-msg">Алдаа гарлаа. Дахин оролдоно уу.</div>'; }
}

function addToPlaylist(videoId, title, artist) {
  if (MY_PLAYLIST.find(s => s.id === videoId)) { showToast('Энэ дуу аль хэдийн байна', '⚠️'); return; }
  MY_PLAYLIST.push({ id: videoId, title, artist });
  localStorage.setItem('nexus_playlist', JSON.stringify(MY_PLAYLIST));
  renderPlaylist(); showToast('Жагсаалтад нэмэгдлээ', '✅');
}

function renderPlaylist() {
  const list = document.getElementById('songList');
  document.getElementById('songCount').textContent = MY_PLAYLIST.length + ' дуу';
  if (MY_PLAYLIST.length === 0) { list.innerHTML = '<div class="empty-msg">Жагсаалт хоосон байна. Хайлтаас нэмнэ үү.</div>'; return; }
  list.innerHTML = '';
  MY_PLAYLIST.forEach((s, i) => {
    const div = document.createElement('div'); div.className = 'song-item' + (i === CURRENT_SONG_IDX ? ' active' : '');
    div.innerHTML = `<img src="https://img.youtube.com/vi/${s.id}/default.jpg" style="width:48px;height:48px;border-radius:6px;object-fit:cover"><div class="song-info"><div class="song-title">${s.title}</div><div class="song-artist">${s.artist}</div></div><button class="song-del" onclick="event.stopPropagation(); removeFromPlaylist('${s.id}')">🗑</button>`;
    div.onclick = () => playSong(i); list.appendChild(div);
  });
}

function removeFromPlaylist(id) {
  MY_PLAYLIST = MY_PLAYLIST.filter(s => s.id !== id);
  localStorage.setItem('nexus_playlist', JSON.stringify(MY_PLAYLIST));
  renderPlaylist(); showToast('Устгагдлаа', '🗑️');
}

function playSong(idx) {
  if (idx < 0 || idx >= MY_PLAYLIST.length) return;
  CURRENT_SONG_IDX = idx; const song = MY_PLAYLIST[idx];
  if (YT_READY) { YT_PLAYER.loadVideoById(song.id); IS_PLAYING = true; }
  document.getElementById('spTitle').textContent = song.title;
  document.getElementById('spArtist').textContent = song.artist;
  document.getElementById('spCover').innerHTML = `<img src="https://img.youtube.com/vi/${song.id}/default.jpg" style="width:100%;height:100%;border-radius:6px;object-fit:cover">`;
  document.getElementById('spPlayBtn').textContent = '⏸';
  document.getElementById('spotifyPlayer').classList.add('on');
  renderPlaylist();
}

function togglePlayAudio() {
  if (!YT_READY || CURRENT_SONG_IDX === -1) { if (MY_PLAYLIST.length > 0) playSong(0); return; }
  if (IS_PLAYING) { YT_PLAYER.pauseVideo(); } else { YT_PLAYER.playVideo(); }
}
function nextSong() { if (MY_PLAYLIST.length === 0) return; playSong((CURRENT_SONG_IDX + 1) % MY_PLAYLIST.length); }
function prevSong() { if (MY_PLAYLIST.length === 0) return; playSong((CURRENT_SONG_IDX - 1 + MY_PLAYLIST.length) % MY_PLAYLIST.length); }
function closePlayer() { if (YT_READY) YT_PLAYER.pauseVideo(); document.getElementById('spotifyPlayer').classList.remove('on'); IS_PLAYING = false; document.getElementById('spPlayBtn').textContent = '▶'; }

// ============ UTILS ============
function showToast(msg, icon = '✨') { const t = document.getElementById('toast'); t.querySelector('.t-icon').textContent = icon; t.querySelector('.t-msg').textContent = msg; t.classList.add('on'); clearTimeout(t._timer); t._timer = setTimeout(() => t.classList.remove('on'), 2500); }
function go(id) { document.querySelectorAll('.screen').forEach(s => s.classList.remove('on')); document.getElementById(id).classList.add('on'); }
function playSound(type) {
  const ctx = getAudioCtx(); if (!ctx) return; const now = ctx.currentTime;
  const notes = { welcome: [[523.25,0,.15],[659.25,.1,.15],[783.99,.2,.25]], msg: [[880,0,.08]], click: [[660,0,.04]], win: [[523.25,0,.1],[659.25,.1,.1],[783.99,.2,.1],[1046.5,.3,.2]], error: [[220,0,.15],[180,.1,.2]], match: [[523.25,0,.1],[783.99,.1,.15],[1046.5,.25,.2]] };
  (notes[type]||notes.click).forEach(([freq,delay,dur]) => { const osc = ctx.createOscillator(), gain = ctx.createGain(); osc.type = type === 'error' ? 'sawtooth' : 'sine'; osc.frequency.value = freq; gain.gain.setValueAtTime(0, now + delay); gain.gain.linearRampToValueAtTime(0.07, now + delay + 0.01); gain.gain.exponentialRampToValueAtTime(0.0001, now + delay + dur); osc.connect(gain); gain.connect(ctx.destination); osc.start(now + delay); osc.stop(now + delay + dur); });
}
let audioCtx = null;
function getAudioCtx() { if (!audioCtx) { try { audioCtx = new (window.AudioContext || window.webkitAudioContext)(); } catch(e) { return null; } } return audioCtx; }
function vibrate(p = 10) { if (navigator.vibrate) navigator.vibrate(p); }
function fireConfetti(n = 60) {
  const colors = ['#BE2C55','#FF7B54','#FFD93D','#22c55e','#3b82f6','#a855f7','#ec4899'];
  for (let i = 0; i < n; i++) {
    const p = document.createElement('div'); p.className = 'confetti-piece'; p.style.left = Math.random() * 100 + 'vw'; p.style.background = colors[Math.floor(Math.random() * colors.length)]; p.style.animationDuration = (Math.random() * 2 + 2) + 's'; p.style.animationDelay = Math.random() * 0.5 + 's'; if (Math.random() > 0.5) p.style.borderRadius = '50%'; document.body.appendChild(p); setTimeout(() => p.remove(), 4500);
  }
}
function animateCounters() {
  document.querySelectorAll('[data-target]').forEach(el => {
    const target = parseFloat(el.dataset.target); const decimals = parseInt(el.dataset.decimals || 0); const suffix = el.dataset.suffix || '';
    const duration = 1500; const start = performance.now();
    function tick(now) { const p = Math.min((now - start) / duration, 1); const ease = 1 - Math.pow(1 - p, 4); const val = target * ease; if (decimals > 0) el.textContent = val.toFixed(decimals) + suffix; else el.textContent = Math.floor(val).toLocaleString() + suffix; if (p < 1) requestAnimationFrame(tick); }
    requestAnimationFrame(tick);
  });
}

const STICKERS = ['😀','😂','😍','😎','🥳','😭','🤔','😡','🥰','😴','🤯','😇','🤩','😏','🙃','😱','🥺','😈','👻','💀'];
const grid = document.getElementById('stickerGrid');
STICKERS.forEach(s => { const b = document.createElement('button'); b.textContent = s; b.onclick = () => sendSticker(s); grid.appendChild(b); });

document.addEventListener('click', (e) => {
  const btn = e.target.closest('.btn, .g-btn, .sbtn, .icon-btn, .send-btn');
  if (!btn) return;
  const rect = btn.getBoundingClientRect();
  for (let i = 0; i < 4; i++) {
    const spark = document.createElement('span'); spark.className = 'sparkle'; spark.textContent = ['✨','⭐','💫','🌟'][Math.floor(Math.random() * 4)];
    spark.style.left = (e.clientX - rect.left) + 'px'; spark.style.top = (e.clientY - rect.top) + 'px'; btn.style.position = 'relative'; btn.appendChild(spark);
    setTimeout(() => spark.remove(), 1200);
  }
  playSound('click'); vibrate(8);
});

window.addEventListener('load', () => {
  setTimeout(() => { const s = document.getElementById('splash'); s.classList.add('hide'); setTimeout(() => s.remove(), 800); playSound('welcome'); animateCounters(); }, 2800);
});
</script>
</body>
</html>
"""

@app.get("/", response_class=HTMLResponse)
async def root():
    return PAGE

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=9000)