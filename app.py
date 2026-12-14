#!/usr/bin/env python3
"""DUY NGUYỄN – VIDEO & AUDIO STUDIO (local, không đăng nhập, không API trả phí).
Chạy: python3 app.py  →  http://127.0.0.1:8765
Chỉ dùng thư viện chuẩn Python + ffmpeg/ffprobe."""
import hashlib, hmac, json, mimetypes, mmap, os, re, secrets, shutil, socket
import threading, time, traceback, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse, parse_qs, unquote, quote
import studio_core as core
import downloader as dl
import publisher as pub

ROOT = Path(__file__).resolve().parent
# Railway: gắn volume tại /data và đặt DATA_DIR=/data. Local: ./data
DATA = Path(os.environ.get("DATA_DIR") or os.environ.get("STUDIO_DATA_DIR")
            or (ROOT / "data"))
UPLOADS, OUTPUTS, TMP = DATA / "uploads", DATA / "outputs", DATA / "tmp"
THUMBS = DATA / "thumbs"  # ảnh bìa lịch sử, tạo lười khi xem, có cache
PREVIEWS = DATA / "previews"  # bản xem trước nhẹ cho phát mượt trên 5G
MP3LIB = DATA / "mp3_library"  # kho trữ MP3: giữ tới khi người dùng tự xoá
MP3LIB_META = DATA / "mp3_library.json"
MP3LIB_MAX_MB = int(os.environ.get("STUDIO_MP3_LIBRARY_MAX_MB", "1024"))
HISTORY_FILE = DATA / "history.json"
POSTS_FILE = DATA / "posts.json"  # hàng đợi đăng bài đa nền tảng
for d in (UPLOADS, OUTPUTS, TMP, THUMBS, PREVIEWS, MP3LIB):
    d.mkdir(parents=True, exist_ok=True)

MAX_UPLOAD = int(os.environ.get("STUDIO_MAX_UPLOAD_MB", "500")) * 1024 * 1024
MAX_HISTORY = 200
MAX_QUEUE = int(os.environ.get("STUDIO_MAX_QUEUE", "20"))
RETENTION_DAYS = float(os.environ.get("STUDIO_RETENTION_DAYS", "14"))
MAX_DATA_MB = int(os.environ.get("STUDIO_MAX_DATA_MB", "4096"))
# Xác thực dài hạn cho service công khai: đặt STUDIO_PASSWORD (và nên đặt
# STUDIO_SECRET riêng). Không đặt mật khẩu = mở như bản local. Cookie ký
# HMAC, hạn 30 ngày, không phải đăng nhập lại liên tục trên iPhone.
STUDIO_PASSWORD = (os.environ.get("STUDIO_PASSWORD")
                   or os.environ.get("DIRECTOR_PASSWORD")
                   or os.environ.get("MEKONG_DIRECTOR_PASSWORD", ""))
STUDIO_SECRET = (os.environ.get("STUDIO_SECRET") or STUDIO_PASSWORD or "local").encode()
COOKIE_NAME = "duy_nguyen_studio"
COOKIE_DAYS = 30

def make_cookie():
    exp = int(time.time()) + COOKIE_DAYS * 86400
    sig = hmac.new(STUDIO_SECRET, f"ok.{exp}".encode(), hashlib.sha256).hexdigest()
    return f"{exp}.{sig}"

def cookie_ok(value):
    try:
        exp, sig = (value or "").split(".", 1)
        if int(exp) < time.time():
            return False
        want = hmac.new(STUDIO_SECRET, f"ok.{exp}".encode(), hashlib.sha256).hexdigest()
        return hmac.compare_digest(sig, want)
    except Exception:
        return False

def cleanup_data(force=False):
    """Dọn file tạm + file cũ quá retention + vượt trần dung lượng (cũ nhất trước).
    Không xóa file đang thuộc tác vụ queued/running."""
    removed, freed = 0, 0
    busy = set()
    for j in list(jobs.values()):
        if j.get("status") in ("queued", "running"):
            for fid in j.get("inputs") or []:
                busy.add(Path(str(fid)).name)
            for o in j.get("outputs") or []:
                busy.add(Path(str(o.get("name", ""))).name)
    for post in list(posts.values()):
        if post.get("status") in ("queued", "posting"):
            busy.add(Path(str(post.get("file_id", ""))).name)
            for _fid in post.get("file_ids") or []:
                busy.add(Path(str(_fid)).name)
    for p in list(TMP.iterdir()):
        try:
            shutil.rmtree(p, ignore_errors=True) if p.is_dir() else p.unlink(missing_ok=True)
            removed += 1
        except Exception:
            pass
    files = []
    for base in (UPLOADS, OUTPUTS):
        for p in base.iterdir():
            if p.is_file():
                files.append(p)
    now = time.time()
    if RETENTION_DAYS > 0:
        for p in list(files):
            if p.name not in busy and now - p.stat().st_mtime > RETENTION_DAYS * 86400:
                freed += p.stat().st_size; p.unlink(missing_ok=True)
                removed += 1; files.remove(p)
    # Ảnh bìa: dọn theo retention và trần 600 ảnh (cũ nhất trước), không phình vô hạn
    try:
        thumbs = sorted((p for p in THUMBS.iterdir() if p.is_file()),
                        key=lambda x: x.stat().st_mtime)
        for p in thumbs:
            if RETENTION_DAYS > 0 and now - p.stat().st_mtime > RETENTION_DAYS * 86400:
                p.unlink(missing_ok=True); removed += 1
        thumbs = [p for p in thumbs if p.exists()]
        for p in thumbs[:-600] if len(thumbs) > 600 else []:
            p.unlink(missing_ok=True); removed += 1
        prevs = sorted((p for p in PREVIEWS.iterdir() if p.is_file()),
                       key=lambda x: x.stat().st_mtime)
        for p in prevs:
            if RETENTION_DAYS > 0 and now - p.stat().st_mtime > RETENTION_DAYS * 86400:
                p.unlink(missing_ok=True); removed += 1
        prevs = [p for p in prevs if p.exists()]
        for p in prevs[:-300] if len(prevs) > 300 else []:
            p.unlink(missing_ok=True); removed += 1
    except Exception:
        pass
    total = sum(p.stat().st_size for p in files if p.exists())
    cap = MAX_DATA_MB * 1024 * 1024
    if cap > 0 and total > cap:
        for p in sorted(files, key=lambda x: x.stat().st_mtime):
            if total <= cap:
                break
            if p.name in busy or now - p.stat().st_mtime < 3600:
                continue
            freed += p.stat().st_size; total -= p.stat().st_size
            p.unlink(missing_ok=True); removed += 1
    return {"removed": removed, "freed_bytes": freed,
            "data_bytes": total, "retention_days": RETENTION_DAYS,
            "max_data_mb": MAX_DATA_MB}
jobs = {}            # id -> dict
job_queue = []       # hàng đợi FIFO, chạy 1 tác vụ/lúc để giới hạn CPU/RAM
queue_lock = threading.Lock()
queue_event = threading.Event()

def load_history():
    if HISTORY_FILE.exists():
        try:
            for j in json.loads(HISTORY_FILE.read_text()):
                j["status"] = "interrupted" if j.get("status") in ("queued", "running") else j.get("status")
                j["_cancel"] = threading.Event()
                jobs[j["id"]] = j
        except Exception:
            pass

history_lock = threading.Lock()
def save_history():
    with history_lock:
        items = sorted(jobs.values(), key=lambda x: x["created_at"], reverse=True)[:MAX_HISTORY]
        items = [{k: v for k, v in j.items() if not k.startswith("_")} for j in items]
        tmp = HISTORY_FILE.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1))
        tmp.replace(HISTORY_FILE)

def safe_name(name):
    name = Path(unquote(name or "file")).name
    name = re.sub(r"[^\w.\-À-ỹ ]+", "_", name, flags=re.UNICODE).strip() or "file"
    return name[:120]


