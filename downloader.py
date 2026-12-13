#!/usr/bin/env python3
"""VIDEO DOWNLOADER (staging) cho DUY NGUYỄN – VIDEO & AUDIO STUDIO.

Chỉ tải nội dung CÔNG KHAI qua yt-dlp + FFmpeg. Không bypass DRM/bảo vệ nội
dung, không video riêng tư, không cookies-from-browser, không vượt tường
đăng nhập. Ưu tiên bản gốc, ghép luồng bằng ffmpeg copy (yt-dlp merge),
không mã hóa lại không cần thiết (trừ chọn MP3).
"""
import ipaddress, json, os, re, shutil, signal, socket, subprocess, time
from pathlib import Path
from urllib.parse import urlparse

class DownloadError(Exception):
    pass

class JobCancelled(Exception):
    pass

MAX_MB = int(os.environ.get("STUDIO_DL_MAX_MB", "500"))
MAX_DURATION = int(os.environ.get("STUDIO_DL_MAX_DURATION", "3600"))
PROBE_TIMEOUT = int(os.environ.get("STUDIO_DL_PROBE_TIMEOUT", "90"))
DOWNLOAD_TIMEOUT = int(os.environ.get("STUDIO_DL_TIMEOUT", "1800"))

_PLATFORM_HOSTS = {
    "youtube": ("youtube.com", "youtu.be", "youtube-nocookie.com"),
    "tiktok": ("tiktok.com",),
    "facebook": ("facebook.com", "fb.watch", "fb.com"),
    "instagram": ("instagram.com",),
}
_DIRECT_EXTS = (".mp4", ".mov", ".webm", ".m4v")

def _data_dir():
    root = Path(__file__).resolve().parent
    return Path(os.environ.get("DATA_DIR") or os.environ.get("STUDIO_DATA_DIR")
                or (root / "data"))

