"""
Grade Up - assessment platform for teachers and students (Streamlit + SQLite).

Run:  pip install -r requirements.txt && streamlit run app.py
Optional AI: the host sets OPENAI_API_KEY / GEMINI_API_KEY / ANTHROPIC_API_KEY as environment variables or in
.streamlit/secrets.toml. Teachers never see or enter a key. Without one the built-in generator is used.
"""
import difflib
import hashlib
import html
import io
import json
import os
import random
import re
import secrets
import sqlite3
import time
import smtplib
import urllib.error
import urllib.request
from collections import Counter
from datetime import datetime
from email.message import EmailMessage
from pathlib import Path

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components

# Logo: drop logo.png / logo.jpg / logo.svg next to app.py and it is used automatically.
LOGO = next((str(f) for n in ("logo.png", "logo.jpg", "logo.jpeg", "logo.svg")
             if (f := Path(__file__).parent / n).exists()), None)
_icon = None
_icon_file = Path(__file__).parent / "logo_icon.png"  # optional square emblem for the browser tab
_src = str(_icon_file) if _icon_file.exists() else (LOGO if LOGO and not LOGO.endswith(".svg") else None)
if _src:
    try:
        from PIL import Image
        _icon = Image.open(_src)
    except Exception:  # noqa: BLE001
        pass
st.set_page_config(page_title="Grade Up", page_icon=_icon, layout="wide")

DB_PATH = os.environ.get("GRADEUP_DB", str(Path(__file__).parent / "gradeup.db"))
QTYPES = ["Multiple choice", "True/False", "Short answer"]
LEVELS = ["Easy", "Medium", "Hard"]
ss = st.session_state

# --------------------------------------------------------------------------- #
# Database
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS teachers(
  id INTEGER PRIMARY KEY, username TEXT UNIQUE, name TEXT, salt TEXT, pw_hash TEXT);
CREATE TABLE IF NOT EXISTS password_resets(
  email TEXT PRIMARY KEY, code_hash TEXT, expires_at REAL, attempts INTEGER DEFAULT 0);
CREATE TABLE IF NOT EXISTS students(
  id INTEGER PRIMARY KEY, teacher_id INTEGER, name TEXT, code TEXT UNIQUE);
CREATE TABLE IF NOT EXISTS assessments(
  id INTEGER PRIMARY KEY, teacher_id INTEGER, title TEXT, subject TEXT,
  duration_min INTEGER, exam_key TEXT UNIQUE, difficulty TEXT, pass_mark INTEGER,
  max_warnings INTEGER, status TEXT DEFAULT 'open', sources TEXT, created_at REAL);
CREATE TABLE IF NOT EXISTS questions(
  id INTEGER PRIMARY KEY,
  assessment_id INTEGER REFERENCES assessments(id) ON DELETE CASCADE,
  qtype TEXT, text TEXT, options TEXT, answer TEXT, topic TEXT, difficulty TEXT,
  points INTEGER DEFAULT 1, explanation TEXT);
CREATE TABLE IF NOT EXISTS enrollments(
  assessment_id INTEGER REFERENCES assessments(id) ON DELETE CASCADE,
  student_id INTEGER REFERENCES students(id) ON DELETE CASCADE,
  PRIMARY KEY(assessment_id, student_id));
CREATE TABLE IF NOT EXISTS attempts(
  id INTEGER PRIMARY KEY,
  assessment_id INTEGER REFERENCES assessments(id) ON DELETE CASCADE,
  student_id INTEGER REFERENCES students(id) ON DELETE CASCADE,
  started_at REAL, submitted_at REAL, score REAL, total REAL,
  violations INTEGER DEFAULT 0, auto_submitted INTEGER DEFAULT 0,
  UNIQUE(assessment_id, student_id));
CREATE TABLE IF NOT EXISTS answers(
  attempt_id INTEGER REFERENCES attempts(id) ON DELETE CASCADE,
  question_id INTEGER REFERENCES questions(id) ON DELETE CASCADE,
  response TEXT, is_correct INTEGER, earned REAL,
  PRIMARY KEY(attempt_id, question_id));