# Tên thân thiện tiếng Việt cho giao diện: không hiện mã kỹ thuật cho người dùng
JOB_LABELS = {
    "download": "Tải video từ liên kết",
    "iphone_convert": "Chuyển bản iPhone",
    "extract_mp3": "Tách MP3",
    "extract_audio": "Tách toàn bộ âm thanh",
    "demucs": "Tách giọng nói & nhạc nền",
    "mute": "Xóa tiếng, giữ hình",
    "trim": "Cắt video / âm thanh",
    "merge_videos": "Ghép video",
    "merge_music": "Ghép nhạc",
    "mix_audio": "Trộn nhạc nền",
    "speed": "Đổi tốc độ video",
    "logo": "Chèn logo",
    "crop": "Cắt khung hình",
    "extract_frame": "Trích ảnh từ video",
    "export": "Xuất file riêng",
}
STATUS_LABELS = {
    "queued": "Đang chờ", "running": "Đang xử lý", "done": "Hoàn thành",
    "failed": "Lỗi", "cancelled": "Đã hủy", "interrupted": "Đã dừng",
}
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}
VIDEO_EXTS = {".mp4", ".mov", ".m4v", ".webm", ".mkv", ".avi"}
AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}

def clean_title(name):
    """Tên file -> tiêu đề dễ đọc: bỏ mã băm, dấu thời gian, hậu tố kỹ thuật."""
    t = Path(str(name or "")).stem
    t = re.sub(r"^\d{6}-[0-9a-f]{6}-", "", t)                 # tiền tố upload HHMMSS-hash-
    t = re.sub(r"-(?:iphone_convert|extract_mp3|extract_audio|demucs|mute|trim|"
               r"merge_videos|merge_music|mix_audio|speed|logo|crop|extract_frame|export)"
               r"-\d{8}-\d{6}-[0-9a-f]{6}", "", t)           # -<loại>-ngày-giờ-hash
    t = re.sub(r"-\d{8}-\d{6}-[0-9a-f]{6}$", "", t)
    t = re.sub(r"-iphone(?:-h264)?$", "", t)
    t = re.sub(r"-reels$", "", t)
    t = t.replace("giong-noi", "giọng nói").replace("nhac-nen", "nhạc nền")
    t = re.sub(r"\b\d{10,}\b", "", t)                        # mã số dài của nền tảng
    t = re.sub(r"[-_]+", " ", t)
    t = re.sub(r"\s+", " ", t).strip(" -_·")
    if not t:
        t = "Video chưa có tên"
    return t[0].upper() + t[1:]

def thumb_url_for(kind, name, probe=None):
    """URL ảnh bìa cho video/ảnh; âm thanh trả None để giao diện hiện biểu tượng nhạc."""
    ext = Path(str(name)).suffix.lower()
    if (probe or {}).get("has_video") or ext in IMAGE_EXTS or ext in VIDEO_EXTS:
        return f"/thumb/{kind}/{quote(Path(str(name)).name)}"
    return None

_probe_cache = {}
_probe_lock = threading.Lock()
def cached_probe(p):
    """Cache ffprobe theo file+size+mtime: /api/files không spawn hàng loạt
    ffprobe mỗi lần tải trang, tránh tranh CPU với luồng phát video."""
    st = p.stat()
    key = (str(p), st.st_size, int(st.st_mtime))
    with _probe_lock:
        hit = _probe_cache.get(key)
    if hit is not None:
        return dict(hit)
    info = core.probe(p)
    with _probe_lock:
        if len(_probe_cache) > 500:
            _probe_cache.clear()
        _probe_cache[key] = dict(info)
    return info

def file_info(path, kind):
    p = Path(path)
    info = {"id": f"{kind}/{p.name}", "name": p.name, "kind": kind,
            "size": p.stat().st_size, "url": f"/media/{kind}/{quote(p.name)}",
            "download_url": f"/media/{kind}/{quote(p.name)}?download=1"}
    try:
        info["probe"] = cached_probe(p)
    except Exception as e:
        info["probe"] = {"error": str(e)[:200]}
    pr = info["probe"]
    info["display_name"] = clean_title(p.name)
    info["thumb_url"] = thumb_url_for(kind, p.name, pr)
    info["is_audio"] = bool(pr.get("has_audio")) and not pr.get("has_video")
    info["iphone_compatible"] = core.iphone_compatible(pr)
    info["needs_iphone"] = bool(pr.get("has_video")) and not info["iphone_compatible"]
    return info

def ensure_iphone_outputs(job, outs, prog):
    """Sau mỗi tác vụ: video nào iPhone không phát/lưu được (AV1/HEVC/VP9,
    HE-AAC...) thì tự tạo thêm bản iPhone H.264 làm bản chính, giữ bản gốc
    làm bản phụ. Đã H.264+AAC-LC thì không nén lại. Hủy vẫn hủy thật; lỗi
    chuyển đổi thì giữ bản gốc và báo cảnh báo rõ, không giả thành công."""
    result = []
    for o in outs:
        need, _info = core.needs_iphone_version(o)
        if not need:
            fi = file_info(o, "outputs")
            fi["variant"] = "iphone" if fi["probe"].get("has_video") else "file"
            result.append(fi); continue
        src = Path(o)
        dst = OUTPUTS / (src.stem + "-iphone.mp4")
        if dst.resolve() == src.resolve():
            dst = OUTPUTS / (src.stem + "-iphone-h264.mp4")
        job["stage"] = "Đang chuyển sang bản iPhone…"; save_history()
        try:
            core.convert_iphone(str(src), str(dst), prog, job["_cancel"])
        except core.JobCancelled:
            raise
        except Exception as e:
            job["warning"] = ("Chưa chuyển được bản iPhone (" + str(e)[-300:] +
                              "). Bản gốc vẫn tải được, nhưng iPhone có thể không phát/lưu.")
            fi = file_info(o, "outputs"); fi["variant"] = "original"
            result.append(fi); continue
        fi = file_info(dst, "outputs"); fi["variant"] = "iphone"
        result.append(fi)
        fo = file_info(o, "outputs"); fo["variant"] = "original"
        result.append(fo)
    job["stage"] = ""
    return result

def resolve_input(fid):
    kind, _, name = str(fid).partition("/")
    base = {"uploads": UPLOADS, "outputs": OUTPUTS, "mp3_library": MP3LIB}.get(kind)
    if not base:
        raise ValueError(f"File không hợp lệ: {fid}")
    p = (base / Path(name).name).resolve()
    if base.resolve() not in p.parents or not p.exists():
        raise ValueError(f"Không thấy file: {fid}")
    return str(p)

# ---- Kho trữ MP3: lưu bền trong DATA_DIR/mp3_library, metadata JSON ----
# Không bị dọn theo retention của uploads/outputs; chỉ xoá khi người dùng
# bấm Xoá. Trần dung lượng riêng để kho không phình vô hạn.
mp3lib_lock = threading.Lock()

def _sha256_file(p):
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(256 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()

def _mp3lib_load():
    items = []
    if MP3LIB_META.exists():
        try:
            items = json.loads(MP3LIB_META.read_text())
        except Exception:
            items = []
    items = [i for i in items if (MP3LIB / Path(str(i.get("name", ""))).name).exists()]
    known = {i["name"] for i in items}
    for p in sorted(MP3LIB.iterdir()):
        if p.is_file() and p.name not in known and p.suffix.lower() == ".mp3":
            try:
                info = core.probe(p)
            except Exception:
                continue
            items.append({"id": _sha256_file(p)[:16], "name": p.name,
                          "title": clean_title(p.name),
                          "duration": info.get("duration", 0),
                          "size": p.stat().st_size,
                          "created_at": p.stat().st_mtime, "source": "Kho MP3"})
    return items

def _mp3lib_save(items):
    tmp = MP3LIB_META.with_suffix(f".{threading.get_ident()}.tmp")
    tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1))
    tmp.replace(MP3LIB_META)

def mp3lib_public(item):
    name = Path(str(item["name"])).name
    return {**item, "name": name, "file_id": f"mp3_library/{name}",
            "url": f"/media/mp3_library/{quote(name)}",
            "download_url": f"/media/mp3_library/{quote(name)}?download=1",
            "is_audio": True}

def mp3lib_list():
    with mp3lib_lock:
        items = _mp3lib_load()
        _mp3lib_save(items)
    items.sort(key=lambda x: x.get("created_at", 0), reverse=True)
    return {"tracks": [mp3lib_public(i) for i in items],
            "count": len(items),
            "total_size": sum(i.get("size", 0) for i in items),
            "max_mb": MP3LIB_MAX_MB}

