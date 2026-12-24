"""
FieldScribe hospital hub. Run this on the hospital's computer (or a second laptop for a demo):

    python hub_server.py

It prints two lines to paste into backend/.env on the ambulance laptop. From then on every signed record arrives here by
itself, and a change of hospital made on this screen travels back to the ambulance. Keep both on the same network, or
reach this computer through the hospital's VPN.

The patient board opens only on this computer (http://127.0.0.1:8100). Ambulances use /hub/*, whose contents are sealed
with AES-256-GCM using the shared token. The store is encrypted at rest when SQLCipher is installed.
"""
import os
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA = Path(os.environ.get("FIELDSCRIBE_HUB_DATA", ROOT / "backend" / "hub_data"))
DATA.mkdir(parents=True, exist_ok=True)
os.environ["FIELDSCRIBE_DATA"] = str(DATA)              # its own files and its own key, never the ambulance's
os.environ["FIELDSCRIBE_ENV"] = str(DATA / ".env")
sys.path.insert(0, str(ROOT / "backend"))

from app import config  # noqa: E402

config.load_env()
if not os.environ.get("FIELDSCRIBE_HUB_TOKEN"):
    os.environ["FIELDSCRIBE_HUB_TOKEN"] = secrets.token_urlsafe(32)
    with open(DATA / ".env", "a", encoding="utf-8") as f:
        f.write(f"FIELDSCRIBE_HUB_TOKEN={os.environ['FIELDSCRIBE_HUB_TOKEN']}\n")

from fastapi import FastAPI, HTTPException, Request, Response  # noqa: E402
from fastapi.responses import HTMLResponse  # noqa: E402

from app import hub, tls  # noqa: E402

TOKEN = os.environ["FIELDSCRIBE_HUB_TOKEN"]
PORT = int(os.environ.get("HUB_PORT", 8100))
HOSPITALS = ["Victoria Hospital", "NIMHANS", "Jayadeva Institute of Cardiology", "K.C. General Hospital", "St. John's Medical College Hospital"]
store = hub.FileHub(DATA / "hub.db")
app = FastAPI(title="FieldScribe hospital hub", docs_url=None, redoc_url=None, openapi_url=None)


async def _open(request: Request):
    try:
        return hub.unseal(await request.body(), TOKEN)
    except hub.HubError:
        raise HTTPException(401, "token")


def _reply(obj):
    return Response(hub.seal(obj, TOKEN), media_type="application/octet-stream")


@app.post("/hub/push")
async def push(request: Request):
    b = await _open(request)
    return _reply({"receipts": store.push(b["device"], b["events"], b["patients"])})


@app.post("/hub/edits")
async def edits(request: Request):
    b = await _open(request)
    return _reply({"edits": store.edits(int(b["since"]))})


@app.post("/hub/add_edit")
async def add_edit(request: Request):
    b = await _open(request)
    return _reply({"id": store.add_edit(b["incident_id"], b["field"], b["value"], b["by"])})


@app.post("/hub/counts")
async def counts(request: Request):
    await _open(request)
    return _reply({**store.counts(), "last_edit_id": store.last_edit_id()})


# ------------------------------------------------------------------ the hospital's own screen (this computer only)

def _here(request: Request):
    # the client must be this computer, and the page must have been opened by its local name (stops a website reaching it by DNS tricks)
    if (request.client.host if request.client else "") not in ("127.0.0.1", "::1") or (request.url.hostname or "") not in ("127.0.0.1", "localhost"):
        raise HTTPException(403, "The board opens only on the hospital's computer")


@app.get("/board")
def board(request: Request):
    _here(request)
    return {"patients": store.patients(), "hospitals": HOSPITALS, **store.counts()}


@app.post("/board/redirect")
async def redirect(request: Request):
    _here(request)
    if request.headers.get("x-fieldscribe") != "board":
        raise HTTPException(403, "Use the board")
    b = await request.json()
    if b.get("to") not in HOSPITALS or not any(p["incident_id"] == b.get("id") for p in store.patients()):
        raise HTTPException(400, "Unknown patient or hospital")
    return {"id": store.add_edit(b["id"], "destination", b["to"], str(b.get("by") or "Hospital desk")[:60])}


@app.get("/", response_class=HTMLResponse)
def page(request: Request):
    _here(request)
    return PAGE


