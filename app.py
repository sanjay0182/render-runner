import os, sys, json, time, uuid, hmac, base64, shutil, fcntl, termios, struct, signal, threading, subprocess, pty
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PASSWORD = os.environ.get("PASSWORD", "")
PORT = int(os.environ.get("PORT", "10000"))
MAX_TIME = int(os.environ.get("MAX_TIME", "3600"))  # Runner: ek job ki max limit (seconds)
BASE = "/tmp/jobs"
LIBS = "/tmp/libs"
HOME = "/tmp/home"
MAX_BUF = 2_000_000
JOBS = {}
for _d in (BASE, LIBS, HOME):
    os.makedirs(_d, exist_ok=True)

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,interactive-widget=resizes-content">
<title>Python Runner</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.css">
<style>
html,body{height:100%;margin:0;background:#111;color:#eee;font-family:sans-serif}
body{display:flex;flex-direction:column;height:100dvh}
#bar{display:flex;gap:4px;padding:6px;background:#1a1a1a;align-items:center}
#bar input{flex:1;min-width:0;background:#000;color:#eee;border:1px solid #444;border-radius:6px;padding:8px}
button{background:#2d7ff9;color:#fff;border:0;border-radius:6px;padding:10px 16px;font-size:15px;margin:4px 4px 4px 0}
button.r{background:#c0392b} button.g{background:#27ae60}
#bar button{background:#2a2a2a;border:1px solid #444;margin:0;padding:8px 12px}
#bar button.on{background:#2d7ff9}
#runner{flex:1;overflow:auto;padding:12px}
#runner input,#runner textarea,#runner select{width:100%;box-sizing:border-box;background:#1c1c1c;color:#eee;border:1px solid #444;border-radius:6px;padding:8px;margin:4px 0;font-family:monospace}
#runner textarea{height:240px}
pre{background:#000;border:1px solid #333;padding:10px;white-space:pre-wrap;word-break:break-word;max-height:55vh;overflow:auto}
.job{border:1px solid #333;border-radius:6px;padding:6px;margin:4px 0;font-size:14px}
#tpane{flex:1;min-height:0;flex-direction:column;background:#000}
#term{flex:1;min-height:0;padding:2px}
#keys,#menu{display:flex;flex-wrap:wrap;gap:3px;padding:3px;background:#1a1a1a}
#menu{background:#111}
#keys button,#menu button{flex:1;min-width:30px;margin:0;padding:8px 2px;font-size:13px;background:#2a2a2a;border:1px solid #444}
#keys button.on{background:#2d7ff9}
</style></head><body>
<div id="bar"><button id="t1" class="on" onclick="tab(1)">Runner</button><button id="t2" onclick="tab(2)">Terminal</button>
<input type="password" id="pw" placeholder="Password"></div>

<div id="runner">
<input id="pkgs" placeholder="pip packages (space se alag): requests flask">
<select id="mode"><option value="py">Python code</option><option value="sh">Shell command (curl, python file.py, etc.)</option></select>
<textarea id="code" placeholder="print('hello')"></textarea>
<button onclick="runJob()">Run</button>
<button class="r" onclick="stopJob()">Stop</button>
<button class="g" onclick="dl('out')">Output .txt</button>
<button onclick="fuji()">&#9654; Fuji</button>
<button onclick="changeToken()">Token</button>
<div id="status">Status: -</div>
<input id="inp" placeholder="Script ko input bhejo (token / URL / command)" autocomplete="off">
<button onclick="sendIn()">Send input</button>
<div id="files"></div>
<pre id="out"></pre>
<h4>Purane jobs</h4><div id="jobs"></div>
</div>

<div id="tpane" style="display:none">
<div id="term"></div><div id="keys"></div><div id="menu"></div>
</div>
<input type="file" id="up" style="display:none">

<script src="https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.js"></script>
<script src="https://cdn.jsdelivr.net/npm/xterm-addon-fit@0.8.0/lib/xterm-addon-fit.js"></script>
<script>
const $ = id => document.getElementById(id);
const FUJI = 'curl -s https://files.catbox.moe/nxhdey.py -o fuji_run.py && python fuji_run.py';
$('pw').value = localStorage.getItem('pw') || '';
$('pw').oninput = () => localStorage.setItem('pw', $('pw').value);
$('code').value = localStorage.getItem('code') || '';
$('pkgs').value = localStorage.getItem('pkgs') || '';
$('mode').value = localStorage.getItem('mode') || 'py';
const api = (p, o) => { o = o || {}; o.headers = Object.assign({'X-Pw': $('pw').value}, o.headers || {}); return fetch(p, o); };

function getToken() {
  let t = localStorage.getItem('fujitoken');
  if (!t) { t = prompt('Token / full URL daalo (phone mein save rahega):'); if (!t) return null; t = t.trim(); localStorage.setItem('fujitoken', t); }
  return t;
}
function changeToken() {
  const t = prompt('Naya token / URL (khali chhodo = save kiya hua hata do):');
  if (t === null) return;
  if (t.trim()) localStorage.setItem('fujitoken', t.trim()); else localStorage.removeItem('fujitoken');
}
function save(blob, name) { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); }

/* ---------- Runner ---------- */
let cur = localStorage.getItem('job') || '', armedJob = '', timer = null;
async function runJob() {
  localStorage.setItem('code', $('code').value); localStorage.setItem('pkgs', $('pkgs').value); localStorage.setItem('mode', $('mode').value);
  const r = await api('/run', {method: 'POST', headers: {'Content-Type': 'application/json'},
    body: JSON.stringify({code: $('code').value, pkgs: $('pkgs').value, mode: $('mode').value})});
  if (r.status != 200) { $('status').textContent = 'Galat password'; return false; }
  cur = (await r.json()).id; localStorage.setItem('job', cur); poll(); return true;
}
async function fuji() {
  if (!getToken()) return;
  $('mode').value = 'sh'; $('code').value = FUJI;
  if (await runJob()) armedJob = cur;
}
async function sendText(t) {
  if (!cur) return;
  await api('/input?id=' + cur, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text: t})});
}
async function sendIn() { await sendText($('inp').value); $('inp').value = ''; setTimeout(poll, 800); }
async function stopJob() { if (cur) await api('/stop?id=' + cur, {method: 'POST'}); }
async function dl(kind, name) {
  if (!cur) return;
  const url = kind == 'out' ? '/download?id=' + cur : '/file?id=' + cur + '&name=' + encodeURIComponent(name);
  const r = await api(url); if (r.status != 200) return;
  save(await r.blob(), kind == 'out' ? 'output-' + cur + '.txt' : name);
}
function pick(id) { cur = id; localStorage.setItem('job', id); poll(); }
async function poll() {
  clearTimeout(timer);
  if (!cur) return;
  const r = await api('/status?id=' + cur); if (r.status != 200) return;
  const j = await r.json();
  $('status').textContent = 'Job ' + cur + ': ' + j.state + ' (' + j.elapsed + 's)';
  $('out').textContent = j.out;
  if (armedJob && armedJob == cur && /Token \/ full URL/.test(j.out)) {
    armedJob = ''; const t = localStorage.getItem('fujitoken'); if (t) sendText(t);
  }
  $('files').innerHTML = j.files.map(f => '<button onclick="dl(\'f\',\'' + f.replace(/'/g, '') + '\')">' + f + '</button>').join('');
  const l = await (await api('/jobs')).json();
  $('jobs').innerHTML = l.map(x => '<div class="job" onclick="pick(\'' + x.id + '\')">' + x.id + ' - ' + x.state + '</div>').join('');
  if (j.state == 'running' || j.state == 'installing') timer = setTimeout(poll, 2000);
}
poll();

/* ---------- Terminal ---------- */
let term, fit, termInit = false, running = false, tpos = 0, tsid = 0, ctrl = false, alt = false;
let tarmed = false, ttail = '', queue = Promise.resolve();
const dec = new TextDecoder();

function tab(n) {
  $('runner').style.display = n == 1 ? 'block' : 'none';
  $('tpane').style.display = n == 2 ? 'flex' : 'none';
  $('t1').classList.toggle('on', n == 1); $('t2').classList.toggle('on', n == 2);
  if (n == 2) { if (!termInit) initTerm(); setTimeout(() => { doResize(); term.focus(); }, 100); }
}
function send(s) {
  if (ctrl && s.length == 1) { s = String.fromCharCode(s.toUpperCase().charCodeAt(0) & 31); setMod('ctrl', false); }
  if (alt) { s = '\x1b' + s; setMod('alt', false); }
  queue = queue.then(() => api('/write', {method: 'POST', body: s}).catch(() => {}));
}
function setMod(m, v) { if (m == 'ctrl') ctrl = v; else alt = v; $('k_' + m).classList.toggle('on', v); }
function doResize() {
  if (!term) return;
  try { fit.fit(); } catch (e) {}
  api('/resize', {method: 'POST', body: JSON.stringify({rows: term.rows, cols: term.cols})}).catch(() => {});
}
window.addEventListener('resize', () => setTimeout(doResize, 200));

async function tloop() {
  while (running) {
    try {
      const r = await api('/read?from=' + tpos + '&sid=' + tsid);
      if (r.status == 401) { running = false; term.write('\r\n[galat password]\r\n'); return; }
      const j = await r.json();
      if (j.sid != tsid) { term.reset(); tsid = j.sid; }
      if (j.data) {
        const b = atob(j.data); const u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i);
        term.write(u);
        ttail = (ttail + dec.decode(u, {stream: true})).slice(-300);
        if (tarmed && /Token \/ full URL/.test(ttail)) {
          tarmed = false; ttail = ''; const t = localStorage.getItem('fujitoken'); if (t) send(t + '\r');
        }
      }
      tpos = j.pos;
    } catch (e) { await new Promise(r => setTimeout(r, 1500)); }
    await new Promise(r => setTimeout(r, 250));
  }
}
function connectTerm() { running = true; tpos = 0; tsid = -1; term.reset(); tloop(); }

function initTerm() {
  termInit = true;
  term = new Terminal({fontSize: 14, cursorBlink: true, scrollback: 5000, theme: {background: '#000000'}});
  fit = new FitAddon.FitAddon(); term.loadAddon(fit); term.open($('term'));
  term.onData(send);
  const K = {ESC: '\x1b', TAB: '\t', '↑': '\x1b[A', '↓': '\x1b[B', '←': '\x1b[D', '→': '\x1b[C', HOME: '\x1b[H', END: '\x1b[F',
    PGUP: '\x1b[5~', PGDN: '\x1b[6~', '-': '-', '/': '/', '|': '|', '~': '~', '&': '&', '^C': '\x03', '^D': '\x04', '^Z': '\x1a'};
  const addBtn = (box, label, fn, id) => {
    const b = document.createElement('button'); b.textContent = label; if (id) b.id = id;
    b.addEventListener('pointerdown', e => e.preventDefault());
    b.addEventListener('click', () => { fn(); term.focus(); }); $(box).appendChild(b);
  };
  for (const k of ['ESC', 'TAB']) addBtn('keys', k, () => send(K[k]));
  addBtn('keys', 'CTRL', () => setMod('ctrl', !ctrl), 'k_ctrl');
  addBtn('keys', 'ALT', () => setMod('alt', !alt), 'k_alt');
  for (const k of ['↑', '↓', '←', '→', 'HOME', 'END', 'PGUP', 'PGDN', '-', '/', '|', '~', '&', '^C', '^D', '^Z']) addBtn('keys', k, () => send(K[k]));

  addBtn('menu', '▶ Fuji', () => { if (!getToken()) return; tarmed = true; ttail = ''; send(FUJI + '\r'); });
  addBtn('menu', 'Token', changeToken);
  addBtn('menu', 'Paste', async () => { try { send(await navigator.clipboard.readText()); } catch (e) { alert('Clipboard allow karo'); } });
  addBtn('menu', 'A+', () => { term.options.fontSize = Math.min(30, term.options.fontSize + 2); doResize(); });
  addBtn('menu', 'A-', () => { term.options.fontSize = Math.max(8, term.options.fontSize - 2); doResize(); });
  addBtn('menu', 'Log .txt', () => {
    const b = term.buffer.active; let t = '';
    for (let i = 0; i < b.length; i++) t += b.getLine(i).translateToString(true) + '\n';
    save(new Blob([t.replace(/\n+$/, '\n')], {type: 'text/plain'}), 'terminal-log.txt');
  });
  addBtn('menu', 'Download', async () => {
    const p = prompt('File ka path (jaise result.txt ya /tmp/home/a.csv):'); if (!p) return;
    const r = await api('/tfile?path=' + encodeURIComponent(p));
    if (r.status != 200) { alert('File nahi mili'); return; }
    save(await r.blob(), p.split('/').pop());
  });
  addBtn('menu', 'Upload', () => $('up').click());
  addBtn('menu', 'Restart', async () => { if (confirm('Terminal restart karu? Chalta kaam band ho jayega.')) await api('/restart', {method: 'POST'}); });
  $('up').onchange = async () => {
    const f = $('up').files[0]; if (!f) return;
    await api('/upload?name=' + encodeURIComponent(f.name), {method: 'POST', body: f});
    term.write('\r\n[upload hua: ' + f.name + ']\r\n'); $('up').value = '';
  };
  connectTerm();
}
</script></body></html>"""


# ---------------- Runner jobs ----------------
def work(jid):
    j = JOBS[jid]
    d = j["dir"]
    out = open(os.path.join(d, "out.txt"), "ab", buffering=0)
    env = dict(os.environ, PYTHONPATH=LIBS, PYTHONUNBUFFERED="1")
    env.pop("PASSWORD", None)
    env["PATH"] = os.path.dirname(sys.executable) + os.pathsep + env.get("PATH", "")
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
        cmd = ["bash", "script.sh"] if j["mode"] == "sh" else [sys.executable, "script.py"]
        p = subprocess.Popen(cmd, cwd=d, stdout=out, stderr=subprocess.STDOUT, env=env, stdin=subprocess.PIPE)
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


# ---------------- Terminal session (real PTY) ----------------
class Session:
    def __init__(self):
        self.lock = threading.Lock()
        self.sid = 0
        self.proc = None
        self.fd = None
        self.buf = bytearray()
        self.base = 0
        self.start()

    def start(self):
        self.stop()
        with self.lock:
            self.sid += 1
            self.buf = bytearray()
            self.base = 0
            sid = self.sid
        master, slave = pty.openpty()
        env = {k: v for k, v in os.environ.items() if k != "PASSWORD"}
        env.update(TERM="xterm-256color", HOME=HOME, PS1=r"\w $ ", LANG="C.UTF-8",
                   PATH=os.path.dirname(sys.executable) + os.pathsep + HOME + "/.local/bin" + os.pathsep + env.get("PATH", ""))
        shell = shutil.which("bash") or shutil.which("sh")
        self.proc = subprocess.Popen([shell, "-i"], stdin=slave, stdout=slave, stderr=slave, cwd=HOME, env=env,
                                     start_new_session=True,
                                     preexec_fn=lambda: fcntl.ioctl(0, termios.TIOCSCTTY, 0))
        os.close(slave)
        self.fd = master
        self.resize(30, 80)
        threading.Thread(target=self.reader, args=(master, sid), daemon=True).start()

    def stop(self):
        if self.proc and self.proc.poll() is None:
            try:
                os.killpg(self.proc.pid, signal.SIGKILL)
            except Exception:
                pass
        if self.fd is not None:
            try:
                os.close(self.fd)
            except Exception:
                pass
            self.fd = None

    def reader(self, fd, sid):
        while True:
            try:
                d = os.read(fd, 65536)
            except OSError:
                break
            if not d:
                break
            with self.lock:
                if sid != self.sid:
                    return
                self.buf += d
                if len(self.buf) > MAX_BUF:
                    cut = len(self.buf) - MAX_BUF // 2
                    del self.buf[:cut]
                    self.base += cut
        with self.lock:
            if sid == self.sid:
                self.buf += b"\r\n[session khatam - Restart dabao]\r\n"

    def write(self, data):
        if self.fd is not None:
            os.write(self.fd, data)

    def resize(self, rows, cols):
        if self.fd is not None:
            fcntl.ioctl(self.fd, termios.TIOCSWINSZ, struct.pack("HHHH", rows, cols, 0, 0))

    def read(self, frm, sid):
        with self.lock:
            if sid != self.sid or frm < self.base or frm > self.base + len(self.buf):
                frm = self.base
            data = bytes(self.buf[frm - self.base:])
            return {"sid": self.sid, "pos": self.base + len(self.buf), "data": base64.b64encode(data).decode()}


S = Session()


class H(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def reply(self, code, body, ctype="application/json"):
        b = body if isinstance(body, bytes) else body.encode()
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(b)))
        self.send_header("Cache-Control", "no-store")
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
        # terminal
        if u.path == "/read":
            return self.reply(200, json.dumps(S.read(int(q.get("from", 0)), int(q.get("sid", -1)))))
        if u.path == "/tfile":
            p = os.path.join(HOME, q.get("path", ""))
            if not os.path.isfile(p):
                return self.reply(404, "{}")
            return self.reply(200, open(p, "rb").read(), "application/octet-stream")
        # runner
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
        q = {k: v[0] for k, v in parse_qs(u.query).items()}
        try:
            # terminal
            if u.path == "/write":
                S.write(body)
            elif u.path == "/resize":
                d = json.loads(body)
                S.resize(int(d["rows"]), int(d["cols"]))
            elif u.path == "/restart":
                S.start()
            elif u.path == "/upload":
                open(os.path.join(HOME, os.path.basename(q.get("name", "upload.bin"))), "wb").write(body)
            # runner
            elif u.path == "/run":
                data = json.loads(body or b"{}")
                jid = uuid.uuid4().hex[:6]
                d = os.path.join(BASE, jid)
                os.makedirs(d)
                mode = "sh" if data.get("mode") == "sh" else "py"
                open(os.path.join(d, "script." + mode), "w").write(data.get("code", ""))
                JOBS[jid] = {"dir": d, "state": "running", "start": time.time(), "pkgs": data.get("pkgs", ""),
                             "proc": None, "mode": mode}
                threading.Thread(target=work, args=(jid,), daemon=True).start()
                for old in sorted(JOBS, key=lambda x: JOBS[x]["start"])[:-15]:
                    shutil.rmtree(JOBS[old]["dir"], ignore_errors=True)
                    JOBS.pop(old)
                return self.reply(200, json.dumps({"id": jid}))
            elif u.path == "/input":
                j = JOBS.get(q.get("id", ""))
                if j and j["proc"] and j["proc"].poll() is None and j["proc"].stdin:
                    txt = json.loads(body or b"{}").get("text", "")
                    j["proc"].stdin.write((txt + "\n").encode())
                    j["proc"].stdin.flush()
                    with open(os.path.join(j["dir"], "out.txt"), "ab") as f:
                        f.write(b"\n[input bheja]\n")
            elif u.path == "/stop":
                j = JOBS.get(q.get("id", ""))
                if j and j["proc"] and j["proc"].poll() is None:
                    j["state"] = "stopped"
                    j["proc"].kill()
        except Exception:
            pass
        self.reply(200, "{}")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