def add_to_mp3_library(src, title="", source="", orig_name=""):
    """Lưu 1 file MP3 vào kho (sao chép nguyên bản, không nén lại).
    Trùng nội dung (hash) thì không lưu thêm. Trả (entry, added)."""
    src = Path(src)
    info = core.probe(src)
    if not info.get("has_audio") or info.get("audio_codec") != "mp3":
        raise ValueError("File không phải MP3 hợp lệ.")
    digest = _sha256_file(src)
    with mp3lib_lock:
        items = _mp3lib_load()
        for i in items:
            if i.get("id") == digest[:16]:
                _mp3lib_save(items)
                return mp3lib_public(i), False
        total = sum(i.get("size", 0) for i in items)
        if MP3LIB_MAX_MB > 0 and total + src.stat().st_size > MP3LIB_MAX_MB * 1024 * 1024:
            raise ValueError(f"Kho MP3 đã đầy (trần {MP3LIB_MAX_MB} MB). "
                             "Hãy xoá bớt file trong kho rồi lưu tiếp.")
        dest_name = f"{digest[:12]}-{safe_name(Path(orig_name).stem if orig_name else src.stem)}.mp3"
        dest = MP3LIB / dest_name
        if not dest.exists():
            shutil.copy2(src, dest)
        entry = {"id": digest[:16], "name": dest_name,
                 "title": (title or clean_title(src.name)).strip() or "MP3 chưa có tên",
                 "duration": info.get("duration", 0),
                 "size": dest.stat().st_size, "created_at": time.time(),
                 "source": source or "Kho MP3"}
        items.append(entry)
        _mp3lib_save(items)
        return mp3lib_public(entry), True

def delete_mp3_library(track_id):
    with mp3lib_lock:
        items = _mp3lib_load()
        hit = next((i for i in items if i.get("id") == track_id), None)
        if not hit:
            return 404, {"error": "Không thấy file trong Kho MP3."}
        name = Path(str(hit["name"])).name
        if name in busy_file_names():
            return 409, {"error": "File đang được xử lý, hãy hủy tác vụ hoặc chờ xong rồi xoá."}
        (MP3LIB / name).unlink(missing_ok=True)
        items = [i for i in items if i.get("id") != track_id]
        _mp3lib_save(items)
    return 200, {"ok": True, "message": "Đã xoá khỏi Kho MP3"}

def run_job(job):
    job["status"] = "running"; job["started_at"] = time.time(); save_history()
    cancel = job["_cancel"]
    def prog(p):
        job["progress"] = int(p)
    try:
        if job["type"] == "download":
            params = job.get("params") or {}
            meta = dl.probe_url(params.get("url", ""))
            job["source"] = meta; job["stage"] = "Đang tải video…"; save_history()
            # Tải chiếm 0-75%, chuyển bản iPhone (nếu cần) 75-99%
            outs = dl.download_url(params.get("url", ""), OUTPUTS,
                                   params.get("quality", "original"),
                                   lambda p: prog(int(p * 0.75)), cancel, meta=meta)
            job["outputs"] = ensure_iphone_outputs(
                job, outs, lambda p: prog(75 + int(p * 0.24)))
            job["status"] = "done"; job["progress"] = 100; job["stage"] = ""
            return
        inputs = [resolve_input(i) for i in job["inputs"]]
        params = job.get("params") or {}
        stamp = time.strftime("%Y%m%d-%H%M%S")
        stem = Path(inputs[0]).stem if inputs else "output"
        out = lambda suffix: str(OUTPUTS / f"{stem}-{job['type']}-{stamp}-{job['id'][:6]}{suffix}")
        t = job["type"]
        if t == "iphone_convert":
            job["stage"] = "Đang chuyển sang bản iPhone…"; save_history()
            need, _info = core.needs_iphone_version(inputs[0])
            if need:
                outs = core.convert_iphone(inputs[0], out("-iphone.mp4"), prog, cancel)
            else:
                # Đã hợp iPhone: chỉ sao chép, không nén lại
                dest = out("-iphone.mp4"); shutil.copy2(inputs[0], dest)
                outs = [dest]; prog(100)
            job["outputs"] = [dict(file_info(o, "outputs"), variant="iphone")
                              for o in outs]
            job["status"] = "done"; job["progress"] = 100; job["stage"] = ""
            return
        elif t == "extract_mp3":
            outs = core.extract_mp3(inputs[0], out(".mp3"), prog, cancel)
        elif t == "extract_audio":
            outs = core.extract_audio(inputs[0], out(".wav"), prog, cancel)
        elif t == "demucs":
            d = OUTPUTS / f"{stem}-demucs-{stamp}-{job['id'][:6]}"
            outs = core.separate_demucs(inputs[0], d, prog, cancel)
            # Đưa file kết quả ra outputs/ để tải trực tiếp
            flat = []
            for o in outs:
                dest = OUTPUTS / f"{stem}-{'giong-noi' if 'vocals' in Path(o).name and 'no_' not in Path(o).name else 'nhac-nen'}-{stamp}-{job['id'][:6]}.mp3"
                shutil.copy2(o, dest); flat.append(str(dest))
            shutil.rmtree(d, ignore_errors=True)
            outs = flat
        elif t == "mute":
            outs = core.mute_video(inputs[0], out(".mp4"), prog, cancel,
                                   preset=params.get("preset", True))
        elif t == "trim":
            suffix = ".mp3" if params.get("audio_only") else ".mp4"
            outs = core.trim_media(inputs[0], out(suffix),
                                   float(params.get("start") or 0),
                                   float(params["end"]) if params.get("end") else None,
                                   prog, cancel, preset=params.get("preset", True))
        elif t == "merge_videos":
            if params.get("music_id"):
                # Ghép video xong trộn nhạc từ Kho MP3 (lặp/cắt theo độ dài
                # video, âm lượng độc lập), không nén lại hình đã ghép.
                tmpdir = TMP / job["id"]; tmpdir.mkdir(parents=True, exist_ok=True)
                merged = str(tmpdir / "merged.mp4")
                core.merge_videos(inputs, merged,
                                  float(params.get("crossfade", 0.5)),
                                  lambda p: prog(int(p * 0.8)), cancel)
                job["stage"] = "Đang ghép nhạc từ Kho MP3…"; save_history()
                outs = core.mix_background(
                    merged, resolve_input(params["music_id"]), out(".mp4"),
                    float(params.get("music_volume", 0.25)),
                    float(params.get("original_volume", 1.0)),
                    lambda p: prog(80 + int(p * 0.2)), cancel, preset=False)
                job["stage"] = ""
            else:
                outs = core.merge_videos(inputs, out(".mp4"),
                                         float(params.get("crossfade", 0.5)), prog, cancel)
        elif t == "merge_music":
            outs = core.merge_music(inputs, out(".mp3"),
                                    float(params.get("crossfade", 1.0)), prog, cancel)
        elif t == "mix_audio":
            music = resolve_input(params["music_id"]) if params.get("music_id") \
                else (inputs[1] if len(inputs) > 1 else None)
            if not inputs or not music:
                raise ValueError("Cần chọn video trước, nhạc nền sau (hoặc chọn nhạc trong Kho MP3).")
            outs = core.mix_background(inputs[0], music, out(".mp4"),
                                       float(params.get("music_volume", 0.25)),
                                       float(params.get("original_volume", 1.0)), prog, cancel)
        elif t == "speed":
            outs = core.change_speed(inputs[0], out(".mp4"),
                                     float(params.get("speed", 1.5)), prog, cancel)
        elif t == "logo":
            if len(inputs) < 2:
                raise ValueError("Cần chọn video trước, ảnh logo sau.")
            outs = core.overlay_logo(inputs[0], inputs[1], out(".mp4"),
                                     params.get("position", "bottom-right"),
                                     float(params.get("size_percent", 18)),
                                     float(params.get("opacity", 0.85)),
                                     int(params.get("margin", 36)), prog, cancel)
        elif t == "crop":
            outs = core.crop_ratio(inputs[0], out(".mp4"), params.get("ratio", "9:16"), prog, cancel)
        elif t == "extract_frame":
            outs = core.extract_frame(inputs[0], out(".jpg"),
                                      float(params.get("at", 1.0)), prog, cancel)
        elif t == "export":
            if params.get("music_id") and params.get("kind", "video") == "video":
                # Xuất Reels HD kèm nhạc từ Kho MP3
                outs = core.mix_background(
                    inputs[0], resolve_input(params["music_id"]), out("-reels.mp4"),
                    float(params.get("music_volume", 0.25)),
                    float(params.get("original_volume", 1.0)), prog, cancel)
            else:
                outs = core.export_separate(inputs[0], OUTPUTS, params.get("kind", "video"), prog, cancel)
        else:
            raise ValueError(f"Loại tác vụ không hỗ trợ: {t}")
        job["outputs"] = ensure_iphone_outputs(job, outs, prog)
        job["status"] = "done"; job["progress"] = 100; job["stage"] = ""
    except core.JobCancelled as e:
        job["status"] = "cancelled"; job["error"] = str(e)
    except (core.DemucsUnavailable, dl.DownloadError) as e:
        job["status"] = "failed"; job["error"] = str(e)
    except Exception as e:
        job["status"] = "failed"; job["error"] = str(e)[-1500:]
        traceback.print_exc()
    finally:
        job["finished_at"] = time.time()
        if job.get("status") == "done":
            # Tự lưu MP3 kết quả (tách MP3, giọng/nhạc Demucs, tải MP3,
            # ghép nhạc…) vào Kho MP3 để lần sau ghép video chọn lại.
            saved = []
            for o in job.get("outputs") or []:
                name = Path(str(o.get("name", ""))).name
                if name.lower().endswith(".mp3") and o.get("variant") != "original" \
                        and (OUTPUTS / name).exists():
                    try:
                        entry, added = add_to_mp3_library(
                            OUTPUTS / name, title=o.get("display_name") or clean_title(name),
                            source=JOB_LABELS.get(job.get("type"), "Tác vụ xử lý"))
                        if added:
                            saved.append(entry["title"])
                    except Exception:
                        pass  # kho đầy/file lạ: không làm hỏng tác vụ chính
            if saved:
                job["mp3_library_saved"] = saved
        for o in job.get("outputs") or []:
            if o.get("variant") != "original" and o.get("probe", {}).get("has_video"):
                try: ensure_preview("outputs", OUTPUTS / o["name"])
                except Exception: pass
        # Dọn file tạm của tác vụ, không để dung lượng tăng vô hạn
        shutil.rmtree(TMP / job["id"], ignore_errors=True)
        save_history()
        try:
            cleanup_data()
        except Exception:
            pass

