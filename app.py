"""DUY NGUYEN - DANG BAI STUDIO: tool dang bai da nen tang, giao dien ngang."""
import hashlib, hmac, json, mimetypes, os, re, shutil, subprocess, threading
import time, traceback, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote, unquote, urlparse, parse_qs
import publisher as pub

BASE = Path(__file__).parent
DATA = Path(os.environ.get("DATA_DIR") or os.environ.get("STUDIO_DATA_DIR") or BASE / "data")
UPLOADS = DATA / "uploads"; THUMBS = DATA / "thumbs"
for d in (DATA, UPLOADS, THUMBS): d.mkdir(parents=True, exist_ok=True)
POSTS_FILE = DATA / "posts.json"
pub.set_credentials_file(DATA / "connections.json")
PASSWORD = (os.environ.get("STUDIO_PASSWORD") or os.environ.get("MEKONG_DIRECTOR_PASSWORD")
            or os.environ.get("DIRECTOR_PASSWORD") or "").strip()
SECRET = hashlib.sha256((os.environ.get("STUDIO_SECRET") or PASSWORD or "dang-bai").encode()).digest()
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv"}
posts = {}; posts_lock = threading.Lock()
LABELS = {"queued": "Chờ đăng", "posting": "Đang đăng", "done": "Đã đăng",
          "failed": "Lỗi", "cancelled": "Huỷ"}

def load_posts():
    if POSTS_FILE.exists():
        try:
            for p in json.loads(POSTS_FILE.read_text()):
                if p.get("status") == "posting": p["status"] = "queued"
                posts[p["id"]] = p
        except Exception: pass

def save_posts():
    with posts_lock:
        items = sorted(posts.values(), key=lambda x: x["created_at"], reverse=True)[:300]
        tmp = POSTS_FILE.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1)); tmp.replace(POSTS_FILE)

def safe_name(name):
    name = Path(unquote(name or "file")).name
    name = re.sub(r"[^\w.\- ]+", "_", name, flags=re.UNICODE).strip() or "file"
    return name[:120]

def resolve(fid):
    kind, _, name = str(fid).partition("/")
    if kind != "uploads" or not name: raise ValueError("File không hợp lệ.")
    fp = UPLOADS / Path(name).name
    if not fp.exists(): raise ValueError("Không thấy file đã chọn.")
    return fp

def probe(fp):
    try:
        out = subprocess.run(["ffprobe", "-v", "quiet", "-print_format", "json",
            "-show_streams", "-show_format", str(fp)], capture_output=True, text=True, timeout=30)
        d = json.loads(out.stdout or "{}")
        v = next((s for s in d.get("streams", []) if s.get("codec_type") == "video"), {})
        return {"width": v.get("width", 0), "height": v.get("height", 0),
                "duration": float(d.get("format", {}).get("duration") or 0)}
    except Exception: return {"width": 0, "height": 0, "duration": 0}

def thumb(fp):
    t = THUMBS / (hashlib.sha1(fp.name.encode()).hexdigest()[:16] + ".jpg")
    if t.exists(): return t
    if fp.suffix.lower() in IMAGE_EXTS:
        try: shutil.copy(fp, t); return t
        except Exception: return None
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-v", "error", "-ss", "1", "-i", str(fp),
            "-frames:v", "1", "-vf", "scale=480:-2", str(t)], timeout=60)
        if t.exists(): return t
    return None

def file_info(fp):
    kind = "photo" if fp.suffix.lower() in IMAGE_EXTS else "video"
    pr = probe(fp) if kind == "video" else {}
    return {"id": f"uploads/{fp.name}", "name": fp.name, "kind": kind,
            "size": fp.stat().st_size, "thumb_url": f"/thumb/{quote(fp.name)}",
            "media_url": f"/media/{quote(fp.name)}", **pr}

