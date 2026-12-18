import os, io, json, sqlite3, csv, datetime
from functools import wraps
import numpy as np, soundfile as sf
from flask import Flask, request, jsonify, session, Response
from werkzeug.security import generate_password_hash as gph, check_password_hash as cph
from resemblyzer import VoiceEncoder, preprocess_wav

app = Flask(__name__, static_folder="static", static_url_path="")
app.secret_key = os.environ.get("SECRET_KEY", "change-me-in-production")
DB = os.environ.get("DB_PATH", "attendance.db")
THRESHOLD = float(os.environ.get("MATCH_THRESHOLD", "0.75"))
DUP = float(os.environ.get("DUPLICATE_THRESHOLD", "0.85"))
enc = VoiceEncoder("cpu")

def db():
    c = sqlite3.connect(DB); c.row_factory = sqlite3.Row; return c

with db() as c:
    c.executescript("""
    create table if not exists faculty(id integer primary key, user text unique, pw text);
    create table if not exists classes(id integer primary key, fid int, name text);
    create table if not exists stu(id integer primary key, roll text unique, name text, pw text, emb text default '[]');
    create table if not exists enr(cid int, sid int, unique(cid,sid));
    create table if not exists sessions(id integer primary key, cid int, day text, marks text);""")

def login_required(f):
    @wraps(f)
    def w(*a, **k):
        if "fid" not in session: return jsonify(error="Login required"), 401
        return f(*a, **k)
    return w

def own_class(cid):
    with db() as c:
        return c.execute("select * from classes where id=? and fid=?", (cid, session["fid"])).fetchone()

def own_student(sid):
    with db() as c:
        return c.execute("select s.* from stu s join enr e on e.sid=s.id join classes k on k.id=e.cid where s.id=? and k.fid=?", (sid, session["fid"])).fetchone()

def student_required(f):
    @wraps(f)
    def w(*a, **k):
        if "sid" not in session: return jsonify(error="Student login required"), 401
        return f(*a, **k)
    return w

def embed(data):
    x, sr = sf.read(io.BytesIO(data))
    if x.ndim > 1: x = x.mean(axis=1)
    w = preprocess_wav(x.astype(np.float32), source_sr=sr)
    if len(w) < 8000: raise ValueError("Too short or too quiet")
    return enc.embed_utterance(w)

@app.get("/")
def home(): return app.send_static_file("index.html")

@app.post("/api/auth")
def auth():
    d = request.json; u, p = d.get("user", "").strip(), d.get("pass", ""); session.clear()
    with db() as c:
        r = c.execute("select * from faculty where user=?", (u,)).fetchone()
        if d.get("register"):
            if r or not u or len(p) < 6: return jsonify(error="Username taken or password under 6 characters"), 400
            cur = c.execute("insert into faculty(user,pw) values(?,?)", (u, gph(p))); session["fid"] = cur.lastrowid
        else:
            if not r or not cph(r["pw"], p): return jsonify(error="Wrong username or password"), 401
            session["fid"] = r["id"]
    return jsonify(ok=True)

@app.post("/api/logout")
def logout(): session.clear(); return jsonify(ok=True)

@app.get("/api/me")
def me(): return jsonify(ok=("fid" in session or "sid" in session), role="fac" if "fid" in session else "stu")

@app.route("/api/classes", methods=["GET", "POST"])
@login_required
def classes():
    with db() as c:
        if request.method == "POST":
            c.execute("insert into classes(fid,name) values(?,?)", (session["fid"], request.json["name"]))
        return jsonify([dict(r) for r in c.execute("select id,name from classes where fid=?", (session["fid"],))])

@app.get("/api/classes/<int:cid>/students")
@login_required
def students(cid):
    if not own_class(cid): return jsonify(error="Not found"), 404
    with db() as c:
        rows = c.execute("select s.id,s.roll,s.name,s.emb from stu s join enr e on e.sid=s.id where e.cid=? order by s.roll", (cid,)).fetchall()
    return jsonify([dict(id=r["id"], roll=r["roll"], name=r["name"], samples=len(json.loads(r["emb"]))) for r in rows])

@app.post("/api/student/auth")
def student_auth():
    d = request.json; roll = d.get("roll", "").strip().upper(); p = d.get("pass", ""); session.clear()
    with db() as c:
        r = c.execute("select * from stu where roll=?", (roll,)).fetchone()
        if d.get("register"):
            name = d.get("name", "").strip()
            if r: return jsonify(error="This roll number is already registered. Please login."), 400
            if not roll or not name or len(p) < 6: return jsonify(error="Roll number, name and a 6+ character password are required"), 400
            session["sid"] = c.execute("insert into stu(roll,name,pw) values(?,?,?)", (roll, name, gph(p))).lastrowid
        else:
            if not r or not cph(r["pw"], p): return jsonify(error="Wrong roll number or password"), 401
            session["sid"] = r["id"]
    return jsonify(ok=True)