def worker():
    while True:
        queue_event.wait()
        with queue_lock:
            job = job_queue.pop(0) if job_queue else None
            if not job_queue:
                queue_event.clear()
        if job:
            try:
                if job["_cancel"].is_set():
                    job["status"] = "cancelled"; save_history()
                else:
                    run_job(job)
            except Exception:
                traceback.print_exc()
                job["status"] = "failed"
                job["error"] = "Lỗi nội bộ khi chạy tác vụ (xem log máy chủ)."
                try: save_history()
                except Exception: pass

def public_job(j):
    """Bản gửi cho giao diện: thêm tên tiếng Việt, tiêu đề sạch, ảnh bìa.
    Lịch sử cũ (thiếu các trường mới) cũng được bổ sung tại đây."""
    out = {k: v for k, v in j.items() if not k.startswith("_")}
    out["type_label"] = JOB_LABELS.get(j.get("type"), "Tác vụ xử lý")
    out["status_label"] = STATUS_LABELS.get(j.get("status"), "Đang xử lý")
    outs = []
    for o in j.get("outputs") or []:
        o = dict(o)
        name = o.get("name") or Path(str(o.get("id", ""))).name
        kind = o.get("kind") or str(o.get("id", "outputs/")).split("/")[0]
        if kind not in ("uploads", "outputs"):
            kind = "outputs"
        o["kind"] = kind; o["name"] = name
        o.setdefault("url", f"/media/{kind}/{quote(name)}")
        o.setdefault("download_url", f"/media/{kind}/{quote(name)}?download=1")
        o.setdefault("display_name", clean_title(name))
        if "thumb_url" not in o:
            o["thumb_url"] = thumb_url_for(kind, name, o.get("probe"))
        if "is_audio" not in o:
            pr = o.get("probe") or {}
            o["is_audio"] = (bool(pr.get("has_audio")) and not pr.get("has_video")) \
                or Path(name).suffix.lower() in AUDIO_EXTS
        outs.append(o)
    out["outputs"] = outs
    src_title = ((j.get("source") or {}).get("title") or "").strip()
    if src_title:
        out["title"] = src_title
    elif outs:
        # Ưu tiên bản iPhone/bản chính để đặt tên thẻ lịch sử
        main = next((o for o in outs if o.get("variant") != "original"), outs[0])
        out["title"] = main.get("display_name") or clean_title(main.get("name"))
    elif j.get("inputs"):
        out["title"] = clean_title(Path(str(j["inputs"][0])).name)
    else:
        out["title"] = out["type_label"]
    return out