def public_post(p):
    out = dict(p); out["status_label"] = LABELS.get(p.get("status"), "Chờ đăng")
    try:
        fp = resolve(p["file_id"]); out["thumb_url"] = f"/thumb/{quote(fp.name)}"
        out["media_url"] = f"/media/{quote(fp.name)}"; out["display_name"] = fp.name
    except Exception: out["thumb_url"] = ""; out["display_name"] = ""
    return out

def create_post(req):
    fids = [str(x) for x in (req.get("file_ids") or []) if x]
    if not fids: raise ValueError("Chưa chọn video hoặc ảnh để đăng.")
    paths = [resolve(f) for f in fids]
    kinds = {"photo" if p.suffix.lower() in IMAGE_EXTS else "video" for p in paths}
    if len(kinds) > 1: raise ValueError("Không trộn video với ảnh trong một bài.")
    media_type = kinds.pop()
    if media_type == "video" and len(fids) > 1: raise ValueError("Mỗi bài chỉ đăng 1 video.")
    platforms = [p for p in (req.get("platforms") or []) if p in pub.PLATFORMS]
    if not platforms: raise ValueError("Chưa chọn nền tảng nào để đăng.")
    now = time.time(); sched = req.get("schedule_at")
    sched = now if sched in (None, "", 0) else float(sched)
    if sched < now - 60: raise ValueError("Giờ đăng đã qua, hãy chọn giờ trong tương lai.")
    post = {"id": uuid.uuid4().hex, "file_id": fids[0], "file_ids": fids,
        "media_type": media_type, "title": str(req.get("title") or paths[0].stem).strip(),
        "caption": str(req.get("caption") or ""), "hashtags": str(req.get("hashtags") or ""),
        "privacy": str(req.get("privacy") or "public"),
        "format": req.get("format") if req.get("format") in ("reels", "video", "photo", "story")
                  else ("reels" if media_type == "video" else "photo"),
        "platforms": platforms, "overrides": req.get("overrides") or {},
        "schedule_at": sched, "created_at": now, "status": "queued",
        "results": {p: {"status": "queued", "url": "", "error": ""} for p in platforms}}
    posts[post["id"]] = post; save_posts(); return post

