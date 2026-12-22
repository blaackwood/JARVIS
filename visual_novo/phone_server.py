# Servidor local do universo para o iPhone (mesma rede Wi-Fi). Somente leitura.
import json, os, re, secrets, socket, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
MEM = os.path.join(os.path.dirname(HERE), "memory")
PORT = 8765
_CFG = os.path.join(HERE, "galaxy_prefs.json")
HTML = os.path.join(HERE, "galaxia_mobile.html")
_started = False

def _token():
    try:
        d = json.load(open(_CFG))
    except Exception:
        d = {}
    if not d.get("phone_token"):
        d["phone_token"] = secrets.token_urlsafe(9)
        json.dump(d, open(_CFG, "w"))
    return d["phone_token"]

def build():
    groups, mems = [], []
    def grp(i, n):
        if not any(g["id"] == i for g in groups):
            groups.append({"id": i, "name": n})
    try:
        lt = json.load(open(os.path.join(MEM, "long_term.json"), encoding="utf-8"))
        for cat, sub in lt.items():
            if not isinstance(sub, dict):
                continue
            for k, v in sub.items():
                if not isinstance(v, dict) or not v.get("value"):
                    continue
                grp(cat, cat.capitalize())
                mems.append({"id": "lt:%s:%s" % (cat, k), "group": cat, "title": k.replace("_", " "),
                             "text": str(v["value"]), "date": str(v.get("updated_at", ""))[:10]})
    except Exception:
        pass
    try:
        sec, buf = None, []
        def flush():
            if sec and "".join(buf).strip():
                grp("dossie", "Dossiê")
                mems.append({"id": "d:%d" % len(mems), "group": "dossie", "title": sec, "text": "\n".join(buf).strip()})
        for ln in open(os.path.join(MEM, "user_profile_dossier.md"), encoding="utf-8"):
            if ln.startswith("## "):
                flush(); sec, buf = ln[3:].strip(), []
            elif sec:
                buf.append(ln.rstrip())
        flush()
    except Exception:
        pass
    try:
        rows = [json.loads(l) for l in open(os.path.join(MEM, "conversations", "history.jsonl"), encoding="utf-8") if l.strip()]
        for i, e in enumerate(rows[-200:]):
            t = str(e.get("text", "")).strip()
            if t:
                grp("conversas", "Conversas")
                mems.append({"id": "c:%d" % i, "group": "conversas", "title": t[:60], "text": t,
                             "date": str(e.get("timestamp", ""))[:10]})
    except Exception:
        pass
    # constelacoes: liga cada memoria a duas vizinhas do mesmo grupo
    by = {}
    for m in mems:
        by.setdefault(m["group"], []).append(m)
    for L in by.values():
        for i, m in enumerate(L):
            m["links"] = [L[(i + 1) % len(L)]["id"]] if len(L) > 1 else []
    return {"groups": groups, "memories": mems}

class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass
    def do_GET(self):
        m = re.match(r"^/([\w-]+)/(memories\.json)?$", self.path.split("?")[0])
        if not m or m.group(1) != _token():
            self.send_error(404); return
        try:
            if m.group(2):
                body, ct = json.dumps(build(), ensure_ascii=False).encode(), "application/json; charset=utf-8"
            else:
                body, ct = open(HTML, "rb").read(), "text/html; charset=utf-8"
        except Exception:
            self.send_error(500); return
        self.send_response(200)
        self.send_header("Content-Type", ct); self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1)); return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()

def url():
    return "http://%s:%d/%s/" % (lan_ip(), PORT, _token())

def start():
    global _started
    if _started:
        return
    _started = True
    try:
        srv = ThreadingHTTPServer(("0.0.0.0", PORT), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        open(os.path.join(HERE, 'phone_url.txt'), 'w').write(url() + '\n')
    except Exception as ex:
        print("phone_server:", ex)

if __name__ == "__main__":
    start(); print(url()); threading.Event().wait()