def parse_multipart_file(path, content_type):
    """Tách multipart từ file tạm qua mmap (nhiều file, không nạp cả body vào RAM).
    Trả [(tên file, offset, độ dài)] trỏ vào file tạm."""
    m = re.search(r"boundary=(.+)", content_type or "")
    if not m:
        raise ValueError("Thiếu boundary khi tải file.")
    boundary = b"--" + m.group(1).strip().strip('"').encode()
    size = Path(path).stat().st_size
    if size == 0:
        return []
    files = []
    with open(path, "rb") as f, mmap.mmap(f.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        pos = 0
        while True:
            start = mm.find(boundary, pos)
            if start < 0:
                break
            head_start = start + len(boundary)
            if mm[head_start:head_start + 2] == b"--":
                break
            head_end = mm.find(b"\r\n\r\n", head_start)
            if head_end < 0:
                break
            head = bytes(mm[head_start:head_end])
            data_start = head_end + 4
            nxt = mm.find(b"\r\n" + boundary, data_start)
            if nxt < 0:
                break
            fm = re.search(rb'filename="([^"]*)"', head)
            if fm and fm.group(1):
                files.append((fm.group(1).decode("utf-8", "ignore"),
                              data_start, nxt - data_start))
            pos = nxt + 2
    return files

LOGIN_HTML = """<!doctype html><html lang="vi"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
<title>DUY NGUYỄN – VIDEO &amp; AUDIO STUDIO</title>
<style>body{margin:0;font-family:-apple-system,system-ui,sans-serif;background:#171310;color:#f5ead9;
display:flex;min-height:100dvh;align-items:center;justify-content:center;padding:20px;box-sizing:border-box}
.card{width:100%;max-width:420px;background:#241d18;border:1px solid #4a3a2c;border-radius:16px;padding:22px}
h1{font-size:19px}input,button{width:100%;min-height:56px;font-size:17px;border-radius:12px;
box-sizing:border-box;margin-top:12px;padding:12px}input{background:#171310;color:#f5ead9;border:1px solid #4a3a2c}
button{background:#e8a33d;color:#1d1408;font-weight:800;border:0}.err{color:#e05d4f}</style></head>
<body><form class="card" method="post" action="/login">
<h1>DUY NGUYỄN – VIDEO &amp; AUDIO STUDIO</h1>
<p>Nhập mật khẩu một lần, máy sẽ nhớ đăng nhập 30 ngày.</p>
__ERR__<input type="password" name="password" placeholder="Mật khẩu" autocomplete="current-password" required>
<button type="submit">Đăng nhập</button></form></body></html>"""

# ---- Bản xem trước nhẹ: tạo nền 1 luồng, cache, không chặn phát/tải ----
_preview_state = {}   # key -> "building" | "ready" | "error:<msg>"
_preview_lock = threading.Lock()
_preview_sem = threading.Semaphore(1)  # 1 proxy/lúc, nhường CPU cho stream

def preview_key(kind, p):
    st = p.stat()
    return hashlib.sha1(f"{kind}/{p.name}:{st.st_size}:{int(st.st_mtime)}"
                        .encode()).hexdigest()[:20]

def ensure_preview(kind, p):
    """Trả (state, url). File nhẹ sẵn -> phát thẳng file gốc. File nặng/
    HEVC/AV1 -> tạo proxy nền, giao diện hiện poster + 'Đang tải bản
    xem trước…' rồi tự phát khi xong. Tải về vẫn bản đầy đủ."""
    try:
        info = cached_probe(p)
    except Exception:
        info = {}
    if not core.needs_preview_proxy(info):
        return "ready", f"/media/{kind}/{quote(p.name)}"
    key = preview_key(kind, p)
    dst = PREVIEWS / f"{key}.mp4"
    url = f"/preview/{key}.mp4"
    if dst.exists() and dst.stat().st_size > 0:
        return "ready", url
    with _preview_lock:
        st = _preview_state.get(key)
        if st == "building":
            return "building", url
        if st and st.startswith("error:"):
            # Cho thử lại sau lỗi cũ, nhưng báo trạng thái thật lần này
            _preview_state[key] = "building"
        else:
            _preview_state[key] = "building"
    def build():
        with _preview_sem:
            try:
                if not (dst.exists() and dst.stat().st_size > 0):
                    core.make_preview_proxy(str(p), str(dst))
                with _preview_lock:
                    _preview_state[key] = "ready"
            except Exception as e:
                with _preview_lock:
                    _preview_state[key] = "error:" + str(e)[-200:]
    threading.Thread(target=build, daemon=True).start()
    return "building", url


# ---- Xoá file / mục lịch sử: chỉ trong uploads|outputs, có bảo vệ tác vụ chạy ----
def busy_file_names():
    busy=set()
    for j in list(jobs.values()):
        if j.get("status") in ("queued","running"):
            for fid in j.get("inputs") or []:
                busy.add(Path(str(fid)).name)
            for o in j.get("outputs") or []:
                busy.add(Path(str(o.get("name",""))).name)
    for post in list(posts.values()):
        if post.get("status") in ("queued", "posting"):
            busy.add(Path(str(post.get("file_id", ""))).name)
            for _fid in post.get("file_ids") or []:
                busy.add(Path(str(_fid)).name)
    return busy

def _cache_keys(kind, p):
    """Khóa ảnh bìa + bản xem trước của file (tính trước khi xoá)."""
    try:
        st=p.stat()
    except Exception:
        return []
    base=f"{kind}/{p.name}:{st.st_size}:{int(st.st_mtime)}"
    return [hashlib.sha1(base.encode()).hexdigest()[:20]]

def _delete_file_and_caches(kind, p):
    keys=_cache_keys(kind,p)
    p.unlink(missing_ok=True)
    for k in keys:
        (THUMBS/f"{k}.jpg").unlink(missing_ok=True)
        (PREVIEWS/f"{k}.mp4").unlink(missing_ok=True)
        with _preview_lock:
            _preview_state.pop(k,None)
    with _probe_lock:
        for k in [k for k in _probe_cache if k[0]==str(p)]:
            _probe_cache.pop(k,None)

def _output_refcount(name, exclude_job=None):
    n=0
    for j in jobs.values():
        if exclude_job is not None and j.get("id")==exclude_job:
            continue
        for o in j.get("outputs") or []:
            if Path(str(o.get("name",""))).name==name:
                n+=1
    return n

def delete_file(kind, name):
    """Xoá 1 file + ảnh bìa + bản xem trước + cặp bản gốc/bản iPhone trong
    cùng tác vụ; gỡ khỏi lịch sử, mục trống thì gỡ luôn. Trả (code, obj)."""
    if kind not in ("uploads","outputs") or not name or name!=Path(name).name \
            or name in (".","..") or "%" in name or "\\" in name:
        return 400, {"error":"File không hợp lệ."}
    base=UPLOADS if kind=="uploads" else OUTPUTS
    p=(base/name).resolve()
    if base.resolve() not in p.parents:
        return 400, {"error":"File không hợp lệ."}
    if name in busy_file_names():
        return 409, {"error":"File đang được xử lý, hãy hủy tác vụ hoặc chờ xong rồi xoá."}
    # Cặp bản gốc <-> bản iPhone trong cùng một tác vụ kết quả
    pair_names={name}
    if kind=="outputs":
        for j in jobs.values():
            outs=j.get("outputs") or []
            hit=[o for o in outs if Path(str(o.get("name",""))).name==name]
            if not hit:
                continue
            if hit[0].get("variant") in ("iphone","original"):
                stem=Path(name).stem
                bases={stem, stem.removesuffix("-iphone"),
                       stem.removesuffix("-iphone-h264")}
                for o in outs:
                    on=Path(str(o.get("name",""))).name
                    if o.get("variant") in ("iphone","original") and \
                            Path(on).stem.removesuffix("-iphone")\
                            .removesuffix("-iphone-h264") in bases:
                        pair_names.add(on)
    referenced=any(Path(str(o.get("name",""))).name in pair_names
                   for j in jobs.values() for o in j.get("outputs") or [])
    if not p.exists() and not referenced:
        return 404, {"error":"Không thấy file."}
    deleted=[]
    for n in sorted(pair_names):
        fp=(base/n).resolve()
        if base.resolve() in fp.parents and fp.exists():
            _delete_file_and_caches(kind, fp)
            deleted.append(n)
    # Gỡ khỏi lịch sử: outputs trùng tên; inputs chỉ gỡ khi xoá file tải lên
    for jid in list(jobs.keys()):
        j=jobs[jid]
        if kind=="outputs" and j.get("outputs"):
            j["outputs"]=[o for o in j["outputs"]
                          if Path(str(o.get("name",""))).name not in pair_names]
            if not j["outputs"] and j.get("status") not in ("queued","running"):
                del jobs[jid]
                continue
        if kind=="uploads" and j.get("inputs"):
            j["inputs"]=[i for i in j["inputs"] if Path(str(i)).name!=name]
    save_history()
    return 200, {"ok":True,"deleted":deleted,"message":"Đã xoá"}

def delete_job(jid):
    """Xoá cả mục lịch sử + mọi file kết quả của mục (trừ file dùng chung)."""
    j=jobs.get(jid)
    if not j:
        return 404, {"error":"Không thấy mục lịch sử."}
    if j.get("status") in ("queued","running"):
        return 409, {"error":"Tác vụ đang chạy, hãy hủy tác vụ trước rồi xoá."}
    deleted=[]
    for o in j.get("outputs") or []:
        name=Path(str(o.get("name",""))).name
        kind=o.get("kind") or "outputs"
        if kind not in ("uploads","outputs") or not name:
            continue
        if _output_refcount(name, exclude_job=jid)>0:
            continue
        base=UPLOADS if kind=="uploads" else OUTPUTS
        fp=(base/name).resolve()
        if base.resolve() in fp.parents and fp.exists():
            _delete_file_and_caches(kind, fp)
            deleted.append(name)
    del jobs[jid]
    save_history()
    return 200, {"ok":True,"deleted":deleted,"message":"Đã xoá"}

# ---- Đăng bài đa nền tảng: hàng đợi hẹn giờ, lưu bền posts.json ----
# Trạng thái: queued (Chờ đăng) / posting (Đang đăng) / done (Đã đăng) /
# failed (Lỗi) / cancelled (Huỷ). Kết quả từng nền tảng ghi riêng; chỉ
# "done" khi nền tảng xác nhận thật (publisher trả URL bài đăng).
posts = {}
posts_lock = threading.Lock()
POST_STATUS_LABELS = {"queued": "Chờ đăng", "posting": "Đang đăng",
                      "done": "Đã đăng", "failed": "Lỗi", "cancelled": "Huỷ"}

def load_posts():
    if POSTS_FILE.exists():
        try:
            for post in json.loads(POSTS_FILE.read_text()):
                if post.get("status") == "posting":
                    post["status"] = "queued"  # máy khởi động lại giữa chừng
                posts[post["id"]] = post
        except Exception:
            pass

def save_posts():
    with posts_lock:
        items = sorted(posts.values(), key=lambda x: x["created_at"], reverse=True)[:200]
        tmp = POSTS_FILE.with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(items, ensure_ascii=False, indent=1))
        tmp.replace(POSTS_FILE)

def public_post(post):
    out = dict(post)
    out["status_label"] = POST_STATUS_LABELS.get(post.get("status"), "Chờ đăng")
    fid = str(post.get("file_id") or (post.get("file_ids") or [""])[0])
    kind, _, name = fid.partition("/")
    if kind in ("uploads", "outputs") and name:
        base = UPLOADS if kind == "uploads" else OUTPUTS
        fp = base / Path(name).name
        out["thumb_url"] = thumb_url_for(kind, name)
        out["video_url"] = f"/media/{kind}/{quote(Path(name).name)}"
        out["display_name"] = clean_title(name)
        out["file_exists"] = fp.exists()
    return out