"""


def _con():
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys=ON")
    return con


def init_db():
    con = _con()
    con.executescript(SCHEMA)
    con.commit()
    con.close()


def run(sql, params=()):
    con = _con()
    cur = con.execute(sql, params)
    con.commit()
    last = cur.lastrowid
    con.close()
    return last


def fetch(sql, params=()):
    con = _con()
    rows = [dict(r) for r in con.execute(sql, params).fetchall()]
    con.close()
    return rows


def fetch_one(sql, params=()):
    rows = fetch(sql, params)
    return rows[0] if rows else None


def fetch_df(sql, params=()):
    con = _con()
    df = pd.read_sql_query(sql, con, params=params)
    con.close()
    return df


# --------------------------------------------------------------------------- #
# Styling (Grade Up brand palette)
# --------------------------------------------------------------------------- #
CSS = """
<style>
/* Grade Up brand: navy #0B2559, teal #00A896, amber #F5A623. Adapts to light and dark mode. */
:root {--gu-heading:#0B2559;--gu-text:#4A5568;--gu-sub:#00A896;--gu-card:#FFFFFF;--gu-border:#E2E8F0;
  --gu-metric:#F4F6F9;--gu-key-bg:#FEF3C7;--gu-key-text:#0B2559;--gu-tip:#E6F6F4;--gu-btn:#0B2559;
  --gu-btn-text:#FFFFFF;--gu-btn-hover:#16397F;--gu-sidebar:#F4F6F9;--gu-logo-bg:transparent;}
@media (prefers-color-scheme: dark) {:root:not([data-gu="light"]) {--gu-heading:#FFFFFF;--gu-text:#CBD5E1;--gu-sub:#00A896;--gu-card:#0B2559;--gu-border:rgba(203,213,225,.28);
    --gu-metric:#0B2559;--gu-key-bg:#0B2559;--gu-key-text:#F5A623;--gu-tip:#0B2559;--gu-btn:#00A896;
    --gu-btn-text:#0B2559;--gu-btn-hover:#12BFAB;--gu-sidebar:#0B2559;--gu-logo-bg:#FFFFFF;}}
:root[data-gu="dark"] {--gu-heading:#FFFFFF;--gu-text:#CBD5E1;--gu-sub:#00A896;--gu-card:#0B2559;--gu-border:rgba(203,213,225,.28);
    --gu-metric:#0B2559;--gu-key-bg:#0B2559;--gu-key-text:#F5A623;--gu-tip:#0B2559;--gu-btn:#00A896;
    --gu-btn-text:#0B2559;--gu-btn-hover:#12BFAB;--gu-sidebar:#0B2559;--gu-logo-bg:#FFFFFF;}
h1,h2,h3,h4,h5 {color:var(--gu-heading) !important;}
.hero {border-bottom:4px solid #F5A623;padding:.2rem 0 .8rem 0;margin-bottom:1rem;}
.hero h1 {margin:0;font-size:2.2rem;}
.hero p {margin:.2rem 0 0 0;color:var(--gu-sub);font-weight:700;font-size:1.05rem;}
[data-testid="stImage"] img, img[data-testid="stLogo"] {background:var(--gu-logo-bg);border-radius:12px;padding:6px 10px;}
div.stButton>button, div.stFormSubmitButton>button, div.stDownloadButton>button {
  background:var(--gu-btn);color:var(--gu-btn-text);border:0;border-radius:10px;font-weight:700;
  padding:.5rem 1.2rem;transition:all .15s;}
div.stButton>button *, div.stFormSubmitButton>button *, div.stDownloadButton>button * {color:inherit !important;}
div.stButton>button:hover, div.stFormSubmitButton>button:hover, div.stDownloadButton>button:hover {
  background:var(--gu-btn-hover);color:var(--gu-btn-text);transform:translateY(-1px);box-shadow:0 4px 10px rgba(0,0,0,.25);}
div.stButton>button[kind="primary"], div.stFormSubmitButton>button[kind="primary"] {
  background:#F5A623;color:#0B2559;}
div.stButton>button[kind="primary"]:hover, div.stFormSubmitButton>button[kind="primary"]:hover {
  background:#FFB93F;color:#0B2559;}
[data-testid="stSidebar"] {background:var(--gu-sidebar);border-right:4px solid #00A896;}
[data-testid="stMetric"] {background:var(--gu-metric);border:1px solid var(--gu-border);border-left:6px solid #00A896;
  border-radius:12px;padding:.7rem 1rem;}
[data-testid="stMetricValue"] {color:var(--gu-heading);}
.card {background:var(--gu-card);color:var(--gu-text);border:1px solid var(--gu-border);border-top:4px solid #00A896;
  border-radius:14px;padding:.9rem 1.2rem;margin-bottom:.8rem;}
.keybox {background:var(--gu-key-bg);color:var(--gu-key-text);border:2px dashed #F5A623;border-radius:12px;
  padding:.6rem 1rem;font-size:1.5rem;font-weight:800;letter-spacing:3px;text-align:center;}
.timer {background:#0B2559;color:#FFFFFF;border:2px solid #00A896;border-bottom:4px solid #F5A623;
  border-radius:12px;padding:.4rem 1rem;font-size:1.5rem;font-weight:800;text-align:center;}
.timer.low {background:#F5A623;color:#0B2559;border-color:#0B2559;animation:pulse 1s infinite;}
@keyframes pulse {50% {opacity:.65;}}
.st-key-timerbar {position:sticky;top:3rem;z-index:50;}
.tip {background:var(--gu-tip);color:var(--gu-text);border-left:5px solid #00A896;border-radius:8px;
  padding:.5rem .9rem;margin:.4rem 0;}
</style>
"""

# Tells the CSS whether Streamlit is currently in light or dark mode (works with the Settings menu too).
THEME_JS = """<script>
(function(){
  var D = window.parent.document;
  function lum(c){var m=c.match(/[\\d.]+/g); if(!m||m.length<3) return null;
    if(m.length>3 && parseFloat(m[3])===0) return null;
    return (0.299*m[0]+0.587*m[1]+0.114*m[2])/255;}
  function apply(){
    var els=[D.querySelector('.stApp'),D.querySelector('[data-testid="stAppViewContainer"]'),D.body,D.documentElement];
    var l=null;
    for(var i=0;i<els.length&&l===null;i++){ if(els[i]) l=lum(getComputedStyle(els[i]).backgroundColor); }
    if(l===null) l = window.parent.matchMedia('(prefers-color-scheme: dark)').matches ? 0 : 1;
    D.documentElement.setAttribute('data-gu', l<0.5 ? 'dark' : 'light');
  }
  apply(); setInterval(apply, 700);
})();
</script>"""


def hero(title="Grade Up", sub="Teach smarter. Assess fairly. Grow every learner."):
    if LOGO:  # the logo already contains the app name, so show it instead of the text title
        st.image(LOGO, width=380)
        st.markdown(f"<div class='hero'><p>{sub}</p></div>", unsafe_allow_html=True)
    else:
        st.markdown(f"<div class='hero'><h1>{title}</h1><p>{sub}</p></div>", unsafe_allow_html=True)


# --------------------------------------------------------------------------- #
# Anti-cheating component (no build step: a tiny HTML component written at start)
# --------------------------------------------------------------------------- #
GUARD_HTML = r'''<!DOCTYPE html><html><head><meta charset="utf-8"></head><body style="margin:0"><script>
(function(){
var P=window.parent, D=P.document, count=0, maxW=0, started=false, last=0, handlers=[];
function send(type,extra){P.postMessage(Object.assign({isStreamlitMessage:true,type:type},extra||{}),"*");}
function overlay(reason){
  var old=D.getElementById("gu-overlay"); if(old) old.remove();
  var o=D.createElement("div"); o.id="gu-overlay";
  o.style.cssText="position:fixed;inset:0;z-index:2147483647;background:rgba(11,37,89,.97);color:#fff;display:flex;flex-direction:column;align-items:center;justify-content:center;font-family:sans-serif;text-align:center;padding:24px";
  var h=D.createElement("h1"); h.textContent="Warning "+count+(maxW>0?" of "+maxW:"");
  var p=D.createElement("p"); p.style.cssText="font-size:20px;max-width:640px";
  var extra=""; if(maxW>0){extra=(count>=maxW)?" Your assessment is being submitted now.":" Your assessment will be submitted automatically after "+maxW+" warnings.";}
  p.textContent=reason+". Leaving the exam page is recorded and your teacher can see it."+extra;
  var b=D.createElement("button"); b.textContent="Return to exam";
  b.style.cssText="margin-top:18px;padding:12px 28px;border:0;border-radius:10px;background:#F5A623;color:#0B2559;font-size:18px;font-weight:700;cursor:pointer";
  b.onclick=function(){o.remove();};
  o.appendChild(h);o.appendChild(p);o.appendChild(b);D.body.appendChild(o);
}
function violation(reason){
  var n=Date.now(); if(n-last<1500) return; last=n; count++;
  overlay(reason); send("streamlit:setComponentValue",{value:count,dataType:"json"});
}
function on(t,tgt,fn,cap){tgt.addEventListener(t,fn,cap);handlers.push([t,tgt,fn,cap]);}
function install(){
  var st=D.createElement("style"); st.id="gu-style";
  st.textContent=".stApp, .stApp *{-webkit-user-select:none!important;user-select:none!important} .stApp input,.stApp textarea{-webkit-user-select:text!important;user-select:text!important}";
  D.head.appendChild(st);
  ["copy","cut","paste","contextmenu","dragstart","drop"].forEach(function(t){
    on(t,D,function(e){e.preventDefault();e.stopPropagation();},true);
  });
  on("keydown",D,function(e){
    var k=(e.key||"").toLowerCase(), c=e.ctrlKey||e.metaKey;
    if((c&&["c","v","x","a","p","s","u","f"].indexOf(k)>-1)||e.key==="F12"||e.key==="PrintScreen"||
       (c&&e.shiftKey&&["i","j","c"].indexOf(k)>-1)||(e.shiftKey&&e.key==="Insert")){
      e.preventDefault();e.stopPropagation();}
  },true);
  on("visibilitychange",D,function(){ if(D.hidden) violation("You switched to another tab or window"); });
  on("blur",P,function(){ violation("The exam window lost focus"); });
}
function cleanup(){
  handlers.forEach(function(h){h[1].removeEventListener(h[0],h[2],h[3]);}); handlers=[];
  var s=D.getElementById("gu-style"); if(s) s.remove();
  var o=D.getElementById("gu-overlay"); if(o) o.remove();
}
window.addEventListener("pagehide",cleanup); window.addEventListener("unload",cleanup);
window.addEventListener("message",function(e){
  if(e.data && e.data.type==="streamlit:render"){
    var a=e.data.args||{}; maxW=a.max_warnings||0;
    if(!started){started=true;count=a.start||0;install();}
    send("streamlit:setFrameHeight",{height:0});
  }
});
send("streamlit:componentReady",{apiVersion:1});
})();
</script></body></html>'''

GUARD_DIR = Path(__file__).parent / "_gradeup_guard"
GUARD_DIR.mkdir(exist_ok=True)
(GUARD_DIR / "index.html").write_text(GUARD_HTML, encoding="utf-8")
_guard = components.declare_component("gradeup_guard", path=str(GUARD_DIR))


# --------------------------------------------------------------------------- #
# Helpers: security, codes, keys
# --------------------------------------------------------------------------- #
def hash_pw(pw, salt_hex):
    return hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt_hex), 120_000).hex()


def _parse_code_format(fmt):
    """Parse teacher format like 'Std001', 'STD-001', 'Std{n:03d}', or 'STU01'.
    Returns (prefix, width, start_num).
    """
    s = (fmt or "").strip()
    m_brace = re.fullmatch(r"([A-Za-z0-9_\-]+?)\{n(?::0?(\d+)d)?\}", s)
    if m_brace:
        prefix = m_brace.group(1)
        width = int(m_brace.group(2)) if m_brace.group(2) else 3
        return prefix, max(1, width), 1
    m_trail = re.fullmatch(r"([A-Za-z0-9_\-]+?)(\d+)", s)
    if m_trail:
        prefix, digits = m_trail.group(1), m_trail.group(2)
        return prefix, len(digits), max(1, int(digits))
    prefix = re.sub(r"[^A-Za-z0-9_\-]", "", s) or "Std"
    return prefix, 3, 1


def _next_num_for_prefix(prefix, width, start_num):
    existing = fetch("SELECT code FROM students")
    pat = re.compile(rf"^{re.escape(prefix)}(\d+)$", re.IGNORECASE)
    used_nums = set()
    for r in existing:
        m = pat.match((r["code"] or "").strip())
        if m:
            used_nums.add(int(m.group(1)))
    n = start_num
    while n in used_nums:
        n += 1
    return f"{prefix}{n:0{width}d}"


def new_student_code(fmt="Std001"):
    prefix, width, start_num = _parse_code_format(fmt)
    candidate = _next_num_for_prefix(prefix, width, start_num)
    while fetch_one("SELECT 1 FROM students WHERE UPPER(code)=UPPER(?)", (candidate,)):
        start_num += 1
        candidate = _next_num_for_prefix(prefix, width, start_num)
    return candidate


def new_exam_key(title):
    prefix = re.sub(r"[^A-Z]", "", title.upper())[:4] or "EXAM"
    alphabet = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
    while True:
        key = prefix + "-" + "".join(secrets.choice(alphabet) for _ in range(4))
        if not fetch_one("SELECT 1 FROM assessments WHERE exam_key=?", (key,)):
            return key


def fmt_dt(ts):
    return datetime.fromtimestamp(ts).strftime("%d %b %Y, %H:%M") if ts else "-"


# --------------------------------------------------------------------------- #
# File reading + question generation
# --------------------------------------------------------------------------- #
def extract_text(f):
    name, data = f.name.lower(), f.getvalue()
    if name.endswith(".pdf"):
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(data)).pages)
    if name.endswith(".docx"):
        import docx
        return "\n".join(p.text for p in docx.Document(io.BytesIO(data)).paragraphs)
    return data.decode("utf-8", errors="ignore")


STOP = set("""about above after again against almost already also although always among another because
been before being below between both cannot could during each either enough every first from further
having however indeed into itself just later least less might more most much must never next often only
other others otherwise over perhaps rather same several shall should since some still such than that
their theirs them then there therefore these they this those though through thus together under until
upon very want were what when where whether which while whilst whose will with within without would
your yours using used uses make makes made many well need needs like called known usually """.split())
WORD_RE = re.compile(r"[A-Za-z][A-Za-z\-]{4,}")
RANGES = {"Easy": (8, 18), "Medium": (14, 26), "Hard": (20, 40)}


def local_generate(text, n, types, difficulty, seed=None):
    """Built-in generator: turns key sentences into MCQ / True-False / short-answer questions."""
    rnd = random.Random(seed)
    text = re.sub(r"\s+", " ", text)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", text)]
    sents = [s for s in sents if 8 <= len(s.split()) <= 40 and "http" not in s]
    freq = Counter(w.lower() for w in WORD_RE.findall(text) if w.lower() not in STOP)
    pool = [w for w, _ in freq.most_common(400)]
    if len(sents) < 3 or len(pool) < 8:
        return []

    gsize = max(4, len(sents) // 6)
    topics = []
    for g in range(0, len(sents), gsize):
        chunk = sents[g:g + gsize]
        c = Counter(w.lower() for s in chunk for w in WORD_RE.findall(s) if w.lower() not in STOP)
        topics += [(c.most_common(1)[0][0] if c else "general").title()] * len(chunk)

    def cands(s):
        seen, out = set(), []
        for w in WORD_RE.findall(s):
            lw = w.lower()
            if lw in freq and lw not in seen:
                seen.add(lw)
                out.append(w)
        long_ones = [w for w in out if len(w) >= 7] or out  # prefer meaningful, longer terms
        return sorted(long_ones, key=lambda w: -freq[w.lower()])

    order = list(range(len(sents)))
    rnd.shuffle(order)
    used = set()

    def pick(d):
        lo, hi = RANGES[d]
        for relax in (False, True):
            for idx in order:
                if idx in used:
                    continue
                if (relax or lo <= len(sents[idx].split()) <= hi) and cands(sents[idx]):
                    return idx
        return None

    def distractors(ans, s, d):
        in_s = {w.lower() for w in WORD_RE.findall(s)}
        c = [w for w in pool if w != ans.lower() and w not in in_s]
        if d == "Easy":
            c = c[:80]
            rnd.shuffle(c)
        else:
            c.sort(key=lambda w: (abs(len(w) - len(ans)), rnd.random()))
            c = c[:12]
            rnd.shuffle(c)
        c = c[:3]
        return [w.capitalize() if ans[:1].isupper() else w for w in c]

    out, slot = [], 0
    while len(out) < n:
        d = LEVELS[slot % 3] if difficulty == "Mixed" else difficulty
        qtype = types[slot % len(types)]
        slot += 1
        idx = pick(d)
        if idx is None:
            break
        used.add(idx)
        s = sents[idx]
        ws = cands(s)
        ans = ws[0] if d == "Easy" else ws[len(ws) // 2] if d == "Medium" else ws[-1]
        blank = re.sub(rf"\b{re.escape(ans)}\b", "_____", s, count=1)
        if "_____" not in blank:
            continue
        dis = distractors(ans, s, d)
        if len(dis) < 3:
            continue
        base = {"topic": topics[idx], "difficulty": d, "points": 1,
                "explanation": f"From the material: \"{s}\""}
        if qtype == "Multiple choice":
            opts = dis + [ans]
            rnd.shuffle(opts)
            out.append({**base, "qtype": qtype, "text": f"Which term correctly completes the statement?  {blank}",
                        "options": opts, "answer": ans})
        elif qtype == "True/False":
            if rnd.random() < 0.5:
                out.append({**base, "qtype": qtype, "text": "True or False: " + s, "options": ["True", "False"],
                            "answer": "True"})
            else:
                out.append({**base, "qtype": qtype, "text": "True or False: " + blank.replace("_____", dis[0]),
                            "options": ["True", "False"], "answer": "False"})
        else:
            out.append({**base, "qtype": qtype, "text": f"Complete the statement:  {blank}",
                        "options": [], "answer": ans})
    return out


# AI is configured by whoever hosts the app (environment variables or .streamlit/secrets.toml).
# Teachers never see or type a key; they just tick "Use AI" when it is available.
PROVIDERS = {
    "anthropic": {"keys": ["ANTHROPIC_API_KEY"], "model": "claude-sonnet-5-5"},
    "openai": {"keys": ["OPENAI_API_KEY"], "model": "gpt-4o-mini"},
    "gemini": {"keys": ["GEMINI_API_KEY", "GOOGLE_API_KEY"], "model": "gemini-2.0-flash"},
}


def _cfg(name):
    v = os.environ.get(name)
    if v:
        return v
    try:
        return st.secrets.get(name)
    except Exception:  # noqa: BLE001  (no secrets file)
        return None


def ai_config():
    """Return (provider, key, model) from server settings, or None. Never shown in the UI."""
    want = (_cfg("GRADEUP_AI_PROVIDER") or "").strip().lower()
    for prov in ([want] if want in PROVIDERS else list(PROVIDERS)):
        for k in PROVIDERS[prov]["keys"]:
            key = _cfg(k)
            if key:
                return prov, str(key), _cfg("GRADEUP_AI_MODEL") or PROVIDERS[prov]["model"]
    return None


def ai_available():
    return ai_config() is not None


def _post(url, headers, body):
    req = urllib.request.Request(url, data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def llm(prompt, system="", max_tokens=4000):
    """Call the server-configured AI provider; returns text or None. Errors are logged, not shown."""
    cfg = ai_config()
    if not cfg:
        return None
    prov, key, model = cfg
    try:
        if prov == "anthropic":
            d = _post("https://api.anthropic.com/v1/messages",
                      {"x-api-key": key, "anthropic-version": "2023-06-01"},
                      {"model": model, "max_tokens": max_tokens, "system": system,
                       "messages": [{"role": "user", "content": prompt}]})
            return "".join(b.get("text", "") for b in d.get("content", []))
        if prov == "openai":
            d = _post("https://api.openai.com/v1/chat/completions", {"Authorization": f"Bearer {key}"},
                      {"model": model, "max_completion_tokens": max_tokens,
                       "messages": [{"role": "system", "content": system or "You are a helpful assistant."},
                                    {"role": "user", "content": prompt}]})
            return d["choices"][0]["message"]["content"]
        d = _post(f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                  {"x-goog-api-key": key},
                  {"systemInstruction": {"parts": [{"text": system or "You are a helpful assistant."}]},
                   "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                   "generationConfig": {"maxOutputTokens": max_tokens}})
        return "".join(x.get("text", "") for x in d["candidates"][0]["content"]["parts"])
    except urllib.error.HTTPError as e:
        print(f"[Grade Up] AI request failed ({prov}): HTTP {e.code}")  # server log only
    except Exception as e:  # noqa: BLE001
        print(f"[Grade Up] AI request failed ({prov}): {type(e).__name__}")
    return None


def ai_generate(text, n, types, difficulty):
    prompt = f"""Write {n} assessment questions from the study material below.
Question types allowed (use these exact names): {', '.join(types)}.
Difficulty: {difficulty} (for Mixed, spread Easy/Medium/Hard evenly).
Return ONLY a JSON array. Each item: {{"qtype": str, "text": str, "options": [str] (exactly 4 for Multiple choice,
["True","False"] for True/False, [] for Short answer), "answer": str (must equal one option for MCQ/TF; for Short answer
a short answer, alternatives separated by |), "topic": str (2-3 word topic name from the material), "difficulty":
"Easy"|"Medium"|"Hard", "explanation": str (one sentence)}}.
Cover the whole material and keep topic names consistent.

MATERIAL:
{text[:24000]}"""
    raw = llm(prompt, "You are an expert exam writer. Output valid JSON only.", 6000)
    if not raw:
        return []
    try:
        data = json.loads(raw[raw.index("["): raw.rindex("]") + 1])
    except Exception:  # noqa: BLE001
        return []
    qs = []
    for d in data:
        try:
            t = d["qtype"]
            if t not in types:
                continue
            opts = [str(o) for o in d.get("options", [])]
            ans = str(d["answer"]).strip()
            if t == "Multiple choice" and (len(opts) < 3 or ans not in opts):
                continue
            if t == "True/False":
                opts, ans = ["True", "False"], ("True" if ans.lower().startswith("t") else "False")
            if t == "Short answer":
                opts = []
            qs.append({"qtype": t, "text": str(d["text"]), "options": opts, "answer": ans,
                       "topic": str(d.get("topic", "General")).strip().title() or "General",
                       "difficulty": d.get("difficulty") if d.get("difficulty") in LEVELS else "Medium",
                       "points": 1, "explanation": str(d.get("explanation", ""))})
        except Exception:  # noqa: BLE001
            continue
    return qs


def save_question(aid, q):
    run("INSERT INTO questions(assessment_id,qtype,text,options,answer,topic,difficulty,points,explanation)"
        " VALUES(?,?,?,?,?,?,?,?,?)",
        (aid, q["qtype"], q["text"], json.dumps(q.get("options", [])), q["answer"], q.get("topic", "General"),
         q.get("difficulty", "Medium"), q.get("points", 1), q.get("explanation", "")))


# --------------------------------------------------------------------------- #
# Grading
# --------------------------------------------------------------------------- #
def norm(s):
    return re.sub(r"[^a-z0-9 ]", "", str(s).lower()).strip()


def is_correct(q, resp):
    if resp is None or str(resp).strip() == "":
        return False
    if q["qtype"] in ("Multiple choice", "True/False"):
        return str(resp) == q["answer"]
    r = norm(resp)
    for a in q["answer"].split("|"):
        a = norm(a)
        if r == a or difflib.SequenceMatcher(None, r, a).ratio() >= 0.85:
            return True
    return False


def grade_attempt(attempt, questions, responses, auto=False):
    fresh = fetch_one("SELECT submitted_at FROM attempts WHERE id=?", (attempt["id"],))
    if fresh and fresh["submitted_at"]:
        return
    score = total = 0
    for q in questions:
        resp = responses.get(q["id"])
        ok = is_correct(q, resp)
        earned = q["points"] if ok else 0
        score += earned
        total += q["points"]
        run("INSERT OR REPLACE INTO answers(attempt_id,question_id,response,is_correct,earned) VALUES(?,?,?,?,?)",
            (attempt["id"], q["id"], "" if resp is None else str(resp), int(ok), earned))
    run("UPDATE attempts SET submitted_at=?, score=?, total=?, auto_submitted=? WHERE id=?",
        (time.time(), score, total, int(auto), attempt["id"]))


def load_questions(aid):
    qs = fetch("SELECT * FROM questions WHERE assessment_id=? ORDER BY id", (aid,))
    for q in qs:
        q["options"] = json.loads(q["options"] or "[]")
    return qs


# --------------------------------------------------------------------------- #
# Landing / authentication
# --------------------------------------------------------------------------- #
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def send_reset_email(to, code):
    """Email the reset code using SMTP settings from env/secrets. Returns True if an email was sent."""
    host, user, pwd = _cfg("SMTP_HOST"), _cfg("SMTP_USER"), _cfg("SMTP_PASSWORD")
    if not (host and user and pwd):
        print(f"[Grade Up] SMTP not configured. Password reset code for {to}: {code}")  # server log only
        return False
    msg = EmailMessage()
    msg["Subject"] = "Your Grade Up password reset code"
    msg["From"] = _cfg("SMTP_FROM") or user
    msg["To"] = to
    msg.set_content(f"Your Grade Up password reset code is {code}.\n\nIt expires in 15 minutes. "
                    "If you did not ask for this, you can ignore this email.")
    try:
        port = int(_cfg("SMTP_PORT") or 587)
        if port == 465:
            with smtplib.SMTP_SSL(host, port, timeout=20) as srv:
                srv.login(user, pwd)
                srv.send_message(msg)
        else:
            with smtplib.SMTP(host, port, timeout=20) as srv:
                srv.starttls()
                srv.login(user, pwd)
                srv.send_message(msg)
        return True
    except Exception as e:  # noqa: BLE001
        print(f"[Grade Up] Could not send reset email: {type(e).__name__}")
        return False


def _code_hash(email, code):
    return hashlib.sha256(f"{email}:{code}".encode()).hexdigest()


def request_password_reset(email):
    """Create a 6-digit code (valid 15 min) if the email has an account. Returns True if email was sent."""
    row = fetch_one("SELECT 1 FROM teachers WHERE username=?", (email,))
    if not row:
        return None  # unknown email: caller shows the same neutral message
    code = f"{secrets.randbelow(1_000_000):06d}"
    run("INSERT OR REPLACE INTO password_resets(email,code_hash,expires_at,attempts) VALUES(?,?,?,0)",
        (email, _code_hash(email, code), time.time() + 15 * 60))
    return send_reset_email(email, code)


def confirm_password_reset(email, code, new_pw):
    r = fetch_one("SELECT * FROM password_resets WHERE email=?", (email,))
    if not r or r["expires_at"] < time.time() or r["attempts"] >= 5:
        return False
    if not secrets.compare_digest(r["code_hash"], _code_hash(email, code.strip())):
        run("UPDATE password_resets SET attempts=attempts+1 WHERE email=?", (email,))
        return False
    salt = secrets.token_hex(16)
    run("UPDATE teachers SET salt=?, pw_hash=? WHERE username=?", (salt, hash_pw(new_pw, salt), email))
    run("DELETE FROM password_resets WHERE email=?", (email,))
    return True


def landing():
    hero()
    t_teacher, t_student = st.tabs(["Teacher portal", "Student portal"])

    with t_teacher:
        c1, c2 = st.columns([1, 1], gap="large")
        with c1:
            st.subheader("Sign in")
            with st.form("t_login"):
                u = st.text_input("Email", placeholder="you@school.com")
                p = st.text_input("Password", type="password")
                if st.form_submit_button("Sign in", use_container_width=True):
                    row = fetch_one("SELECT * FROM teachers WHERE username=?", (u.strip().lower(),))
                    if row and secrets.compare_digest(row["pw_hash"], hash_pw(p, row["salt"])):
                        ss.role, ss.teacher = "teacher", row
                        st.rerun()
                    else:
                        st.error("Wrong email or password.")
            # Shown only once email sending (SMTP) is set up in .streamlit/secrets.toml
            if _cfg("SMTP_HOST") and _cfg("SMTP_USER") and _cfg("SMTP_PASSWORD"):
                with st.expander("Forgot your password?"):
                    st.caption("Step 1: we email you a 6-digit code (valid for 15 minutes).")
                    with st.form("t_reset_request"):
                        em = st.text_input("Your account email", key="reset_email_in")
                        if st.form_submit_button("Send reset code", use_container_width=True):
                            em = em.strip().lower()
                            if not EMAIL_RE.match(em):
                                st.error("Enter a valid email address.")
                            else:
                                sent = request_password_reset(em)
                                if sent is False:
                                    st.warning("Email sending is not set up on this server. Ask the administrator "
                                               "for your reset code.")
                                else:
                                    st.success("If that email has an account, a reset code is on its way.")
                    st.caption("Step 2: enter the code and choose a new password.")
                    with st.form("t_reset_confirm"):
                        em2 = st.text_input("Account email", key="reset_email_confirm")
                        code = st.text_input("6-digit code")
                        npw = st.text_input("New password (min 6 characters)", type="password")
                        if st.form_submit_button("Reset password", use_container_width=True):
                            if len(npw) < 6:
                                st.error("Password needs 6+ characters.")
                            elif confirm_password_reset(em2.strip().lower(), code, npw):
                                st.success("Password changed. You can now sign in above.")
                            else:
                                st.error("That code is wrong or expired. Request a new one.")
        with c2:
            st.subheader("Create a teacher account")
            with st.form("t_signup"):
                em = st.text_input("Email", placeholder="you@school.com")
                n = st.text_input("Full name")
                p = st.text_input("Password (min 6 characters)", type="password")
                if st.form_submit_button("Create account", use_container_width=True):
                    em = em.strip().lower()
                    if not EMAIL_RE.match(em):
                        st.error("Enter a valid email address.")
                    elif not n.strip() or len(p) < 6:
                        st.error("Fill every field; password needs 6+ characters.")
                    elif fetch_one("SELECT 1 FROM teachers WHERE username=?", (em,)):
                        st.error("An account with that email already exists. Try signing in.")
                    else:
                        salt = secrets.token_hex(16)
                        tid = run("INSERT INTO teachers(username,name,salt,pw_hash) VALUES(?,?,?,?)",
                                  (em, n.strip(), salt, hash_pw(p, salt)))
                        ss.role, ss.teacher = "teacher", fetch_one("SELECT * FROM teachers WHERE id=?", (tid,))
                        st.rerun()

    with t_student:
        _, mid, _ = st.columns([1, 2, 1])
        with mid:
            st.subheader("Enter your assessment")
            st.caption("Use the personal code your teacher gave you and the exam key for this assessment.")
            with st.form("s_login"):
                code = st.text_input("Your student code", placeholder="e.g. Std001")
                key = st.text_input("Exam key", placeholder="e.g. MATH-7K3Q")
                if st.form_submit_button("Enter assessment ", use_container_width=True):
                    stu = fetch_one("SELECT * FROM students WHERE UPPER(code)=UPPER(?)", (code.strip(),))
                    asm = fetch_one("SELECT * FROM assessments WHERE UPPER(exam_key)=UPPER(?)", (key.strip(),))
                    if not stu or not asm:
                        st.error("Invalid student code or exam key.")
                    elif not fetch_one("SELECT 1 FROM enrollments WHERE assessment_id=? AND student_id=?",
                                       (asm["id"], stu["id"])):
                        st.error("You are not registered for this assessment. Please ask your teacher.")
                    else:
                        done = fetch_one("SELECT 1 FROM attempts WHERE assessment_id=? AND student_id=? "
                                         "AND submitted_at IS NOT NULL", (asm["id"], stu["id"]))
                        if asm["status"] != "open" and not done:
                            st.error("This assessment is currently closed.")
                        else:
                            ss.role, ss.student, ss.aid = "student", stu, asm["id"]
                            st.rerun()


# --------------------------------------------------------------------------- #
# Teacher portal
# --------------------------------------------------------------------------- #
def teacher_portal():
    t = ss.teacher
    with st.sidebar:
        st.markdown(f"## Grade Up\nWelcome, **{html.escape(t['name'])}**")
        page = st.radio("Navigate", ["Dashboard", "Create Assessment", "Students",
                                     "My Assessments", "Analytics"], label_visibility="collapsed")
        st.divider()
        if st.button("Sign out", use_container_width=True):
            ss.clear()
            st.rerun()
    hero(sub="Teacher portal")
    {"Dashboard": page_dashboard, "Create Assessment": page_create, "Students": page_students,
     "My Assessments": page_manage, "Analytics": page_analytics}[page]()


def my_assessments():
    return fetch("SELECT * FROM assessments WHERE teacher_id=? ORDER BY created_at DESC", (ss.teacher["id"],))


def page_dashboard():
    tid = ss.teacher["id"]
    asms = my_assessments()
    n_stu = fetch_one("SELECT COUNT(*) c FROM students WHERE teacher_id=?", (tid,))["c"]
    n_sub = fetch_one("SELECT COUNT(*) c FROM attempts a JOIN assessments s ON s.id=a.assessment_id "
                      "WHERE s.teacher_id=? AND a.submitted_at IS NOT NULL", (tid,))["c"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Assessments", len(asms))
    c2.metric("Students on roster", n_stu)
    c3.metric("Submissions received", n_sub)
    st.subheader("Your assessments")
    if not asms:
        st.info("Nothing here yet. Add students, then create your first assessment.")
        return
    rows = []
    for a in asms:
        enr = fetch_one("SELECT COUNT(*) c FROM enrollments WHERE assessment_id=?", (a["id"],))["c"]
        sub = fetch_one("SELECT COUNT(*) c FROM attempts WHERE assessment_id=? AND submitted_at IS NOT NULL",
                        (a["id"],))["c"]
        rows.append({"Title": a["title"], "Exam key": a["exam_key"], "Status": a["status"].title(),
                     "Minutes": a["duration_min"], "Enrolled": enr, "Submitted": sub, "Created": fmt_dt(a["created_at"])})
    st.dataframe(pd.DataFrame(rows), hide_index=True, use_container_width=True)


def page_create():
    st.subheader("Create an assessment")
    if ai_available():
        st.caption("AI question writing is available. Tick the box below to use it.")
    else:
        st.caption("The built-in question generator will be used (AI is not set up on this server).")

    with st.form("create_assessment"):
        c1, c2 = st.columns(2)
        title = c1.text_input("Assessment title *", placeholder="Photosynthesis - Unit Test")
        subject = c2.text_input("Subject", placeholder="Biology")
        files = st.file_uploader("Upload study material (PDF, Word, TXT, MD)", type=["pdf", "docx", "txt", "md"],
                                 accept_multiple_files=True,
                                 help="Leave empty to create a blank assessment and add questions by hand.")
        c1, c2, c3 = st.columns(3)
        n_q = c1.number_input("Number of questions", 1, 60, 10)
        difficulty = c2.selectbox("Difficulty level", ["Easy", "Medium", "Hard", "Mixed"], index=3)
        duration = c3.number_input("Timer (minutes)", 1, 300, 30)
        types = st.multiselect("Question types", QTYPES, default=QTYPES)
        c1, c2 = st.columns(2)
        pass_mark = c1.slider("Pass mark (%)", 10, 100, 50)
        max_warn = c2.number_input("Auto-submit after N cheating warnings (0 = never)", 0, 10, 3)
        key_mode = st.radio("Exam key", ["Auto-generate", "I will type my own"], horizontal=True)
        manual_key = st.text_input("Custom exam key (only if you chose to type your own)", placeholder="MATH-2025")
        use_ai = st.checkbox("Use AI to write the questions", value=ai_available(), disabled=not ai_available(),
                             help="Set up by the app administrator. No key needed.")
        go = st.form_submit_button("Create assessment ", type="primary", use_container_width=True)

    if not go:
        return
    if not title.strip():
        st.error("Please enter a title.")
        return
    if files and not types:
        st.error("Pick at least one question type.")
        return
    if key_mode == "I will type my own":
        key = re.sub(r"\s+", "", manual_key.upper())
        if not re.fullmatch(r"[A-Z0-9\-]{4,20}", key):
            st.error("Custom key must be 4-20 letters, numbers or dashes.")
            return
        if fetch_one("SELECT 1 FROM assessments WHERE exam_key=?", (key,)):
            st.error("That exam key is already used. Pick another.")
            return
    else:
        key = new_exam_key(title)

    questions, note = [], ""
    if files:
        with st.spinner("Reading files and writing questions..."):
            text = "\n\n".join(extract_text(f) for f in files)
            if len(text.strip()) < 200:
                st.error("Not enough readable text in the uploaded files (scanned PDFs need OCR first).")
                return
            if use_ai:
                questions = ai_generate(text, int(n_q), types, difficulty)
                if not questions:
                    note = "AI could not write the questions this time, so the built-in generator was used."
            if not questions:
                questions = local_generate(text, int(n_q), types, difficulty)
        if not questions:
            st.error("Could not build questions from this material. Try longer, text-rich files.")
            return
        questions = questions[:int(n_q)]

    aid = run("INSERT INTO assessments(teacher_id,title,subject,duration_min,exam_key,difficulty,pass_mark,"
              "max_warnings,status,sources,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)",
              (ss.teacher["id"], title.strip(), subject.strip(), int(duration), key, difficulty, pass_mark,
               int(max_warn), "open", ", ".join(f.name for f in files), time.time()))
    for q in questions:
        save_question(aid, q)
    st.success(f"Assessment created with {len(questions)} questions. Share this exam key with enrolled students:")
    st.markdown(f"<div class='keybox'>{html.escape(key)}</div>", unsafe_allow_html=True)
    if note:
        st.warning(note)
    st.info("Next: open **My Assessments** to review questions and enroll students.")


def page_students():
    st.subheader("Your students")
    st.caption("Each student has ONE unique code that no other student can share, and can use it across multiple assessments.")

    code_mode = st.radio(
        "How should student codes be assigned?",
        ["Automated format (e.g. Std001)", "Type codes manually"],
        horizontal=True,
        key="stu_code_mode"
    )

    if code_mode.startswith("Automated"):
        fmt = st.text_input(
            "Code format pattern",
            value=ss.get("stu_code_fmt", "Std001"),
            help="Example: Std001 generates Std001, Std002, Std003... Or use STU-001 or Std{n:03d}.",
            key="stu_code_fmt"
        )
        with st.form("add_students_auto", clear_on_submit=True):
            names = st.text_area("Add students (one name per line)", placeholder="Ada Obi\nTunde Bello")
            if st.form_submit_button("Add & generate codes", type="primary"):
                added = 0
                for nm in [n.strip() for n in names.splitlines() if n.strip()]:
                    code = new_student_code(fmt)
                    run("INSERT INTO students(teacher_id,name,code) VALUES(?,?,?)",
                        (ss.teacher["id"], nm, code))
                    added += 1
                if added:
                    st.success(f"Added {added} student(s) using format `{fmt}`.")
                else:
                    st.warning("Enter at least one name.")
    else:
        with st.form("add_students_manual", clear_on_submit=True):
            st.caption("Enter one student per line as: `Name, Code` (e.g. `Ada Obi, Std001`). Every code must be unique.")
            entries = st.text_area("Student name and unique code (one per line)", placeholder="Ada Obi, Std001\nTunde Bello, Std002")
            if st.form_submit_button("Add students with manual codes", type="primary"):
                lines = [ln.strip() for ln in entries.splitlines() if ln.strip()]
                if not lines:
                    st.warning("Enter at least one student name and code.")
                else:
                    parsed, seen_in_batch, errors = [], set(), []
                    for ln in lines:
                        if "," not in ln:
                            errors.append(f"Missing comma in: '{ln}' (use Name, Code).")
                            continue
                        nm, cd = [part.strip() for part in ln.split(",", 1)]
                        cd_clean = re.sub(r"\s+", "", cd)
                        if not nm or not re.fullmatch(r"[A-Za-z0-9_\-]{2,20}", cd_clean):
                            errors.append(f"Invalid name or code in: '{ln}' (use 2-20 letters/numbers/-/_).")
                            continue
                        cd_upper = cd_clean.upper()
                        if cd_upper in seen_in_batch:
                            errors.append(f"Duplicate code '{cd_clean}' entered more than once.")
                            continue
                        if fetch_one("SELECT 1 FROM students WHERE UPPER(code)=?", (cd_upper,)):
                            errors.append(f"Code '{cd_clean}' is already assigned to another student.")
                            continue
                        seen_in_batch.add(cd_upper)
                        parsed.append((nm, cd_clean))
                    if errors:
                        for err in errors:
                            st.error(err)
                    else:
                        for nm, cd_clean in parsed:
                            run("INSERT INTO students(teacher_id,name,code) VALUES(?,?,?)",
                                (ss.teacher["id"], nm, cd_clean))
                        st.success(f"Added {len(parsed)} student(s) with unique codes.")

    df = fetch_df("SELECT s.id, s.name AS Name, s.code AS Code, "
                  "(SELECT COUNT(*) FROM enrollments e WHERE e.student_id=s.id) AS Assessments "
                  "FROM students s WHERE s.teacher_id=? ORDER BY s.code, s.name", (ss.teacher["id"],))
    if df.empty:
        st.info("No students yet.")
        return
    st.dataframe(df.drop(columns="id"), hide_index=True, use_container_width=True)
    st.download_button("Download roster (CSV)", df.drop(columns="id").to_csv(index=False), "grade_up_students.csv")
    with st.expander("Remove a student"):
        pick = st.selectbox("Student", df["id"], format_func=lambda i: f"{df.set_index('id').loc[i, 'Name']} "
                                                                        f"({df.set_index('id').loc[i, 'Code']})")
        if st.button("Delete student and their results"):
            run("DELETE FROM students WHERE id=?", (int(pick),))
            st.rerun()


def pick_assessment(label="Choose assessment", key="pick"):
    asms = my_assessments()
    if not asms:
        st.info("Create an assessment first.")
        return None
    idx = st.selectbox(label, range(len(asms)), key=key,
                       format_func=lambda i: f"{asms[i]['title']}  ·  {asms[i]['exam_key']}")
    return asms[idx]


def page_manage():
    st.subheader("Manage assessments")
    a = pick_assessment()
    if not a:
        return
    st.markdown(f"<div class='keybox'>Exam key: {html.escape(a['exam_key'])}</div>", unsafe_allow_html=True)
    tab_set, tab_q, tab_e = st.tabs(["Settings", "Questions", "Enrolled students"])

    with tab_set:
        with st.form(f"settings_{a['id']}"):
            c1, c2, c3, c4 = st.columns(4)
            dur = c1.number_input("Timer (min)", 1, 300, a["duration_min"])
            pm = c2.slider("Pass mark %", 10, 100, a["pass_mark"])
            mw = c3.number_input("Auto-submit warnings (0=never)", 0, 10, a["max_warnings"])
            status = c4.selectbox("Status", ["open", "closed"], index=0 if a["status"] == "open" else 1)
            if st.form_submit_button("Save settings"):
                run("UPDATE assessments SET duration_min=?, pass_mark=?, max_warnings=?, status=? WHERE id=?",
                    (int(dur), pm, int(mw), status, a["id"]))
                st.success("Saved.")
        st.caption(f"Created {fmt_dt(a['created_at'])} · Sources: {a['sources'] or 'none'}")
        if st.checkbox("I want to delete this assessment and all its results", key=f"delc_{a['id']}"):
            if st.button("Delete assessment"):
                run("DELETE FROM assessments WHERE id=?", (a["id"],))
                st.rerun()

    with tab_q:
        qs = load_questions(a["id"])
        st.write(f"**{len(qs)} questions** · total points: {sum(q['points'] for q in qs)}")
        for i, q in enumerate(qs, 1):
            with st.expander(f"Q{i} · {q['qtype']} · {q['difficulty']} · {q['topic']}"):
                st.write(q["text"])
                for o in q["options"] if q["qtype"] == "Multiple choice" else []:
                    st.write(f"**{o}** (correct answer)" if o == q["answer"] else o)
                if q["qtype"] != "Multiple choice":
                    st.write(f"**Answer:** {q['answer']}")
                if q["explanation"]:
                    st.caption(q["explanation"])
                if st.button("Delete question", key=f"dq_{q['id']}"):
                    run("DELETE FROM questions WHERE id=?", (q["id"],))
                    st.rerun()
        st.markdown("##### Add a question manually")
        with st.form(f"addq_{a['id']}", clear_on_submit=True):
            c1, c2, c3 = st.columns(3)
            qt = c1.selectbox("Type", QTYPES)
            dif = c2.selectbox("Difficulty", LEVELS, index=1)
            pts = c3.number_input("Points", 1, 20, 1)
            topic = st.text_input("Topic", value="General")
            text = st.text_area("Question text")
            opts = st.text_area("Options (Multiple choice only, one per line)")
            ans = st.text_input("Correct answer (for True/False type True or False; for short answer use | for "
                                "alternatives)")
            if st.form_submit_button("Add question"):
                olist = [o.strip() for o in opts.splitlines() if o.strip()]
                if qt == "True/False":
                    olist, ans = ["True", "False"], ("True" if ans.strip().lower().startswith("t") else "False")
                if qt == "Short answer":
                    olist = []
                if not text.strip() or not ans.strip():
                    st.error("Question text and answer are required.")
                elif qt == "Multiple choice" and (len(olist) < 2 or ans.strip() not in olist):
                    st.error("Give 2+ options and make the answer match one of them exactly.")
                else:
                    save_question(a["id"], {"qtype": qt, "text": text.strip(), "options": olist, "answer": ans.strip(),
                                            "topic": topic.strip() or "General", "difficulty": dif, "points": int(pts),
                                            "explanation": ""})
                    st.rerun()

    with tab_e:
        roster = fetch("SELECT * FROM students WHERE teacher_id=? ORDER BY name", (ss.teacher["id"],))
        enrolled_ids = {r["student_id"] for r in fetch("SELECT student_id FROM enrollments WHERE assessment_id=?",
                                                       (a["id"],))}
        available = [s for s in roster if s["id"] not in enrolled_ids]
        c1, c2 = st.columns([3, 1])
        chosen = c1.multiselect("Enroll students", available, format_func=lambda s: f"{s['name']} ({s['code']})",
                                key=f"enr_{a['id']}")
        if c1.button("Enroll selected"):
            for s in chosen:
                run("INSERT OR IGNORE INTO enrollments VALUES(?,?)", (a["id"], s["id"]))
            st.rerun()
        if c2.button("Enroll everyone", disabled=not available):
            for s in available:
                run("INSERT OR IGNORE INTO enrollments VALUES(?,?)", (a["id"], s["id"]))
            st.rerun()
        rows = fetch("""SELECT s.id, s.name, s.code, at.started_at, at.submitted_at, at.id AS att
                        FROM enrollments e JOIN students s ON s.id=e.student_id
                        LEFT JOIN attempts at ON at.student_id=s.id AND at.assessment_id=e.assessment_id
                        WHERE e.assessment_id=? ORDER BY s.name""", (a["id"],))
        if rows:
            st.dataframe(pd.DataFrame([{"Name": r["name"], "Code": r["code"],
                                        "Status": "Submitted" if r["submitted_at"] else
                                        "In progress" if r["started_at"] else "Not started"} for r in rows]),
                         hide_index=True, use_container_width=True)
            c1, c2 = st.columns(2)
            rem = c1.multiselect("Remove from assessment", rows, format_func=lambda r: f"{r['name']} ({r['code']})",
                                 key=f"rem_{a['id']}")
            if c1.button("Remove selected"):
                for r in rem:
                    run("DELETE FROM attempts WHERE assessment_id=? AND student_id=?", (a["id"], r["id"]))
                    run("DELETE FROM enrollments WHERE assessment_id=? AND student_id=?", (a["id"], r["id"]))
                st.rerun()
            retake = c2.multiselect("Allow retake (erases their attempt)", [r for r in rows if r["att"]],
                                    format_func=lambda r: f"{r['name']} ({r['code']})", key=f"ret_{a['id']}")
            if c2.button("Reset attempts"):
                for r in retake:
                    run("DELETE FROM attempts WHERE id=?", (r["att"],))
                st.rerun()
        else:
            st.info("No students enrolled yet.")


# --------------------------------------------------------------------------- #
# Analytics
# --------------------------------------------------------------------------- #
def acc(df, by):
    g = df.groupby(by).agg(earned=("earned", "sum"), possible=("points", "sum"))
    return (g.earned / g.possible.replace(0, 1) * 100).round(1)


def names_list(idx, vals=None):
    return ", ".join(f"{i} ({vals[i]:.0f}%)" if vals is not None else str(i) for i in idx)


def class_suggestions(df, att, pass_mark):
    tips = []
    topic = acc(df, "topic").sort_values()
    strong, weak = topic[topic >= 75], topic[topic < 50]
    mid = topic[(topic >= 50) & (topic < 75)]
    if len(strong):
        tips.append(f"**Strengths:** the class is secure on {names_list(strong.index, strong)}. "
                    "Use these as confident starting points or let strong students peer-tutor.")
    if len(mid):
        tips.append(f"**Reinforce:** {names_list(mid.index, mid)} are partly understood. "
                    "A short recap or mixed practice questions should lift them.")
    if len(weak):
        tips.append(f"**Re-teach:** {names_list(weak.index, weak)} need attention. Try a different explanation, "
                    "worked examples or a hands-on activity, then re-test.")
    avg = att.pct.mean()
    if avg < pass_mark:
        tips.append(f"The class average ({avg:.0f}%) is below the pass mark ({pass_mark}%). Consider a revision "
                    "session before moving to new content.")
    low = att[att.pct < pass_mark]
    if len(low):
        tips.append(f"**{len(low)} student(s) below the pass mark** ({', '.join(low.code)}). Offer small-group support.")
    d = acc(df, "difficulty")
    if "Easy" in d and "Hard" in d and d["Easy"] - d["Hard"] > 30:
        tips.append("Big gap between Easy and Hard questions: students know the basics but struggle to apply "
                    "them. Add application and reasoning practice.")
    t = acc(df, "qtype")
    if len(t) > 1 and t.max() - t.min() > 20:
        tips.append(f"Performance is weakest on **{t.idxmin()}** questions ({t.min():.0f}% vs {t.max():.0f}% on "
                    f"{t.idxmax()}). Practise this format in class.")
    hardq = df.groupby("qid").is_correct.mean()
    n_hard = int((hardq < 0.3).sum())
    if n_hard:
        tips.append(f"{n_hard} question(s) were answered correctly by under 30% of students. Re-teach the idea "
                    "or check the wording for ambiguity.")
    if (att.violations > 0).any():
        tips.append(f"{int((att.violations > 0).sum())} student(s) triggered integrity warnings. Review them in "
                    "the table below.")
    return tips


def student_suggestions(df_s, df_c, row, class_avg, pass_mark, duration_min):
    tips = []
    ts, tc = acc(df_s, "topic"), acc(df_c, "topic")
    cmp = pd.DataFrame({"s": ts, "c": tc}).dropna()
    weak = cmp[(cmp.s < 50) | (cmp.s < cmp.c - 15)].sort_values("s")
    strong = cmp[cmp.s >= 80]
    if len(strong):
        tips.append(f"**Strong in:** {', '.join(strong.index)}. Praise this and consider stretch tasks.")
    if len(weak):
        tips.append(f"**Needs improvement in:** {names_list(weak.index, weak.s)}. Assign targeted practice and "
                    "revisit the notes on these topics.")
    t = acc(df_s, "qtype")
    if len(t) > 1 and t.max() - t.min() > 25:
        tips.append(f"Does much better on {t.idxmax()} than on {t.idxmin()} questions. Practise recalling answers "
                    "without options if short answer is the weak area.")
    if row.pct < pass_mark:
        tips.append(f"Below the pass mark ({row.pct:.0f}% vs {pass_mark}%). Schedule a one-to-one check-in.")
    elif row.pct > class_avg + 10:
        tips.append("Well above the class average. Offer enrichment or a peer-mentor role.")
    mins = (row.submitted_at - row.started_at) / 60
    if mins < duration_min * 0.25 and row.pct < pass_mark:
        tips.append("Finished very quickly with a low score. Encourage reading questions carefully and using "
                    "the available time.")
    if row.violations:
        tips.append(f"{int(row.violations)} integrity warning(s) were recorded (tab switching/focus loss).")
    return tips or ["Balanced performance across topics. Keep practising mixed questions."]


def ai_tips(summary):
    out = llm("You are advising a teacher. Based on this assessment result summary, give 5 specific, practical "
                 "teaching suggestions (short bullet list, no preamble):\n\n" + summary, max_tokens=900)
    return out


def page_analytics():
    st.subheader("Analytics")
    a = pick_assessment(key="an_pick")
    if not a:
        return
    att = fetch_df("SELECT a.*, s.name, s.code FROM attempts a JOIN students s ON s.id=a.student_id "
                   "WHERE a.assessment_id=? AND a.submitted_at IS NOT NULL", (a["id"],))
    if att.empty:
        st.info("No submissions yet. Analytics appear as soon as students finish.")
        return
    att["pct"] = (att.score / att.total.replace(0, 1) * 100).round(1)
    df = fetch_df("""SELECT a.id attempt_id, s.id student_id, s.name, s.code, q.id qid, q.text, q.qtype, q.topic,
                     q.difficulty, q.points, q.answer, an.response, an.is_correct, an.earned
                     FROM answers an JOIN attempts a ON a.id=an.attempt_id JOIN students s ON s.id=a.student_id
                     JOIN questions q ON q.id=an.question_id
                     WHERE a.assessment_id=? AND a.submitted_at IS NOT NULL""", (a["id"],))
    enrolled = fetch_one("SELECT COUNT(*) c FROM enrollments WHERE assessment_id=?", (a["id"],))["c"]
    view = st.radio("View", ["Whole class", "Individual student (by code)"], horizontal=True)

    if view == "Whole class":
        c = st.columns(5)
        c[0].metric("Submitted", f"{len(att)} / {enrolled}")
        c[1].metric("Class average", f"{att.pct.mean():.1f}%")
        c[2].metric("Highest", f"{att.pct.max():.0f}%")
        c[3].metric("Lowest", f"{att.pct.min():.0f}%")
        c[4].metric("Pass rate", f"{(att.pct >= a['pass_mark']).mean() * 100:.0f}%")

        l, r = st.columns(2)
        with l:
            st.markdown("##### Score distribution")
            bins = pd.cut(att.pct, [-1, 39, 49, 59, 69, 79, 89, 100],
                          labels=["<40", "40-49", "50-59", "60-69", "70-79", "80-89", "90+"])
            st.bar_chart(bins.value_counts(sort=False).rename("Students"), color="#00A896")
        with r:
            st.markdown("##### Accuracy by topic (%)")
            st.bar_chart(acc(df, "topic").sort_values().rename("Accuracy %"), color="#00A896")
        l, r = st.columns(2)
        with l:
            st.markdown("##### By difficulty (%)")
            st.bar_chart(acc(df, "difficulty").reindex([x for x in LEVELS if x in set(df.difficulty)]).rename("Accuracy %"), color="#F5A623")
        with r:
            st.markdown("##### By question type (%)")
            st.bar_chart(acc(df, "qtype").rename("Accuracy %"), color="#00A896")

        st.markdown("##### Hardest questions")
        hq = df.groupby(["qid", "text", "topic"]).is_correct.mean().mul(100).round(0).reset_index()
        hq = hq.sort_values("is_correct").head(5)
        hq["text"] = hq.text.str.slice(0, 110)
        st.dataframe(hq.rename(columns={"text": "Question", "topic": "Topic", "is_correct": "% correct"})
                     .drop(columns="qid"), hide_index=True, use_container_width=True)

        st.markdown("##### Suggestions for the class")
        tips = class_suggestions(df, att, a["pass_mark"])
        for t in tips:
            st.markdown(f"<div class='tip'>{t}</div>", unsafe_allow_html=True)
        if ai_available() and st.button("Get AI-written suggestions"):
            topics = acc(df, "topic")
            summary = (f"Assessment: {a['title']}. Average {att.pct.mean():.0f}%, pass mark {a['pass_mark']}%. "
                       f"Topic accuracy: {topics.to_dict()}. Difficulty accuracy: {acc(df, 'difficulty').to_dict()}.")
            res = ai_tips(summary)
            st.markdown(res or "AI is unavailable right now. Try again later.")

        st.markdown("##### Student results")
        tab = att.assign(Minutes=((att.submitted_at - att.started_at) / 60).round(1))
        tab = tab.sort_values("pct", ascending=False)[["name", "code", "pct", "Minutes", "violations", "auto_submitted"]]
        tab["auto_submitted"] = tab.auto_submitted.map({0: "", 1: "Yes"})
        st.dataframe(tab.rename(columns={"name": "Name", "code": "Code", "pct": "Score %", "violations": "Warnings",
                                         "auto_submitted": "Auto-submitted"}), hide_index=True, use_container_width=True)
        st.download_button("Download results (CSV)", tab.to_csv(index=False), f"{a['exam_key']}_results.csv")
    else:
        code = st.selectbox("Student code", sorted(att.code), format_func=lambda c: f"{c} — "
                            f"{att.set_index('code').loc[c, 'name']}")
        row = att[att.code == code].iloc[0]
        ds = df[df.code == code]
        rank = int((att.pct > row.pct).sum()) + 1
        c = st.columns(4)
        c[0].metric("Student", row["name"])
        c[1].metric("Score", f"{row.pct:.0f}%", f"{row.pct - att.pct.mean():+.0f}% vs class")
        c[2].metric("Rank", f"{rank} of {len(att)}")
        c[3].metric("Warnings", int(row.violations))
        st.markdown("##### Topic accuracy: student vs class (%)")
        cmp = pd.DataFrame({"This student": acc(ds, "topic"), "Class average": acc(df, "topic")}).fillna(0)
        st.bar_chart(cmp, color=["#00A896", "#F5A623"])
        st.markdown("##### Suggestions for this student")
        for t in student_suggestions(ds, df, row, att.pct.mean(), a["pass_mark"], a["duration_min"]):
            st.markdown(f"<div class='tip'>{t}</div>", unsafe_allow_html=True)
        if ai_available() and st.button("Get AI-written suggestions"):
            summary = (f"Student scored {row.pct:.0f}% (class avg {att.pct.mean():.0f}%). Topic accuracy: "
                       f"{acc(ds, 'topic').to_dict()}. Class topic accuracy: {acc(df, 'topic').to_dict()}.")
            st.markdown(ai_tips(summary) or "AI is unavailable right now. Try again later.")
        st.markdown("##### Questions answered incorrectly")
        wrong = ds[ds.is_correct == 0][["text", "topic", "response", "answer"]]
        if wrong.empty:
            st.success("Perfect score. Nothing to review!")
        else:
            st.dataframe(wrong.rename(columns={"text": "Question", "topic": "Topic", "response": "Student answer",
                                               "answer": "Correct answer"}), hide_index=True, use_container_width=True)


# --------------------------------------------------------------------------- #
# Student portal
# --------------------------------------------------------------------------- #
def student_portal():
    stu = ss.student
    a = fetch_one("SELECT * FROM assessments WHERE id=?", (ss.aid,))
    with st.sidebar:
        st.markdown(f"## Grade Up\n**{html.escape(stu['name'])}**\n\nCode: `{stu['code']}`")
        if st.button("Exit", use_container_width=True):
            ss.clear()
            st.rerun()
    hero(sub=f"{html.escape(a['title'])}")
    att = fetch_one("SELECT * FROM attempts WHERE assessment_id=? AND student_id=?", (a["id"], stu["id"]))
    questions = load_questions(a["id"])
    if att and att["submitted_at"]:
        return student_result(a, att, questions)
    if not att:
        return student_intro(a, stu, questions)
    return student_exam(a, att, questions)


def student_intro(a, stu, questions):
    st.markdown(f"""<div class='card'><h3>Before you start</h3>
    <ul><li><b>{len(questions)}</b> questions · <b>{a['duration_min']} minutes</b> · pass mark <b>{a['pass_mark']}%</b></li>
    <li>The timer starts when you press Start and cannot be paused.</li>
    <li>Copy, paste, right-click and shortcuts are disabled.</li>
    <li><b>Do not switch tabs or windows.</b> Each time you do, you get a warning that your teacher can see
    {f"; after {a['max_warnings']} warnings your exam is submitted automatically" if a['max_warnings'] else ""}.</li>
    <li>Questions appear in a different order for each student.</li>
    <li>You have one attempt.</li></ul></div>""", unsafe_allow_html=True)
    if not questions:
        st.warning("This assessment has no questions yet.")
        return
    if st.button("Start assessment", type="primary"):
        run("INSERT OR IGNORE INTO attempts(assessment_id,student_id,started_at) VALUES(?,?,?)",
            (a["id"], stu["id"], time.time()))
        st.rerun()


@st.fragment(run_every=1)
def timer_box(end_ts):
    rem = int(end_ts - time.time())
    if rem <= 0:
        ss["time_up"] = True
        st.rerun()
    h, rest = divmod(rem, 3600)
    m, s = divmod(rest, 60)
    cls = "timer low" if rem < 60 else "timer"
    st.markdown(f"<div class='{cls}'>{h:02d}:{m:02d}:{s:02d}</div>", unsafe_allow_html=True)


def finish(att, questions, auto=False):
    responses = {q["id"]: ss.get(f"ans_{q['id']}") for q in questions}
    grade_attempt(att, questions, responses, auto)
    for k in ["time_up", "confirm_submit"]:
        ss.pop(k, None)
    st.rerun()


def shuffled_for(att, questions):
    """Same questions for everyone, but a different (stable) order, and MCQ options order, per student."""
    rnd = random.Random(f"gradeup-{att['id']}-{att['student_id']}")
    qs = [dict(q) for q in questions]
    rnd.shuffle(qs)
    for q in qs:
        if q["qtype"] == "Multiple choice":
            opts = list(q["options"])
            rnd.shuffle(opts)
            q["options"] = opts
    return qs


def student_exam(a, att, questions):
    questions = shuffled_for(att, questions)
    end_ts = att["started_at"] + a["duration_min"] * 60
    max_w = a["max_warnings"] or 0

    # Anti-cheat guard (returns the number of warnings counted in the browser)
    v = _guard(start=att["violations"], max_warnings=max_w, key=f"guard_{att['id']}", default=0)
    if v and v > att["violations"]:
        run("UPDATE attempts SET violations=? WHERE id=?", (int(v), att["id"]))
        att["violations"] = int(v)
        if max_w and v >= max_w:
            finish(att, questions, auto=True)

    if time.time() >= end_ts or ss.get("time_up"):
        finish(att, questions, auto=True)

    with st.container(key="timerbar"):
        c1, c2 = st.columns([1, 2])
        with c1:
            timer_box(end_ts)
        answered = sum(1 for q in questions if ss.get(f"ans_{q['id']}") not in (None, ""))
        with c2:
            st.progress(answered / len(questions), text=f"{answered} of {len(questions)} answered")
    if att["violations"]:
        st.warning(f"Integrity warnings so far: {att['violations']}" + (f" of {max_w}" if max_w else ""))

    for i, q in enumerate(questions, 1):
        st.markdown(f"<div class='card'><b>Q{i}.</b> {html.escape(q['text'])}<br>"
                    f"<small>{q['qtype']} · {q['points']} pt</small></div>", unsafe_allow_html=True)
        key = f"ans_{q['id']}"
        if q["qtype"] == "Short answer":
            st.text_input("Your answer", key=key, label_visibility="collapsed", placeholder="Type your answer")
        else:
            st.radio("Choose one", q["options"], index=None, key=key, label_visibility="collapsed")

    if not ss.get("confirm_submit"):
        if st.button("Submit assessment", type="primary"):
            ss.confirm_submit = True
            st.rerun()
    else:
        st.warning("Submit now? You cannot change your answers afterwards.")
        c1, c2, _ = st.columns([1, 1, 3])
        if c1.button("Yes, submit", type="primary"):
            finish(att, questions)
        if c2.button("Keep working"):
            ss.confirm_submit = False
            st.rerun()


def student_result(a, att, questions):
    pct = att["score"] / (att["total"] or 1) * 100
    passed = pct >= a["pass_mark"]
    st.markdown(f"<div class='card'><h2>{'Well done!' if passed else 'Keep going!'}</h2>"
                f"<p>You scored <b>{att['score']:.0f} / {att['total']:.0f}</b> ({pct:.0f}%). "
                f"Pass mark: {a['pass_mark']}%.</p></div>", unsafe_allow_html=True)
    if att["auto_submitted"]:
        st.info("Your assessment was submitted automatically (time ran out or warning limit reached).")
    rows = fetch("""SELECT q.id, q.text, q.topic, q.answer, q.explanation, an.response, an.is_correct
                    FROM answers an JOIN questions q ON q.id=an.question_id WHERE an.attempt_id=? ORDER BY q.id""",
                 (att["id"],))
    pos = {q["id"]: i for i, q in enumerate(shuffled_for(att, questions))}
    rows.sort(key=lambda r: pos.get(r["id"], 0))  # review in the order the student saw
    if rows:
        df = pd.DataFrame(rows)
        by = df.groupby("topic").is_correct.mean().mul(100).round(0)
        st.markdown("##### Your strengths by topic (%)")
        st.bar_chart(by.rename("Correct %"), color="#00A896")
        st.markdown("##### Review")
        for i, r in enumerate(rows, 1):
            status = "Correct" if r["is_correct"] else "Incorrect"
            with st.expander(f"Q{i} · {status} · {r['topic']}"):
                st.write(r["text"])
                st.write(f"**Your answer:** {r['response'] or '(blank)'}")
                if not r["is_correct"]:
                    st.write(f"**Correct answer:** {r['answer']}")
                if r["explanation"]:
                    st.caption(r["explanation"])


# --------------------------------------------------------------------------- #
def main():
    init_db()
    st.markdown(CSS, unsafe_allow_html=True)
    if hasattr(st, "iframe"):  # newer Streamlit
        st.iframe(THEME_JS, height=1)
    else:
        components.html(THEME_JS, height=0)
    if LOGO:
        st.logo(LOGO)
    role = ss.get("role")
    if role == "teacher":
        teacher_portal()
    elif role == "student":
        student_portal()
    else:
        landing()


main()