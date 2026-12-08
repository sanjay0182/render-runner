import os, sys, json, time, uuid, hmac, shutil, threading, subprocess
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PASSWORD = os.environ.get("PASSWORD", "")
PORT = int(os.environ.get("PORT", "10000"))
MAX_TIME = int(os.environ.get("MAX_TIME", "3600"))  # seconds, ek job ki max limit
BASE = "/tmp/jobs"
LIBS = "/tmp/libs"
JOBS = {}  # id -> dict
os.makedirs(BASE, exist_ok=True)
os.makedirs(LIBS, exist_ok=True)

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>Python Runner</title>
<style>
body{font-family:sans-serif;background:#111;color:#eee;margin:0;padding:12px}
input,textarea{width:100%;box-sizing:border-box;background:#1c1c1c;color:#eee;border:1px solid #444;border-radius:6px;padding:8px;margin:4px 0;font-family:monospace}
textarea{height:260px}
button{background:#2d7ff9;color:#fff;border:0;border-radius:6px;padding:10px 16px;font-size:15px;margin:4px 4px 4px 0}
button.r{background:#c0392b} button.g{background:#27ae60}
pre{background:#000;border:1px solid #333;padding:10px;white-space:pre-wrap;word-break:break-word;max-height:55vh;overflow:auto}
.job{border:1px solid #333;border-radius:6px;padding:6px;margin:4px 0;font-size:14px}
</style></head><body>
<h3>Python Runner</h3>
<input type="password" id="pw" placeholder="Password">
<input id="pkgs" placeholder="pip packages (space se alag): requests flask">
<select id="mode" style="width:100%;padding:8px;margin:4px 0;background:#1c1c1c;color:#eee;border:1px solid #444;border-radius:6px"><option value="py">Python code</option><option value="sh">Shell command (curl, python file.py, etc.)</option></select>
<textarea id="code" placeholder="print('hello')"></textarea>
<button onclick="runJob()">Run</button>
<button class="r" onclick="stopJob()">Stop</button>
<button class="g" onclick="dl('out')">Output .txt</button>
<div id="status">Status: -</div>
<div id="files"></div>
<pre id="out"></pre>
<h4>Purane jobs</h4><div id="jobs"></div>
<script>
let cur = localStorage.getItem('job') || '';
const $ = id => document.getElementById(id);
$('pw').value = localStorage.getItem('pw') || '';
$('code').value = localStorage.getItem('code') || '';
$('pkgs').value = localStorage.getItem('pkgs') || '';
$('mode').value = localStorage.getItem('mode') || 'py';
const H = () => ({'X-Pw': $('pw').value});
async function api(path, opt) { opt = opt || {}; opt.headers = Object.assign(H(), opt.headers || {}); return fetch(path, opt); }
async function runJob() {
  localStorage.setItem('pw', $('pw').value); localStorage.setItem('code', $('code').value); localStorage.setItem('pkgs', $('pkgs').value); localStorage.setItem('mode', $('mode').value);
  const r = await api('/run', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({code: $('code').value, pkgs: $('pkgs').value, mode: $('mode').value})});
  if (r.status != 200) { $('status').textContent = 'Galat password'; return; }
  cur = (await r.json()).id; localStorage.setItem('job', cur); poll();
}
async function stopJob() { if (cur) await api('/stop?id=' + cur, {method: 'POST'}); }
async function dl(kind, name) {
  if (!cur) return;
  const url = kind == 'out' ? '/download?id=' + cur : '/file?id=' + cur + '&name=' + encodeURIComponent(name);
  const r = await api(url); if (r.status != 200) return;
  const a = document.createElement('a'); a.href = URL.createObjectURL(await r.blob());
  a.download = kind == 'out' ? 'output-' + cur + '.txt' : name; a.click();
}
function pick(id) { cur = id; localStorage.setItem('job', id); poll(); }
let timer = null;
async function poll() {
  clearTimeout(timer);
  if (!cur) return;
  const r = await api('/status?id=' + cur); if (r.status != 200) return;
  const j = await r.json();
  $('status').textContent = 'Job ' + cur + ': ' + j.state + ' (' + j.elapsed + 's)';
  $('out').textContent = j.out;
  $('files').innerHTML = j.files.map(f => '<button onclick="dl(\'f\',\'' + f.replace(/'/g, '') + '\')">' + f + '</button>').join('');
  const l = await (await api('/jobs')).json();
  $('jobs').innerHTML = l.map(x => '<div class="job" onclick="pick(\'' + x.id + '\')">' + x.id + ' - ' + x.state + '</div>').join('');
  if (j.state == 'running' || j.state == 'installing') timer = setTimeout(poll, 2000);
}
poll();
</script></body></html>"""


def work(jid):
    j = JOBS[jid]
    d = j["dir"]
    out = open(os.path.join(d, "out.txt"), "ab", buffering=0)
    env = dict(os.environ, PYTHONPATH=LIBS, PYTHONUNBUFFERED="1")
    env.pop("PASSWORD", None)
    try:
        if j["pkgs"].strip():
            j["state"] = "installing"
            p = subprocess.Popen([sys.executable, "-m", "pip", "install", "--target", LIBS, *j["pkgs"].split()],
                                 stdout=out, stderr=subprocess.STDOUT)
            j["proc"] = p
            p.wait()
            out.write(b"\n--- pip done ---\n")
        if j["state"] == "stopped":
            return
        j["state"] = "running"
        env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
        cmd = ["bash", "script.sh"] if j["mode"] == "sh" else [sys.executable, "script.py"]
        p = subprocess.Popen(cmd, cwd=d, stdout=out, stderr=subprocess.STDOUT, env=env)
        j["proc"] = p
        try:
            p.wait(timeout=MAX_TIME)
        except subprocess.TimeoutExpired:
            p.kill()
            out.write(f"\n[{MAX_TIME}s limit, band kiya]\n".encode())
            j["state"] = "timeout"
        if j["state"] == "running":
            j["state"] = "done" if p.returncode == 0 else f"error (exit {p.returncode})"
    except Exception as e:
        out.write(f"\n[Error: {e}]\n".encode())
        j["state"] = "error"
    finally:
        j["end"] = time.time()


def tail(path, n=60000):
    try:
        with open(path, "rb") as f:
            f.seek(0, 2)
            size = f.tell()
            f.seek(max(0, size - n))
            return f.read().decode("utf-8", "replace")
    except FileNotFoundError:
        return ""


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.end_headers()
        self.wfile.write(b)

    def authed(self):
        return bool(PASSWORD) and hmac.compare_digest(self.headers.get("X-Pw", ""), PASSWORD)

    def do_GET(self):
        u = urlparse(self.path)
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        if u.path == "/":
            return self.reply(200, PAGE, "text/html; charset=utf-8")
        if u.path == "/health":
            return self.reply(200, "ok", "text/plain")
        if not self.authed():
            return self.reply(401, "{}")
        if u.path == "/jobs":
            l = sorted(JOBS.items(), key=lambda x: -x[1]["start"])[:15]
            return self.reply(200, json.dumps([{"id": i, "state": j["state"]} for i, j in l]))
        j = JOBS.get(q.get("id", ""))
        if not j:
            return self.reply(404, "{}")
        d = j["dir"]
        if u.path == "/status":
            files = [f for f in sorted(os.listdir(d)) if f not in ("script.py", "script.sh", "out.txt") and os.path.isfile(os.path.join(d, f))]
            el = int((j.get("end") or time.time()) - j["start"])
            return self.reply(200, json.dumps({"state": j["state"], "elapsed": el,
                                               "out": tail(os.path.join(d, "out.txt")), "files": files}))
        if u.path == "/download":
            return self.reply(200, open(os.path.join(d, "out.txt"), "rb").read(), "text/plain; charset=utf-8")
        if u.path == "/file":
            p = os.path.join(d, os.path.basename(q.get("name", "")))
            if not os.path.isfile(p):
                return self.reply(404, "{}")
            return self.reply(200, open(p, "rb").read(), "application/octet-stream")
        self.reply(404, "{}")

    def do_POST(self):
        u = urlparse(self.path)
        if not self.authed():
            return self.reply(401, "{}")
        n = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(n) if n else b""
        if u.path == "/run":
            data = json.loads(body or b"{}")
            jid = uuid.uuid4().hex[:6]
            d = os.path.join(BASE, jid)
            os.makedirs(d)
            mode = "sh" if data.get("mode") == "sh" else "py"
            open(os.path.join(d, "script." + mode), "w").write(data.get("code", ""))
            JOBS[jid] = {"dir": d, "state": "running", "start": time.time(), "pkgs": data.get("pkgs", ""),
                         "proc": None, "mode": mode}
            threading.Thread(target=work, args=(jid,), daemon=True).start()
            # sirf last 15 jobs rakho
            for old in sorted(JOBS, key=lambda x: JOBS[x]["start"])[:-15]:
                shutil.rmtree(JOBS[old]["dir"], ignore_errors=True)
                JOBS.pop(old)
            return self.reply(200, json.dumps({"id": jid}))
        if u.path == "/stop":
            j = JOBS.get(parse_qs(u.query).get("id", [""])[0])
            if j and j["proc"] and j["proc"].poll() is None:
                j["state"] = "stopped"
                j["proc"].kill()
            return self.reply(200, "{}")
        self.reply(404, "{}")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