def create_post(req):
    fids = [str(x) for x in (req.get("file_ids") or []) if x]
    if not fids and req.get("file_id"):
        fids = [str(req["file_id"])]
    if not fids:
        raise ValueError("Chưa chọn video hoặc ảnh để đăng.")
    paths = [resolve_input(f) for f in fids]
    kinds = []
    for fp in paths:
        if Path(fp).suffix.lower() in IMAGE_EXTS:
            kinds.append("photo")
        elif cached_probe(Path(fp)).get("has_video"):
            kinds.append("video")
        else:
            raise ValueError("Chỉ đăng được video hoặc ảnh, file đã chọn không hợp lệ.")
    if len(set(kinds)) > 1:
        raise ValueError("Không trộn video với ảnh trong một bài: hãy chọn toàn video "
                         "(1 video) hoặc toàn ảnh.")
    media_type = kinds[0]
    if media_type == "video" and len(fids) > 1:
        raise ValueError("Mỗi bài chỉ đăng 1 video; nhiều ảnh thì chọn toàn ảnh.")
    fid, path = fids[0], paths[0]
    platforms = [p for p in (req.get("platforms") or []) if p in pub.PLATFORMS]
    if not platforms:
        raise ValueError("Chưa chọn nền tảng nào để đăng.")
    now = time.time()
    schedule_at = req.get("schedule_at")
    if schedule_at in (None, "", 0):
        schedule_at = now
    else:
        schedule_at = float(schedule_at)
        if schedule_at < now - 60:
            raise ValueError("Giờ đăng đã qua, hãy chọn giờ trong tương lai.")
    post = {"id": uuid.uuid4().hex, "file_id": fid, "file_ids": fids,
            "media_type": media_type,
            "title": str(req.get("title") or clean_title(Path(path).name)).strip(),
            "caption": str(req.get("caption") or ""),
            "hashtags": str(req.get("hashtags") or ""),
            "privacy": str(req.get("privacy") or "public"),
            "format": (req.get("format") if req.get("format") in ("reels", "video", "photo", "story")
                       else ("reels" if media_type == "video" else "photo")),
            "platforms": platforms,
            "overrides": req.get("overrides") or {},
            "schedule_at": schedule_at, "created_at": now,
            "status": "queued",
            "results": {p: {"status": "queued", "url": "", "error": ""}
                        for p in platforms}}
    posts[post["id"]] = post
    save_posts()
    return post

def public_media_urls(post):
    """Link ảnh công khai có chữ ký hết hạn cho Instagram/TikTok kéo về.
    Cần PUBLIC_BASE_URL; không có thì trả [] để adapter báo lỗi rõ."""
    base = (os.environ.get("PUBLIC_BASE_URL") or "").rstrip("/")
    if not base:
        return []
    exp = int(time.time()) + 86400
    urls = []
    for fid in post.get("file_ids") or [post.get("file_id", "")]:
        kind, _, name = str(fid).partition("/")
        name = Path(name).name
        sig = hmac.new(STUDIO_SECRET, f"{kind}/{name}.{exp}".encode(),
                       hashlib.sha256).hexdigest()[:32]
        urls.append(f"{base}/public-media/{kind}/{quote(name)}?exp={exp}&sig={sig}")
    return urls

def run_post(post):
    post["status"] = "posting"; post["started_at"] = time.time(); save_posts()
    try:
        path = resolve_input(post["file_id"])
    except Exception as e:
        for p in post["platforms"]:
            post["results"][p] = {"status": "failed", "url": "",
                                  "error": f"Không thấy file video: {e}"}
        post["status"] = "failed"; post["finished_at"] = time.time()
        save_posts(); return
    for platform in post["platforms"]:
        if post["results"].get(platform, {}).get("status") == "done":
            continue  # thử lại chỉ đăng nền tảng chưa xong
        post["results"][platform] = {"status": "posting", "url": "", "error": ""}
        save_posts()
        try:
            if post.get("media_type") == "photo":
                paths = [resolve_input(f) for f in
                         post.get("file_ids") or [post["file_id"]]]
                url = pub.publish_photo(platform, post, paths,
                                        public_media_urls(post))
            else:
                url = pub.publish(platform, post, path)
            post["results"][platform] = {"status": "done", "url": url, "error": ""}
        except Exception as e:
            post["results"][platform] = {"status": "failed", "url": "",
                                         "error": str(e)[-600:]}
        save_posts()
    ok = all(r.get("status") == "done" for r in post["results"].values())
    post["status"] = "done" if ok else "failed"
    post["finished_at"] = time.time(); save_posts()

def post_scheduler():
    while True:
        try:
            now = time.time()
            due = [p for p in list(posts.values())
                   if p.get("status") == "queued" and p.get("schedule_at", 0) <= now]
            for post in sorted(due, key=lambda x: x["schedule_at"]):
                if post.get("status") == "queued":
                    run_post(post)
        except Exception:
            traceback.print_exc()
        time.sleep(5)