def ytdlp_executable():
    env_bin = os.environ.get("STUDIO_YTDLP_BIN", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    here = Path(__file__).resolve().parent
    for cand in (here / ".venv-downloader" / "bin" / "yt-dlp",
                 _data_dir() / ".venv-downloader" / "bin" / "yt-dlp"):
        if cand.exists():
            return str(cand)
    return shutil.which("yt-dlp")

def downloader_status():
    exe = ytdlp_executable()
    return {"available": bool(exe), "detail": exe or "",
            "message": ("Sẵn sàng tải video công khai (Facebook/TikTok/YouTube/"
                        "Instagram/link MP4 trực tiếp)." if exe else
                        "Chưa cài yt-dlp trong máy này.")}

def detect_platform(url):
    host = (urlparse(url).hostname or "").lower()
    for name, suffixes in _PLATFORM_HOSTS.items():
        if any(host == s or host.endswith("." + s) for s in suffixes):
            return name
    if urlparse(url).path.lower().endswith(_DIRECT_EXTS):
        return "direct"
    return "unknown"

def validate_url(url):
    """SSRF-safe: http/https, không credentials, host thuộc nền tảng hỗ trợ
    hoặc link file trực tiếp, mọi IP phân giải phải là IP công khai.
    Kiểm tra lại ngay trước khi tải để giảm rủi ro DNS rebinding (yt-dlp tự
    phân giải lại khi tải nên vẫn còn rủi ro tồn dư, đã ghi trong báo cáo)."""
    url = (url or "").strip()
    if not url or len(url) > 2048:
        raise DownloadError("Link trống hoặc quá dài.")
    u = urlparse(url)
    if u.scheme not in ("http", "https"):
        raise DownloadError("Chỉ nhận link http/https.")
    if u.username or u.password:
        raise DownloadError("Link chứa thông tin đăng nhập, không nhận.")
    host = (u.hostname or "").lower()
    if (not host or "." not in host or host == "localhost"
            or host.endswith((".local", ".internal", ".lan", ".home"))):
        raise DownloadError("Link tới máy nội bộ, không nhận.")
    platform = detect_platform(url)
    if platform == "unknown":
        raise DownloadError(
            "Chưa hỗ trợ link này. Nhận: Facebook Reels, TikTok, YouTube "
            "Shorts/video, Instagram, hoặc link MP4 trực tiếp.")
    try:
        infos = socket.getaddrinfo(host, 443 if u.scheme == "https" else 80,
                                   proto=socket.IPPROTO_TCP)
    except Exception:
        raise DownloadError(f"Không phân giải được tên miền {host}.")
    if not infos:
        raise DownloadError(f"Không phân giải được tên miền {host}.")
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        # 198.18.0.0/15 là dải benchmark, một số môi trường dùng làm fake-IP
        # proxy cho mọi tên miền công khai; host vẫn bị giới hạn bởi allowlist
        # nền tảng/link trực tiếp ở trên và IP literal nội bộ vẫn bị chặn.
        if ip in ipaddress.ip_network("198.18.0.0/15"):
            continue
        if not ip.is_global:
            raise DownloadError("Link trỏ tới địa chỉ mạng nội bộ, không nhận.")
    return platform

def _run(cmd, timeout, progress_cb=None, cancel_event=None, lo=0, hi=100,
         parse_percent=False):
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True,
                            start_new_session=True)
    lines, deadline = [], time.time() + timeout
    try:
        for line in proc.stdout:
            lines.append(line.rstrip())
            if len(lines) > 300:
                lines.pop(0)
            if parse_percent and progress_cb:
                m = re.search(r"\[download\]\s+(\d{1,3}(?:\.\d+)?)%", line)
                if m:
                    progress_cb(max(lo, min(hi, lo + int(
                        (hi - lo) * float(m.group(1)) / 100))))
            if cancel_event is not None and cancel_event.is_set():
                try: os.killpg(proc.pid, signal.SIGTERM)
                except Exception: pass
                raise JobCancelled("Đã hủy tải video theo yêu cầu.")
            if time.time() > deadline:
                try: os.killpg(proc.pid, signal.SIGKILL)
                except Exception: pass
                raise DownloadError(f"Tải quá thời gian chờ ({timeout}s).")
        proc.wait(timeout=max(1, deadline - time.time()))
    except subprocess.TimeoutExpired:
        try: os.killpg(proc.pid, signal.SIGKILL)
        except Exception: pass
        raise DownloadError(f"Tải quá thời gian chờ ({timeout}s).")
    return proc.returncode, lines

def _ytdlp():
    exe = ytdlp_executable()
    if not exe:
        raise DownloadError("Chưa cài yt-dlp trong máy này nên chưa tải được.")
    return exe

def probe_url(url):
    """Đọc thông tin video công khai: ảnh bìa, tiêu đề, thời lượng, độ phân
    giải, dung lượng ước tính, chất lượng khả dụng. Không tải file."""
    platform = validate_url(url)
    exe = _ytdlp()
    rc, lines = _run([exe, "--no-playlist", "--no-warnings",
                      "--socket-timeout", "20", "-J", url], PROBE_TIMEOUT)
    if rc != 0:
        tail = " ".join(lines[-3:])[-600:]
        raise DownloadError(
            "Không đọc được video công khai từ link này (có thể video riêng "
            f"tư, cần đăng nhập, hoặc nền tảng chặn máy chủ). Chi tiết: {tail}")
    try:
        d = json.loads("\n".join(lines))
    except Exception:
        raise DownloadError("Nền tảng trả dữ liệu không đọc được.")
    fmts = d.get("formats") or []
    heights = sorted({f.get("height") for f in fmts if f.get("height")},
                     reverse=True)
    max_dim = max([max(f.get("width") or 0, f.get("height") or 0)
                   for f in fmts] or [0])
    qualities = ["original"]
    if max_dim >= 2560:
        qualities.append("4k")
    if max_dim >= 1280:
        qualities.append("1080p")
    if max_dim >= 854:
        qualities.append("720p")
    qualities.append("mp3")
    return {"platform": platform, "title": d.get("title") or "",
            "duration": d.get("duration"), "width": d.get("width"),
            "height": d.get("height"), "thumbnail": d.get("thumbnail") or "",
            "filesize_approx": d.get("filesize_approx") or d.get("filesize"),
            "heights": heights[:8], "qualities": qualities,
            "uploader": d.get("uploader") or d.get("channel") or "",
            "id": d.get("id") or ""}