def public_urls(post):
    base = (os.environ.get("PUBLIC_BASE_URL") or "").rstrip("/")
    if not base: return []
    exp = int(time.time()) + 86400; urls = []
    for fid in post.get("file_ids") or [post["file_id"]]:
        name = Path(str(fid).partition("/")[2]).name
        sig = hmac.new(SECRET, f"uploads/{name}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]
        urls.append(f"{base}/public-media/{quote(name)}?exp={exp}&sig={sig}")
    return urls

def run_post(post):
    post["status"] = "posting"; save_posts()
    for platform in post["platforms"]:
        if post["results"].get(platform, {}).get("status") == "done": continue
        post["results"][platform] = {"status": "posting", "url": "", "error": ""}; save_posts()
        try:
            if post.get("media_type") == "photo":
                url = pub.publish_photo(platform, post,
                    [resolve(f) for f in post["file_ids"]], public_urls(post))
            else:
                url = pub.publish(platform, post, resolve(post["file_id"]))
            post["results"][platform] = {"status": "done", "url": url, "error": ""}
        except Exception as e:
            post["results"][platform] = {"status": "failed", "url": "", "error": str(e)[-600:]}
        save_posts()
    post["status"] = "done" if all(r["status"] == "done" for r in post["results"].values()) else "failed"
    post["finished_at"] = time.time(); save_posts()

def scheduler():
    while True:
        try:
            due = [p for p in list(posts.values())
                   if p["status"] == "queued" and p["schedule_at"] <= time.time()]
            for p in sorted(due, key=lambda x: x["schedule_at"]):
                if p["status"] == "queued": run_post(p)
        except Exception: traceback.print_exc()
        time.sleep(5)

class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    def log_message(self, *a): pass
    def authed(self):
        if not PASSWORD: return True
        c = self.headers.get("Cookie", "")
        m = re.search(r"dangbai=([0-9a-f.]+)", c)
        if not m: return False
        exp, _, sig = m.group(1).partition(".")
        good = hmac.new(SECRET, exp.encode(), hashlib.sha256).hexdigest()[:32]
        return exp.isdigit() and int(exp) > time.time() and hmac.compare_digest(sig, good)
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code); self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body))); self.end_headers(); self.wfile.write(body)
    def read_json(self):
        n = int(self.headers.get("Content-Length") or 0)
        return json.loads(self.rfile.read(n) or b"{}")
    def send_file(self, fp, download=False):
        fp = Path(fp)
        if not fp.exists(): return self.send_json({"error": "Không thấy file."}, 404)
        size = fp.stat().st_size; start, end = 0, size - 1
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)", rng)
        if m and (m.group(1) or m.group(2)):
            start = int(m.group(1)) if m.group(1) else max(0, size - int(m.group(2)))
            end = int(m.group(2)) if m.group(2) and m.group(1) else size - 1
            end = min(end, size - 1)
        self.send_response(206 if m else 200)
        self.send_header("Content-Type", mimetypes.guess_type(fp.name)[0] or "application/octet-stream")
        self.send_header("Accept-Ranges", "bytes")
        if m: self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Length", str(end - start + 1))
        if download: self.send_header("Content-Disposition", f'attachment; filename="{fp.name}"')
        self.end_headers()
        with open(fp, "rb") as f:
            f.seek(start); left = end - start + 1
            while left > 0:
                chunk = f.read(min(262144, left))
                if not chunk: break
                self.wfile.write(chunk); left -= len(chunk)
    def do_GET(self):
        u = urlparse(self.path); path = u.path
        if path == "/api/health":
            return self.send_json({"ok": True, "app": "DUY NGUYỄN – ĐĂNG BÀI STUDIO",
                                   "auth_required": bool(PASSWORD)})
        if path.startswith("/public-media/"):
            q = parse_qs(u.query); name = Path(unquote(path[14:])).name
            exp = q.get("exp", ["0"])[0]; sig = q.get("sig", [""])[0]
            good = hmac.new(SECRET, f"uploads/{name}.{exp}".encode(), hashlib.sha256).hexdigest()[:32]
            if not exp.isdigit() or int(exp) < time.time() or not hmac.compare_digest(sig, good):
                return self.send_json({"error": "Link đã hết hạn."}, 403)
            return self.send_file(UPLOADS / name)
        if path in ("/", "/index.html"):
            return self.send_file(BASE / "static" / "index.html")
        if not self.authed(): return self.send_json({"error": "Chưa đăng nhập."}, 401)
        if path == "/api/state":
            files = [file_info(p) for p in sorted(UPLOADS.iterdir(), key=lambda x: -x.stat().st_mtime)
                     if p.suffix.lower() in IMAGE_EXTS | VIDEO_EXTS]
            return self.send_json({"connections": pub.connection_status(),
                "posts": [public_post(p) for p in sorted(posts.values(),
                          key=lambda x: -x["created_at"])], "files": files})
        if path.startswith("/thumb/"):
            fp = UPLOADS / Path(unquote(path[7:])).name; t = thumb(fp)
            return self.send_file(t) if t else self.send_json({"error": "Chưa có hình thu nhỏ."}, 404)
        if path.startswith("/media/"):
            return self.send_file(UPLOADS / Path(unquote(path[7:])).name)
        return self.send_json({"error": "Không thấy trang."}, 404)
    def do_POST(self):
        path = urlparse(self.path).path
        try:
            if path == "/api/login":
                req = self.read_json()
                if PASSWORD and not hmac.compare_digest(str(req.get("password", "")), PASSWORD):
                    return self.send_json({"error": "Mật khẩu chưa đúng."}, 401)
                exp = str(int(time.time()) + 30 * 86400)
                sig = hmac.new(SECRET, exp.encode(), hashlib.sha256).hexdigest()[:32]
                body = b'{"ok":true}'
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Set-Cookie", f"dangbai={exp}.{sig}; Path=/; Max-Age=2592000; HttpOnly; SameSite=Lax")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body); return
            if not self.authed(): return self.send_json({"error": "Chưa đăng nhập."}, 401)
            if path == "/api/upload":
                # multipart don gian: doc toan bo, tach theo boundary
                ctype = self.headers.get("Content-Type", "")
                m = re.search(r"boundary=(.+)", ctype)
                n = int(self.headers.get("Content-Length") or 0)
                if not m or n > 600 * 1024 * 1024:
                    return self.send_json({"error": "File quá lớn hoặc không hợp lệ."}, 400)
                body = self.rfile.read(n); boundary = m.group(1).strip().encode()
                saved = []
                for part in body.split(b"--" + boundary):
                    hm = re.search(rb'filename="([^"]+)"', part)
                    if not hm: continue
                    name = safe_name(hm.group(1).decode("utf-8", "ignore"))
                    ext = Path(name).suffix.lower()
                    if ext not in IMAGE_EXTS | VIDEO_EXTS: continue
                    data = part.split(b"\r\n\r\n", 1)[1].rstrip(b"\r\n")
                    fp = UPLOADS / f"{int(time.time())}_{uuid.uuid4().hex[:6]}_{name}"
                    fp.write_bytes(data); thumb(fp); saved.append(file_info(fp))
                if not saved: return self.send_json({"error": "Chưa chọn file video/ảnh hợp lệ."}, 400)
                return self.send_json({"ok": True, "files": saved})
            if path == "/api/posts":
                return self.send_json({"ok": True, "post": public_post(create_post(self.read_json()))})
            m = re.match(r"/api/posts/([0-9a-f]+)/(cancel|retry|delete|reschedule)$", path)
            if m:
                post = posts.get(m.group(1))
                if not post: return self.send_json({"error": "Không thấy bài."}, 404)
                act = m.group(2)
                if act == "cancel":
                    if post["status"] == "posting": raise ValueError("Bài đang đăng, chưa huỷ được.")
                    post["status"] = "cancelled"
                elif act == "retry":
                    for p, r in post["results"].items():
                        if r["status"] != "done": r.update(status="queued", error="")
                    post["status"] = "queued"; post["schedule_at"] = time.time()
                elif act == "reschedule":
                    sched = float(self.read_json().get("schedule_at") or 0)
                    if sched < time.time() - 60: raise ValueError("Giờ đăng đã qua.")
                    post["schedule_at"] = sched; post["status"] = "queued"
                elif act == "delete":
                    if post["status"] == "posting": raise ValueError("Bài đang đăng, chưa xoá được.")
                    del posts[post["id"]]
                save_posts(); return self.send_json({"ok": True})
            m = re.match(r"/api/connections/(\w+)(?:/(delete|test))?$", path)
            if m:
                platform, act = m.group(1), m.group(2)
                if act == "delete": return self.send_json(pub.delete_connection(platform))
                if act == "test": return self.send_json(pub.test_connection(platform))
                return self.send_json(pub.save_connection(platform, self.read_json()))
            if path == "/api/delete-file":
                fp = resolve(self.read_json().get("id", ""))
                if any(p["status"] in ("queued", "posting") and
                       f"uploads/{fp.name}" in p.get("file_ids", []) for p in posts.values()):
                    raise ValueError("File đang chờ đăng, huỷ bài trước khi xoá.")
                fp.unlink(missing_ok=True); return self.send_json({"ok": True})
            return self.send_json({"error": "Không thấy chức năng."}, 404)
        except ValueError as e:
            return self.send_json({"error": str(e)}, 400)
        except Exception as e:
            traceback.print_exc(); return self.send_json({"error": str(e)[-400:]}, 500)

if __name__ == "__main__":
    load_posts()
    threading.Thread(target=scheduler, daemon=True).start()
    port = int(os.environ.get("PORT") or 8766)
    print(f"DUY NGUYEN DANG BAI STUDIO nghe cong {port}, DATA_DIR={DATA}")
    ThreadingHTTPServer(("0.0.0.0", port), Handler).serve_forever()