class Handler(BaseHTTPRequestHandler):
    server_version = "DuyNguyenStudio/1.1"
    # HTTP/1.1 keep-alive: Safari gửi nhiều Range liên tiếp trên cùng kết
    # nối, không bắt tay TLS lại từng đoạn (nguyên nhân dừng chờ trên 5G).
    protocol_version = "HTTP/1.1"
    wbufsize = 1024 * 1024
    def setup(self):
        super().setup()
        try:
            self.connection.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        except Exception:
            pass
    def log_message(self, fmt, *args):
        pass
    def send_json(self, obj, code=200):
        body = json.dumps(obj, ensure_ascii=False).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)
    def read_body(self):
        n = int(self.headers.get("Content-Length") or 0)
        if n > MAX_UPLOAD:
            raise ValueError(f"File vượt giới hạn {MAX_UPLOAD // 1024 // 1024} MB.")
        return self.rfile.read(n) if n else b""

    def authed(self):
        if not STUDIO_PASSWORD:
            return True
        for part in (self.headers.get("Cookie") or "").split(";"):
            k, _, v = part.strip().partition("=")
            if k == COOKIE_NAME and cookie_ok(v):
                return True
        return False

    def send_login(self, error=""):
        body = LOGIN_HTML.replace("__ERR__",
            f'<p class="err">{error}</p>' if error else "").encode()
        self.send_response(401 if error else 200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_GET(self):
        u = urlparse(self.path); path = unquote(u.path)
        try:
            if path == "/api/health":
                # Health nhẹ cho Railway: không import torch, không cần đăng nhập
                return self.send_json({"ok": True, "app": "DUY NGUYỄN – VIDEO & AUDIO STUDIO",
                                       "demucs": core.demucs_status(),
                                       "downloader": dl.downloader_status(),
                                       "auth_required": bool(STUDIO_PASSWORD)})
            if path.startswith("/public-media/"):
                parts = path.strip("/").split("/", 2)
                q = parse_qs(u.query)
                exp = int((q.get("exp") or ["0"])[0] or 0)
                sig = (q.get("sig") or [""])[0]
                if len(parts) < 3 or parts[1] not in ("uploads", "outputs"):
                    return self.send_json({"error": "Link không hợp lệ."}, 404)
                name = Path(parts[2]).name
                want = hmac.new(STUDIO_SECRET,
                                f"{parts[1]}/{name}.{exp}".encode(),
                                hashlib.sha256).hexdigest()[:32]
                if exp < time.time() or not hmac.compare_digest(sig, want):
                    return self.send_json({"error": "Link đã hết hạn."}, 403)
                base = UPLOADS if parts[1] == "uploads" else OUTPUTS
                fp = (base / name).resolve()
                if base.resolve() not in fp.parents or not fp.exists():
                    return self.send_json({"error": "Không thấy file."}, 404)
                return self.serve_file(fp, download=False)
            if not self.authed():
                if path.startswith(("/api/", "/media/", "/thumb/", "/preview/")):
                    return self.send_json({"error": "Cần đăng nhập."}, 401)
                return self.send_login()
            if path in ("/", "/index.html"):
                body = (ROOT / "static" / "index.html").read_bytes()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers(); self.wfile.write(body)
            elif path == "/api/posts":
                items = sorted(posts.values(), key=lambda x: x["created_at"], reverse=True)
                self.send_json({"posts": [public_post(p) for p in items],
                                "connections": pub.connection_status()})
            elif path == "/api/mp3-library":
                self.send_json(mp3lib_list())
            elif path == "/api/files":
                files = [file_info(p, "uploads") for p in sorted(UPLOADS.iterdir()) if p.is_file()]
                outs = [file_info(p, "outputs") for p in sorted(OUTPUTS.iterdir()) if p.is_file()]
                self.send_json({"uploads": files, "outputs": outs})
            elif path == "/api/jobs" or path == "/api/history":
                items = sorted(jobs.values(), key=lambda x: x["created_at"], reverse=True)
                self.send_json({"jobs": [public_job(j) for j in items]})
            elif path.startswith("/api/jobs/"):
                j = jobs.get(path.split("/")[-1])
                self.send_json(public_job(j) if j else {"error": "Không thấy tác vụ."},
                               200 if j else 404)
            elif path.startswith("/api/preview/"):
                parts = path.strip("/").split("/", 3)  # api/preview/<kind>/<name>
                if len(parts) < 4 or parts[2] not in ("uploads", "outputs"):
                    return self.send_json({"error": "File không hợp lệ."}, 404)
                base = UPLOADS if parts[2] == "uploads" else OUTPUTS
                p = (base / Path(parts[3]).name).resolve()
                if base.resolve() not in p.parents or not p.exists():
                    return self.send_json({"error": "Không thấy file."}, 404)
                state, url = ensure_preview(parts[2], p)
                self.send_json({"state": state, "url": url})
            elif path.startswith("/preview/"):
                name = Path(path).name
                if not re.fullmatch(r"[0-9a-f]{20}\.mp4", name):
                    return self.send_json({"error": "Bản xem trước không hợp lệ."}, 404)
                p = (PREVIEWS / name).resolve()
                if PREVIEWS.resolve() not in p.parents or not p.exists():
                    return self.send_json({"error": "Bản xem trước chưa sẵn sàng."}, 404)
                self.serve_file(p, download=False)
            elif path.startswith("/media/"):
                self.serve_media(path, parse_qs(u.query))
            elif path.startswith("/thumb/"):
                self.serve_thumb(path)
            else:
                self.send_json({"error": "Không thấy trang."}, 404)
        except (BrokenPipeError, ConnectionResetError):
            self.close_connection = True
        except Exception as e:
            try:
                self.send_json({"error": str(e)}, 500)
            except Exception:
                self.close_connection = True

    def serve_media(self, path, query):
        parts = path.strip("/").split("/", 2)  # media/<kind>/<name>
        if len(parts) < 3 or parts[1] not in ("uploads", "outputs", "mp3_library"):
            return self.send_json({"error": "File không hợp lệ."}, 404)
        base = {"uploads": UPLOADS, "outputs": OUTPUTS,
                "mp3_library": MP3LIB}[parts[1]]
        p = (base / Path(parts[2]).name).resolve()
        if base.resolve() not in p.parents or not p.exists():
            return self.send_json({"error": "Không thấy file."}, 404)
        self.serve_file(p, download=query.get("download", ["0"])[0] == "1")

    def serve_file(self, p, download=False):
        """Phát file có Range chuẩn cho Safari/iPhone: 206 + Content-Range +
        Accept-Ranges, keep-alive HTTP/1.1, sendfile zero-copy, ETag/cache
        riêng tư để Safari không tải lại từ đầu khi tua/phát tiếp."""
        st = p.stat(); size = st.st_size
        mime = mimetypes.guess_type(p.name)[0] or "application/octet-stream"
        if p.suffix.lower() in (".mp4", ".m4v"):
            mime = "video/mp4"
        elif p.suffix.lower() == ".mp3":
            mime = "audio/mpeg"
        etag = f'"{size:x}-{int(st.st_mtime):x}"'
        if not download and self.headers.get("If-None-Match") == etag \
                and not self.headers.get("Range"):
            self.send_response(304)
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "private, max-age=3600")
            self.send_header("Content-Length", "0")
            self.end_headers(); return
        rng = self.headers.get("Range", "")
        m = re.match(r"bytes=(\d*)-(\d*)$", (rng or "").strip())
        start, end, code = 0, size - 1, 200
        if m and (m.group(1) or m.group(2)):
            if m.group(1):
                start = int(m.group(1))
                end = int(m.group(2)) if m.group(2) else size - 1
            else:  # suffix range: N byte cuối
                start = max(0, size - int(m.group(2)))
                end = size - 1
            end = min(end, size - 1); code = 206
            if start > end or start >= size:
                self.send_response(416)
                self.send_header("Content-Range", f"bytes */{size}")
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Length", "0")
                self.end_headers(); return
        length = max(0, end - start + 1) if size else 0
        self.send_response(code)
        if code == 206:
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
        self.send_header("Content-Type", mime)
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Cache-Control",
                         "private, max-age=3600" if not download else "private, no-store")
        self.send_header("Content-Disposition",
                         f"{'attachment' if download else 'inline'}; "
                         f"filename*=UTF-8''{quote(p.name)}")
        self.send_header("Content-Length", str(length))
        self.end_headers()
        if length == 0:
            return
        try:
            self.wfile.flush()
            with open(p, "rb") as f:
                sent, offset = 0, start
                while sent < length:
                    n = os.sendfile(self.connection.fileno(), f.fileno(),
                                    offset, min(4 * 1024 * 1024, length - sent))
                    if n <= 0:
                        break
                    sent += n; offset += n
        except (BrokenPipeError, ConnectionResetError, OSError):
            self.close_connection = True  # iPhone ngắt đoạn đệm: bình thường

    _thumb_locks = {}
    _thumb_locks_guard = threading.Lock()
    _thumb_sem = threading.Semaphore(2)
    def serve_thumb(self, path):
        """Ảnh bìa video/ảnh cho lịch sử: tạo lười lần đầu rồi cache trong
        DATA_DIR/thumbs. Đã qua kiểm tra đăng nhập ở do_GET."""
        parts = path.strip("/").split("/", 2)  # thumb/<kind>/<name>
        if len(parts) < 3 or parts[1] not in ("uploads", "outputs"):
            return self.send_json({"error": "Ảnh bìa không hợp lệ."}, 404)
        base = UPLOADS if parts[1] == "uploads" else OUTPUTS
        p = (base / Path(parts[2]).name).resolve()
        if base.resolve() not in p.parents or not p.exists():
            return self.send_json({"error": "Không thấy file."}, 404)
        st = p.stat()
        key = hashlib.sha1(f"{parts[1]}/{p.name}:{st.st_size}:{int(st.st_mtime)}"
                           .encode()).hexdigest()[:20]
        thumb = THUMBS / f"{key}.jpg"
        if not thumb.exists():
            with Handler._thumb_locks_guard:
                lock = Handler._thumb_locks.setdefault(key, threading.Lock())
            with lock:
                if not thumb.exists():
                    with Handler._thumb_sem:  # tối đa 2 ảnh bìa/lúc
                        ok = core.make_thumbnail(str(p), str(thumb))
                    if not ok:
                        return self.send_json({"error": "Chưa tạo được ảnh bìa."}, 404)
        body = thumb.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Cache-Control", "private, max-age=86400")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers(); self.wfile.write(body)

    def do_POST(self):
        u = urlparse(self.path); path = unquote(u.path)
        try:
            if path == "/login":
                form = parse_qs(self.read_body().decode("utf-8", "ignore"))
                pw = (form.get("password") or [""])[0]
                if STUDIO_PASSWORD and hmac.compare_digest(pw, STUDIO_PASSWORD):
                    self.send_response(303)
                    secure = "; Secure" if self.headers.get("X-Forwarded-Proto") == "https" else ""
                    self.send_header("Set-Cookie",
                        f"{COOKIE_NAME}={make_cookie()}; Path=/; Max-Age={COOKIE_DAYS*86400}; "
                        f"HttpOnly; SameSite=Lax{secure}")
                    self.send_header("Location", "/"); self.end_headers()
                else:
                    self.send_login("Mật khẩu chưa đúng, thử lại giúp em.")
                return
            if not self.authed():
                return self.send_json({"error": "Cần đăng nhập."}, 401)
            if path == "/api/upload":
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_UPLOAD:
                    return self.send_json(
                        {"error": f"File vượt giới hạn {MAX_UPLOAD // 1024 // 1024} MB."}, 413)
                tmp = TMP / f"upload-{uuid.uuid4().hex}.bin"
                remain = n
                with open(tmp, "wb") as f:  # stream xuống đĩa, không giữ RAM
                    while remain > 0:
                        chunk = self.rfile.read(min(256 * 1024, remain))
                        if not chunk:
                            break
                        f.write(chunk); remain -= len(chunk)
                try:
                    files = parse_multipart_file(tmp, self.headers.get("Content-Type", ""))
                    if not files:
                        return self.send_json({"error": "Chưa chọn file nào."}, 400)
                    saved = []
                    with open(tmp, "rb") as src:
                        for name, off, length in files:
                            dest = UPLOADS / f"{time.strftime('%H%M%S')}-{uuid.uuid4().hex[:6]}-{safe_name(name)}"
                            src.seek(off); left = length
                            with open(dest, "wb") as out:
                                while left > 0:
                                    chunk = src.read(min(256 * 1024, left))
                                    if not chunk:
                                        break
                                    out.write(chunk); left -= len(chunk)
                            saved.append(file_info(dest, "uploads"))
                            try: ensure_preview("uploads", dest)
                            except Exception: pass
                    self.send_json({"files": saved})
                finally:
                    tmp.unlink(missing_ok=True)
            elif path == "/api/download/probe":
                req = json.loads(self.read_body() or b"{}")
                try:
                    self.send_json({"ok": True, "meta": dl.probe_url(req.get("url", ""))})
                except Exception as e:
                    self.send_json({"error": str(e)}, 400)
            elif path == "/api/jobs":
                req = json.loads(self.read_body() or b"{}")
                if not req.get("type") or (not req.get("inputs")
                                           and req.get("type") != "download"):
                    return self.send_json({"error": "Thiếu loại tác vụ hoặc file đầu vào."}, 400)
                if req.get("type") == "download":
                    # Kiểm tra SSRF/nền tảng ngay khi nhận, trước khi xếp hàng
                    dl.validate_url((req.get("params") or {}).get("url", ""))
                job = {"id": uuid.uuid4().hex, "type": req["type"],
                       "inputs": req.get("inputs") or [], "params": req.get("params") or {},
                       "status": "queued", "progress": 0, "outputs": [],
                       "error": "", "created_at": time.time(), "_cancel": threading.Event()}
                with queue_lock:
                    if len(job_queue) >= MAX_QUEUE:
                        return self.send_json(
                            {"error": "Hàng đợi đang đầy, chờ tác vụ trước xong rồi gửi lại."}, 429)
                    jobs[job["id"]] = job
                    job_queue.append(job)
                queue_event.set(); save_history()
                self.send_json(public_job(job), 201)
            elif path.startswith("/api/jobs/") and path.endswith("/cancel"):
                jid = path.split("/")[-2]; j = jobs.get(jid)
                if not j:
                    return self.send_json({"error": "Không thấy tác vụ."}, 404)
                j["_cancel"].set()
                if j["status"] == "queued":
                    j["status"] = "cancelled"
                save_history()
                self.send_json(public_job(j))
            elif path == "/api/mp3-library/upload":
                n = int(self.headers.get("Content-Length") or 0)
                if n > MAX_UPLOAD:
                    return self.send_json(
                        {"error": f"File vượt giới hạn {MAX_UPLOAD // 1024 // 1024} MB."}, 413)
                tmp = TMP / f"mp3lib-{uuid.uuid4().hex}.bin"
                remain = n
                with open(tmp, "wb") as f:
                    while remain > 0:
                        chunk = self.rfile.read(min(256 * 1024, remain))
                        if not chunk:
                            break
                        f.write(chunk); remain -= len(chunk)
                try:
                    files = parse_multipart_file(tmp, self.headers.get("Content-Type", ""))
                    if not files:
                        return self.send_json({"error": "Chưa chọn file MP3 nào."}, 400)
                    saved, skipped = [], []
                    with open(tmp, "rb") as src:
                        for name, off, length in files:
                            part = TMP / f"mp3lib-part-{uuid.uuid4().hex}.mp3"
                            src.seek(off); left = length
                            with open(part, "wb") as out:
                                while left > 0:
                                    chunk = src.read(min(256 * 1024, left))
                                    if not chunk:
                                        break
                                    out.write(chunk); left -= len(chunk)
                            try:
                                if Path(name).suffix.lower() != ".mp3":
                                    raise ValueError("Chỉ lưu file .mp3 vào Kho MP3.")
                                entry, added = add_to_mp3_library(
                                    part, title=clean_title(name), source="Tải lên Kho MP3", orig_name=name)
                                # Tên hiển thị theo tên file gốc người dùng đặt
                                entry["title"] = Path(name).stem
                                with mp3lib_lock:
                                    items = _mp3lib_load()
                                    for i in items:
                                        if i.get("id") == entry["id"]:
                                            i["title"] = entry["title"]
                                    _mp3lib_save(items)
                                (saved if added else skipped).append(entry)
                            except Exception as e:
                                skipped.append({"title": Path(name).stem,
                                                "error": str(e)})
                            finally:
                                part.unlink(missing_ok=True)
                    self.send_json({"saved": saved, "skipped": skipped,
                                    **mp3lib_list()})
                finally:
                    tmp.unlink(missing_ok=True)
            elif path == "/api/mp3-library/delete":
                req = json.loads(self.read_body() or b"{}")
                code, obj = delete_mp3_library(str(req.get("id") or ""))
                self.send_json(obj, code)
            elif path == "/api/delete/file":
                req = json.loads(self.read_body() or b"{}")
                fid = str(req.get("id") or "")
                kind, _, name = fid.partition("/")
                code, obj = delete_file(kind, name)
                self.send_json(obj, code)
            elif path == "/api/delete/job":
                req = json.loads(self.read_body() or b"{}")
                code, obj = delete_job(str(req.get("id") or ""))
                self.send_json(obj, code)
            elif path == "/api/posts":
                req = json.loads(self.read_body() or b"{}")
                try:
                    post = create_post(req)
                except ValueError as e:
                    return self.send_json({"error": str(e)}, 400)
                self.send_json(public_post(post), 201)
            elif path.startswith("/api/posts/"):
                parts = path.strip("/").split("/")  # api/posts/<id>/<action>
                post = posts.get(parts[2]) if len(parts) >= 4 else None
                if not post:
                    return self.send_json({"error": "Không thấy bài đăng."}, 404)
                action = parts[3]
                if action == "cancel":
                    if post["status"] != "queued":
                        return self.send_json(
                            {"error": "Chỉ huỷ được bài đang chờ đăng."}, 409)
                    post["status"] = "cancelled"; save_posts()
                elif action == "delete":
                    if post["status"] == "posting":
                        return self.send_json(
                            {"error": "Bài đang đăng, chờ xong rồi xoá."}, 409)
                    del posts[post["id"]]; save_posts()
                    return self.send_json({"ok": True, "message": "Đã xoá bài đăng"})
                elif action == "retry":
                    if post["status"] not in ("failed", "cancelled"):
                        return self.send_json(
                            {"error": "Chỉ thử lại bài lỗi hoặc đã huỷ."}, 409)
                    for p in post["platforms"]:
                        if post["results"].get(p, {}).get("status") != "done":
                            post["results"][p] = {"status": "queued",
                                                  "url": "", "error": ""}
                    post["status"] = "queued"; post["schedule_at"] = time.time()
                    save_posts()
                elif action == "reschedule":
                    if post["status"] not in ("queued", "failed", "cancelled"):
                        return self.send_json(
                            {"error": "Bài này không đổi giờ được nữa."}, 409)
                    req = json.loads(self.read_body() or b"{}")
                    when = float(req.get("schedule_at") or 0)
                    if when < time.time() - 60:
                        return self.send_json(
                            {"error": "Giờ đăng đã qua, hãy chọn giờ trong tương lai."}, 400)
                    post["schedule_at"] = when; post["status"] = "queued"
                    save_posts()
                else:
                    return self.send_json({"error": "Thao tác không hỗ trợ."}, 404)
                self.send_json(public_post(post))
            elif path == "/api/cleanup":
                # Dọn file tạm + file quá retention/vượt trần dung lượng (cũ nhất trước)
                result = cleanup_data()
                self.send_json({"ok": True, "cleaned_temp": result["removed"], **result})
            else:
                self.send_json({"error": "Không thấy trang."}, 404)
        except Exception as e:
            self.send_json({"error": str(e)}, 400)

class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 64
    allow_reuse_address = True

def main():
    load_history()
    load_posts()
    try:
        cleanup_data()  # retention/trần dung lượng ngay khi khởi động
    except Exception:
        traceback.print_exc()
    threading.Thread(target=worker, daemon=True).start()
    threading.Thread(target=post_scheduler, daemon=True).start()
    port = int(os.environ.get("PORT", "8765"))
    # Railway cấp PORT -> nghe 0.0.0.0; local không PORT -> 127.0.0.1
    host = os.environ.get("HOST") or ("0.0.0.0" if os.environ.get("PORT") else "127.0.0.1")
    print(f"DUY NGUYỄN – VIDEO & AUDIO STUDIO: http://{host}:{port} data={DATA}")
    print("Demucs:", core.demucs_status()["message"])
    print("Đăng nhập:", "bật (cookie 30 ngày)" if STUDIO_PASSWORD else "tắt (local)")
    Server((host, port), Handler).serve_forever()

if __name__ == "__main__":
    main()