# Khung giới hạn theo lớp chất lượng (giữ video dọc FHD không bị hạ oan):
_QUALITY_BOX = {"4k": (2160, 3840), "1080p": (1920, 1920), "720p": (1280, 1280)}

def _format_selector(quality):
    if quality == "mp3":
        return "ba/b"
    if quality in _QUALITY_BOX:
        w, h = _QUALITY_BOX[quality]
        return (f"bv*[width<={w}][height<={h}]+ba/"
                f"b[width<={w}][height<={h}]/bv*+ba/b")
    return "bv*+ba/b"  # original: tốt nhất nguồn có

def sanitize_stem(title, fallback="video"):
    stem = re.sub(r"[^\w\- ]+", "_", title or "", flags=re.UNICODE).strip()
    stem = re.sub(r"\s+", "-", stem)[:60].strip("-_")
    return stem or fallback

def download_url(url, out_dir, quality="original", progress_cb=None,
                 cancel_event=None, meta=None):
    """Tải 1 video công khai vào out_dir. Trả [đường dẫn file]."""
    platform = validate_url(url)  # kiểm tra lại ngay trước khi tải
    exe = _ytdlp()
    if meta is None:
        if progress_cb: progress_cb(2)
        meta = probe_url(url)
    dur = meta.get("duration") or 0
    if dur and dur > MAX_DURATION:
        raise DownloadError(
            f"Video dài {int(dur)}s vượt giới hạn {MAX_DURATION}s của tool.")
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    stem = sanitize_stem(meta.get("title"), platform)
    tmpl = str(out_dir / f"{stem}-%(id)s.%(ext)s")
    cmd = [exe, "--no-playlist", "--no-warnings", "--newline",
           "--socket-timeout", "30", "--retries", "3",
           "--max-filesize", f"{MAX_MB}M",
           "--no-progress", "--progress",
           "-f", _format_selector(quality), "-o", tmpl]
    if quality == "mp3":
        cmd += ["-x", "--audio-format", "mp3", "--audio-quality", "320K"]
    else:
        cmd += ["--merge-output-format", "mp4"]
    cmd.append(url)
    before = {p.name for p in out_dir.iterdir()}
    if progress_cb: progress_cb(5)
    rc, lines = _run(cmd, DOWNLOAD_TIMEOUT, progress_cb, cancel_event,
                     lo=5, hi=99, parse_percent=True)
    new = [p for p in out_dir.iterdir()
           if p.name not in before and p.is_file()
           and not p.name.endswith((".part", ".ytdl"))]
    if rc != 0 or not new:
        for p in new:
            p.unlink(missing_ok=True)
        tail = " ".join(lines[-3:])[-600:]
        raise DownloadError(
            "Tải không thành công (video có thể riêng tư, cần đăng nhập, "
            f"vượt giới hạn dung lượng, hoặc nền tảng chặn máy chủ). {tail}")
    # File lớn nhất là file chính (tránh file phụ nếu có)
    main = max(new, key=lambda p: p.stat().st_size)
    for p in new:
        if p != main:
            p.unlink(missing_ok=True)
    if main.stat().st_size > MAX_MB * 1024 * 1024:
        main.unlink(missing_ok=True)
        raise DownloadError(f"File vượt giới hạn {MAX_MB} MB của tool.")
    if progress_cb: progress_cb(100)
    return [str(main)]