@app.get("/api/public/classes")
def public_classes():
    with db() as c:
        return jsonify([dict(r) for r in c.execute("select k.id,k.name,f.user as fac from classes k join faculty f on f.id=k.fid order by f.user,k.name")])

@app.get("/api/student/me")
@student_required
def student_me():
    with db() as c:
        s = c.execute("select roll,name,emb from stu where id=?", (session["sid"],)).fetchone()
        cl = c.execute("select f.user||' - '||k.name as n from enr e join classes k on k.id=e.cid join faculty f on f.id=k.fid where e.sid=?", (session["sid"],)).fetchall()
    return jsonify(roll=s["roll"], name=s["name"], samples=len(json.loads(s["emb"])), classes=[r["n"] for r in cl])

@app.post("/api/student/join")
@student_required
def student_join():
    with db() as c:
        if not c.execute("select 1 from classes where id=?", (request.json["cid"],)).fetchone(): return jsonify(error="Class not found"), 404
        c.execute("insert or ignore into enr(cid,sid) values(?,?)", (request.json["cid"], session["sid"]))
    return jsonify(ok=True)

@app.post("/api/student/enroll")
@student_required
def student_enroll():
    try: e = embed(request.data)
    except Exception as ex: return jsonify(error=str(ex)), 400
    e = e / np.linalg.norm(e)
    with db() as c:
        for o in c.execute("select emb from stu where id!=?", (session["sid"],)).fetchall():
            embs = json.loads(o["emb"])
            if embs:
                t = np.mean(embs, axis=0); t /= np.linalg.norm(t)
                if float(np.dot(e, t)) >= DUP: return jsonify(error="This voice matches another roll number. Each student must record their own voice."), 400
        embs = json.loads(c.execute("select emb from stu where id=?", (session["sid"],)).fetchone()["emb"])
        embs = [] if len(embs) >= 3 else embs; embs.append(e.tolist())
        c.execute("update stu set emb=? where id=?", (json.dumps(embs), session["sid"]))
    return jsonify(samples=len(embs))

@app.post("/api/verify/<int:sid>")
@login_required
def verify(sid):
    s = own_student(sid)
    if not s: return jsonify(error="Not found"), 404
    embs = json.loads(s["emb"])
    if not embs: return jsonify(error="Voice not enrolled"), 400
    try: e = embed(request.data)
    except Exception as ex: return jsonify(error=str(ex)), 400
    t = np.mean(embs, axis=0); t /= np.linalg.norm(t)
    score = float(np.dot(e / np.linalg.norm(e), t))
    return jsonify(score=round(score, 3), match=score >= THRESHOLD)

@app.route("/api/classes/<int:cid>/sessions", methods=["GET", "POST"])
@login_required
def sessions(cid):
    if not own_class(cid): return jsonify(error="Not found"), 404
    with db() as c:
        if request.method == "POST":
            c.execute("insert into sessions(cid,day,marks) values(?,?,?)", (cid, datetime.datetime.now().strftime("%Y-%m-%d %H:%M"), json.dumps(request.json["marks"])))
        ss = c.execute("select id,day,marks from sessions where cid=? order by id", (cid,)).fetchall()
        st = c.execute("select s.roll,s.name from stu s join enr e on e.sid=s.id where e.cid=? order by s.roll", (cid,)).fetchall()
    M = [json.loads(x["marks"]) for x in ss]
    rep = [dict(roll=s["roll"], name=s["name"], pct=round(100 * sum(m.get(s["roll"]) == "P" for m in M) / len(M)) if M else 0) for s in st]
    return jsonify(sessions=len(M), report=rep)

@app.get("/api/classes/<int:cid>/csv")
@login_required
def export(cid):
    if not own_class(cid): return jsonify(error="Not found"), 404
    with db() as c:
        ss = c.execute("select day,marks from sessions where cid=? order by id", (cid,)).fetchall()
        st = c.execute("select s.roll,s.name from stu s join enr e on e.sid=s.id where e.cid=? order by s.roll", (cid,)).fetchall()
    out = io.StringIO(); w = csv.writer(out); w.writerow(["Roll", "Name"] + [s["day"] for s in ss])
    for s in st: w.writerow([s["roll"], s["name"]] + [json.loads(x["marks"]).get(s["roll"], "A") for x in ss])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-Disposition": "attachment; filename=attendance.csv"})

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=int(os.environ.get("PORT", 5000)))