PAGE = """<!doctype html><html lang=en><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1"><title>Hospital hub · FieldScribe</title>
<style>:root{color-scheme:dark}body{margin:0;background:#000;color:#e8eef2;font:15px/1.5 system-ui,Segoe UI,Roboto,sans-serif}
header{padding:18px 24px;border-bottom:1px solid #182027;display:flex;gap:16px;align-items:baseline;flex-wrap:wrap}h1{font-size:22px;margin:0}
.dim{color:#8a979f}main{padding:20px 24px;display:grid;grid-template-columns:minmax(260px,360px) 1fr;gap:18px;max-width:1400px}
@media(max-width:800px){main{grid-template-columns:1fr}}button,select{font:inherit;color:inherit}
.p{display:block;width:100%;text-align:left;background:#06090b;border:1px solid #182027;border-left:5px solid var(--c);border-radius:8px;padding:10px 12px;margin:0 0 8px;cursor:pointer}
.p[aria-pressed=true]{background:#111a20}.card{background:#06090b;border:1px solid #182027;border-radius:10px;padding:18px}
.sev{display:inline-block;background:var(--c);color:#000;font-weight:700;border-radius:6px;padding:2px 10px}ol{padding:0;list-style:none}li{display:grid;grid-template-columns:130px 1fr;gap:12px;padding:6px 0;border-top:1px solid #182027}
select,.b{background:#111a20;border:1px solid #2c363e;border-radius:8px;padding:8px 12px}.b{cursor:pointer}</style>
<header><h1>Hospital hub</h1><span class=dim id=n>Loading…</span></header><main><div id=list></div><div id=one class=card><p class=dim>Choose a patient.</p></div></main>
<script>
const C={RED:'#ff4b4b',YELLOW:'#f3cf3a',GREEN:'#3ee07f',BLACK:'#8a979f'},S={on_scene:'On scene',transporting:'Transported',handed_over:'Handed over',closed:'Closed'}
const R={RED:0,YELLOW:1,GREEN:2};let D=null,sel=null,busy=false
const el=(t,o={},...k)=>{const e=document.createElement(t);for(const[a,b]of Object.entries(o))a==='style'?e.style.cssText=b:a in e?e[a]=b:e.setAttribute(a,b);e.append(...k.filter(x=>x!=null));return e}
const when=s=>s?new Date(s).toLocaleString('en-GB',{day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}):''
const sev=p=>(p.severity&&p.severity.shown)||p.triage
function draw(){const P=D.patients.map(x=>x.snapshot).sort((a,b)=>(a.status==='handed_over')-(b.status==='handed_over')||(R[sev(a)]??3)-(R[sev(b)]??3)||String(b.updated_at).localeCompare(a.updated_at))
n.textContent=`${P.length} patients received · ${D.items} signed events · checked ${new Date().toLocaleTimeString('en-GB')}`
if(!sel&&P[0])sel=P[0].id
list.replaceChildren(...P.map(p=>el('button',{className:'p',style:`--c:${C[sev(p)]||'#55626b'}`,'aria-pressed':String(p.id===sel),onclick(){sel=p.id;draw()}},el('b',{},p.complaint||'Assessment in progress'),el('div',{className:'dim'},`${S[p.status]||p.status} · ${p.vehicle} · to ${p.destination||'not set'}`),el('div',{className:'dim'},'Updated '+when(p.updated_at)))))
const p=P.find(x=>x.id===sel);if(!p||busy)return
const q=p.patient||{},pick=el('select',{'aria-label':'Send to'},...D.hospitals.map(h=>el('option',{value:h,selected:h===p.destination},h)))
pick.onfocus=()=>busy=true;pick.onblur=()=>setTimeout(()=>busy=false,200)
const go=el('button',{className:'b',async onclick(){const r=await fetch('/board/redirect',{method:'POST',headers:{'Content-Type':'application/json','X-FieldScribe':'board'},body:JSON.stringify({id:p.id,to:pick.value})});msg.textContent=r.ok?'Sent. The ambulance will get it on its next sync.':'Could not send.'}},'Send to this hospital'),msg=el('span',{className:'dim'})
const m=p.severity&&p.severity.meaning
one.replaceChildren(el('div',{style:`--c:${C[sev(p)]||'#55626b'}`},el('span',{className:'sev'},`${sev(p)||'NOT ASSESSED'} · ${m?m.title:''}`)),el('h2',{},p.complaint||'Assessment in progress'),
el('p',{className:'dim'},`${q.age??'?'} y ${q.sex||''} · ${p.dispatch_id} · ${p.crew}`),el('p',{},el('b',{},'Allergies: '),(q.allergies||[]).join(', ')||q.allergies_status||'Not documented'),
['handed_over','closed'].includes(p.status)?null:el('p',{},pick,' ',go,' ',msg),el('ol',{},...[...(p.timeline||[])].reverse().map(t=>el('li',{},el('span',{className:'dim'},when(t.at)),el('span',{},t.text)))))}
async function load(){try{D=await(await fetch('/board')).json();draw()}catch{n.textContent='Hub stopped'}}load();setInterval(load,3000)
</script>"""


if __name__ == "__main__":
    import uvicorn
    ips = tls.lan_ips() or ["<this computer's IP address>"]
    print("\n  FieldScribe hospital hub is running.\n"
          f"  Patient board (this computer only):  http://127.0.0.1:{PORT}\n\n"
          "  On the ambulance laptop, put these two lines in backend\\.env and restart FieldScribe:\n\n"
          f"      FIELDSCRIBE_HUB_URL=http://{ips[0]}:{PORT}\n"
          f"      FIELDSCRIBE_HUB_TOKEN={TOKEN}\n\n"
          "  Treat the token like a password. If Windows asks about the firewall, allow Private networks only.\n  Ctrl+C to stop.\n", flush=True)
    uvicorn.run(app, host=os.environ.get("HUB_HOST", "0.0.0.0"), port=PORT, log_level="warning")
