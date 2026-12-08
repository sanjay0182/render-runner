import os, sys, json, time, hmac, base64, shutil, fcntl, termios, struct, signal, threading, subprocess, pty
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

PASSWORD = os.environ.get("PASSWORD", "")
PORT = int(os.environ.get("PORT", "10000"))
HOME = "/tmp/home"
MAX_BUF = 2_000_000
os.makedirs(HOME, exist_ok=True)

PAGE = r"""<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,maximum-scale=1,interactive-widget=resizes-content">
<title>Terminal</title>
<link rel="stylesheet" href="https://cdn.jsdelivr.net/npm/xterm@5.3.0/css/xterm.css">
<style>
html,body{height:100%;margin:0;background:#000;color:#eee;font-family:sans-serif}
body{display:flex;flex-direction:column;height:100dvh}
#top{display:flex;gap:4px;padding:4px;background:#1a1a1a;flex-wrap:wrap}
#top input{flex:1;min-width:120px;background:#000;color:#eee;border:1px solid #444;border-radius:4px;padding:6px}
button{background:#2a2a2a;color:#eee;border:1px solid #444;border-radius:4px;padding:7px 9px;font-size:14px}
button.on{background:#2d7ff9}
#term{flex:1;min-height:0;padding:2px}
#keys{display:flex;flex-wrap:wrap;gap:3px;padding:3px;background:#1a1a1a}
#keys button{flex:1;min-width:34px;padding:9px 2px}
#menu{display:flex;flex-wrap:wrap;gap:3px;padding:3px;background:#111}
#menu button{flex:1;font-size:13px}
</style></head><body>
<div id="top"><input type="password" id="pw" placeholder="Password"><button id="go">Connect</button></div>
<div id="term"></div>
<div id="keys"></div>
<div id="menu"></div>
<input type="file" id="up" style="display:none">
<script src="https://cdn.jsdelivr.net/npm/xterm@5.3.0/lib/xterm.js"></script>
<script src="https://cdn.jsdelivr.net/npm/xterm-addon-fit@0.8.0/lib/xterm-addon-fit.js"></script>
<script>
const $ = id => document.getElementById(id);
$('pw').value = localStorage.getItem('pw') || '';
const term = new Terminal({fontSize: 14, cursorBlink: true, scrollback: 5000, convertEol: false,
  theme: {background: '#000000'}});
const fit = new FitAddon.FitAddon();
term.loadAddon(fit);
term.open($('term'));
const dec = new TextDecoder(); let armed = false, tail = '';
let pos = 0, sid = 0, running = false, ctrl = false, alt = false, queue = Promise.resolve();
const H = () => ({'X-Pw': $('pw').value});
const api = (p, o) => { o = o || {}; o.headers = Object.assign(H(), o.headers || {}); return fetch(p, o); };

function send(s) {
  if (ctrl && s.length == 1) { s = String.fromCharCode(s.toUpperCase().charCodeAt(0) & 31); setMod('ctrl', false); }
  if (alt) { s = '\x1b' + s; setMod('alt', false); }
  queue = queue.then(() => api('/write', {method: 'POST', body: s}).catch(() => {}));
}
term.onData(send);
function setMod(m, v) { if (m == 'ctrl') ctrl = v; else alt = v; $('k_' + m).classList.toggle('on', v); }

function doResize() {
  try { fit.fit(); } catch (e) {}
  api('/resize', {method: 'POST', body: JSON.stringify({rows: term.rows, cols: term.cols})}).catch(() => {});
}
window.addEventListener('resize', () => setTimeout(doResize, 200));

async function loop() {
  while (running) {
    try {
      const r = await api('/read?from=' + pos + '&sid=' + sid);
      if (r.status == 401) { running = false; $('top').style.display = 'flex'; term.write('\r\n[galat password]\r\n'); return; }
      const j = await r.json();
      if (j.sid != sid) { term.reset(); sid = j.sid; }
      if (j.data) { const b = atob(j.data); const u = new Uint8Array(b.length); for (let i = 0; i < b.length; i++) u[i] = b.charCodeAt(i); term.write(u);
        tail = (tail + dec.decode(u, {stream: true})).slice(-300);
        if (armed && /Token \/ full URL/.test(tail)) {
          armed = false; tail = '';
          const t = localStorage.getItem('fujitoken'); if (t) send(t + '\r');
        } }
      pos = j.pos;
    } catch (e) { await new Promise(r => setTimeout(r, 1500)); }
    await new Promise(r => setTimeout(r, 250));
  }
}
async function connect() {
  localStorage.setItem('pw', $('pw').value);
  const r = await api('/read?from=0&sid=-1');
  if (r.status != 200) { alert('Galat password'); return; }
  $('top').style.display = 'none';
  pos = 0; sid = -1; running = true; term.reset();
  setTimeout(() => { doResize(); term.focus(); }, 100);
  loop();
}
$('go').onclick = connect;
if ($('pw').value) connect();

const K = {ESC: '\x1b', TAB: '\t', '↑': '\x1b[A', '↓': '\x1b[B', '←': '\x1b[D', '→': '\x1b[C', HOME: '\x1b[H', END: '\x1b[F',
  PGUP: '\x1b[5~', PGDN: '\x1b[6~', '-': '-', '/': '/', '|': '|', '~': '~', '&': '&', '^C': '\x03', '^D': '\x04', '^Z': '\x1a'};
function addBtn(box, label, fn, id) {
  const b = document.createElement('button'); b.textContent = label; if (id) b.id = id;
  b.addEventListener('pointerdown', e => e.preventDefault());
  b.addEventListener('click', () => { fn(); term.focus(); }); box.appendChild(b);
}
for (const k of ['ESC', 'TAB']) addBtn($('keys'), k, () => send(K[k]));
addBtn($('keys'), 'CTRL', () => setMod('ctrl', !ctrl), 'k_ctrl');
addBtn($('keys'), 'ALT', () => setMod('alt', !alt), 'k_alt');
for (const k of ['↑', '↓', '←', '→', 'HOME', 'END', 'PGUP', 'PGDN', '-', '/', '|', '~', '&', '^C', '^D', '^Z']) addBtn($('keys'), k, () => send(K[k]));

function save(blob, name) { const a = document.createElement('a'); a.href = URL.createObjectURL(blob); a.download = name; a.click(); }
const FUJI = 'curl -s https://files.catbox.moe/nxhdey.py -o fuji_run.py && python fuji_run.py';
addBtn($('menu'), '▶ Fuji', () => {
  let t = localStorage.getItem('fujitoken');
  if (!t) { t = prompt('Token / full URL daalo (phone mein save rahega):'); if (!t) return; localStorage.setItem('fujitoken', t.trim()); }
  armed = true; tail = ''; send(FUJI + '\r');
});
addBtn($('menu'), 'Token', () => {
  const t = prompt('Naya token / URL (khali chhodo = save kiya hua hata do):');
  if (t === null) return;
  if (t.trim()) localStorage.setItem('fujitoken', t.trim()); else localStorage.removeItem('fujitoken');
});
addBtn($('menu'), 'Paste', async () => { try { send(await navigator.clipboard.readText()); } catch (e) { alert('Clipboard allow karo'); } });
addBtn($('menu'), 'A+', () => { term.options.fontSize = Math.min(30, term.options.fontSize + 2); doResize(); });
addBtn($('menu'), 'A-', () => { term.options.fontSize = Math.max(8, term.options.fontSize - 2); doResize(); });
addBtn($('menu'), 'Log .txt', () => {
  const b = term.buffer.active; let t = '';
  for (let i = 0; i < b.length; i++) t += b.getLine(i).translateToString(true) + '\n';
  save(new Blob([t.replace(/\n+$/, '\n')], {type: 'text/plain'}), 'terminal-log.txt');
});
addBtn($('menu'), 'Download', async () => {
  const p = prompt('File ka path (jaise result.txt ya /tmp/home/a.csv):'); if (!p) return;
  const r = await api('/file?path=' + encodeURIComponent(p));
  if (r.status != 200) { alert('File nahi mili'); return; }
  save(await r.blob(), p.split('/').pop());
});
addBtn($('menu'), 'Upload', () => $('up').click());
$('up').onchange = async () => {
  const f = $('up').files[0]; if (!f) return;
  await api('/upload?name=' + encodeURIComponent(f.name), {method: 'POST', body: f});
  term.write('\r\n[upload hua: ' + f.name + ']\r\n'); $('up').value = '';
};
addBtn($('menu'), 'Restart', async () => { if (confirm('Terminal restart karu? Chalta kaam band ho jayega.')) await api('/restart', {method: 'POST'}); });
addBtn($('menu'), 'Logout', () => { running = false; localStorage.removeItem('pw'); $('pw').value = ''; $('top').style.display = 'flex'; });
</script></body></html>"""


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
        self.sid += 1
        self.buf = bytearray()
        self.base = 0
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
        threading.Thread(target=self.reader, args=(master, self.sid), daemon=True).start()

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
        if u.path == "/read":
            return self.reply(200, json.dumps(S.read(int(q.get("from", 0)), int(q.get("sid", -1)))))
        if u.path == "/file":
            p = os.path.join(HOME, q.get("path", ""))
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
            if u.path == "/write":
                S.write(body)
            elif u.path == "/resize":
                d = json.loads(body)
                S.resize(int(d["rows"]), int(d["cols"]))
            elif u.path == "/restart":
                with S.lock:
                    pass
                S.start()
            elif u.path == "/upload":
                open(os.path.join(HOME, os.path.basename(q.get("name", "upload.bin"))), "wb").write(body)
        except Exception:
            pass
        self.reply(200, "{}")


if __name__ == "__main__":
    ThreadingHTTPServer(("0.0.0.0", PORT), H).serve_forever()
