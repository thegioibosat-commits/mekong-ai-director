#!/usr/bin/env python3
"""DUY NGUYỄN – VIDEO & AUDIO STUDIO: lõi xử lý FFmpeg (chỉ stdlib + ffmpeg/ffprobe)."""
import json, os, shutil, signal, subprocess, threading, time
from pathlib import Path

FFMPEG = shutil.which("ffmpeg") or "ffmpeg"
FFPROBE = shutil.which("ffprobe") or "ffprobe"
THREADS = os.environ.get("STUDIO_FFMPEG_THREADS", "2")

class JobCancelled(Exception):
    pass

class DemucsUnavailable(Exception):
    pass

def probe(path):
    """Đo file thật bằng ffprobe. Trả dict duration/width/height/fps/codecs/bitrates."""
    cmd = [FFPROBE, "-v", "quiet", "-print_format", "json",
           "-show_format", "-show_streams", str(path)]
    out = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    if out.returncode != 0:
        raise RuntimeError(f"ffprobe lỗi với {Path(path).name}: {out.stderr[-500:]}")
    data = json.loads(out.stdout or "{}")
    fmt = data.get("format", {})
    info = {"path": str(path), "name": Path(path).name,
            "duration": float(fmt.get("duration") or 0),
            "size": int(fmt.get("size") or 0),
            "bit_rate": int(fmt.get("bit_rate") or 0),
            "format": fmt.get("format_name", ""), "streams": []}
    for s in data.get("streams", []):
        st = {"type": s.get("codec_type"), "codec": s.get("codec_name"),
              "bit_rate": int(s.get("bit_rate") or 0)}
        if s.get("codec_type") == "video":
            st.update(width=s.get("width"), height=s.get("height"),
                      pix_fmt=s.get("pix_fmt"), profile=s.get("profile"),
                      color_space=s.get("color_space"))
            r = s.get("avg_frame_rate") or s.get("r_frame_rate") or "0/1"
            try:
                n, d = r.split("/"); st["fps"] = round(float(n) / float(d), 3) if float(d) else 0
            except Exception:
                st["fps"] = 0
            info.update(width=st["width"], height=st["height"], fps=st["fps"],
                        video_codec=st["codec"], pix_fmt=st["pix_fmt"], profile=st["profile"])
        if s.get("codec_type") == "audio":
            st.update(sample_rate=int(s.get("sample_rate") or 0), channels=s.get("channels"),
                      profile=s.get("profile"))
            info.update(audio_codec=st["codec"], audio_profile=st["profile"],
                        sample_rate=st["sample_rate"],
                        channels=st["channels"], audio_bit_rate=st["bit_rate"])
        info["streams"].append(st)
    info["has_video"] = any(s["type"] == "video" for s in info["streams"])
    info["has_audio"] = any(s["type"] == "audio" for s in info["streams"])
    return info

def reels_video_args(width=1080, height=1920):
    """Preset Facebook Reels HD: H.264 High, yuv420p, 12M/16M, Rec.709, Fast Start."""
    return ["-c:v", "libx264", "-profile:v", "high", "-pix_fmt", "yuv420p",
            "-b:v", "12M", "-maxrate", "16M", "-bufsize", "24M",
            "-color_primaries", "bt709", "-color_trc", "bt709", "-colorspace", "bt709",
            "-movflags", "+faststart", "-threads", THREADS]

def aac_args():
    # Stereo 48 kHz, AAC-LC 320 kbps. Tín hiệu nhạc thật stereo sẽ tiệm cận
    # 320 kbps; tín hiệu sine đơn giản có thể đo thấp hơn do bộ mã hóa.
    return ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "320k",
            "-ar", "48000", "-ac", "2"]

def fill_filter(w=1080, h=1920):
    return (f"scale={w}:{h}:force_original_aspect_ratio=increase,"
            f"crop={w}:{h},setsar=1,format=yuv420p")

def run_ffmpeg(args, duration=0, progress_cb=None, cancel_event=None):
    """Chạy ffmpeg, báo tiến độ 0-100 từ -progress, hủy được (kill cả process group)."""
    cmd = [FFMPEG, "-hide_banner", "-y", "-nostats", "-progress", "pipe:1"] + [str(a) for a in args]
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, start_new_session=True)
    err_lines = []
    def drain_err():
        for line in proc.stderr:
            err_lines.append(line.rstrip())
            if len(err_lines) > 200:
                err_lines.pop(0)
    t = threading.Thread(target=drain_err, daemon=True); t.start()
    try:
        for line in proc.stdout:
            if cancel_event is not None and cancel_event.is_set():
                try: os.killpg(proc.pid, signal.SIGTERM)
                except Exception: pass
                try: proc.wait(timeout=5)
                except Exception:
                    try: os.killpg(proc.pid, signal.SIGKILL)
                    except Exception: pass
                raise JobCancelled("Đã hủy tác vụ theo yêu cầu.")
            line = line.strip()
            if line.startswith("out_time_ms=") and duration and progress_cb:
                try:
                    ms = int(line.split("=", 1)[1])
                    progress_cb(max(0, min(99, int(ms / 1_000_000 / duration * 100))))
                except Exception:
                    pass
        proc.wait()
    finally:
        t.join(timeout=2)
    if cancel_event is not None and cancel_event.is_set():
        raise JobCancelled("Đã hủy tác vụ theo yêu cầu.")
    if proc.returncode != 0:
        raise RuntimeError("FFmpeg lỗi: " + "\n".join(err_lines[-12:]))
    if progress_cb:
        progress_cb(100)
    return True

def _dur(path):
    try: return probe(path)["duration"]
    except Exception: return 0

def iphone_compatible(info):
    """iPhone Photos/Safari phát/lưu ổn định: MP4/MOV + H.264 (Baseline/
    Main/High, yuv420p) + AAC-LC (hoặc không tiếng). AV1/HEVC/VP9,
    HE-AAC, MKV/WEBM... đều cần chuyển bản iPhone."""
    if not info or not info.get("has_video"):
        return False
    if Path(info.get("name", "")).suffix.lower() not in (".mp4", ".mov", ".m4v"):
        return False
    if info.get("video_codec") != "h264":
        return False
    if (info.get("pix_fmt") or "") not in ("yuv420p", "yuvj420p"):
        return False
    if (info.get("profile") or "") not in ("Baseline", "Constrained Baseline",
                                           "Main", "High", ""):
        return False
    if info.get("has_audio"):
        if info.get("audio_codec") != "aac":
            return False
        if (info.get("audio_profile") or "") not in ("LC", ""):
            return False
    return True

def needs_iphone_version(path):
    try:
        info = probe(path)
    except Exception:
        return False, {}
    return (bool(info.get("has_video")) and not iphone_compatible(info)), info

def convert_iphone(src, dst, progress_cb=None, cancel_event=None):
    """Chuyển video sang bản iPhone: H.264 High yuv420p, giữ độ phân giải
    (trần 1080x1920), giữ fps gốc, CRF 19 preset fast, AAC-LC 256k 48kHz,
    Fast Start (moov đầu file). Ghi file tạm rồi đổi tên nguyên tử; hủy/lỗi
    thì xóa file dở, không để lại rác."""
    info = probe(src)
    dst = Path(dst)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    vf = ("scale='min(1080,iw)':'min(1920,ih)':"
          "force_original_aspect_ratio=decrease:force_divisible_by=2,"
          "setsar=1,format=yuv420p")
    args = ["-i", src, "-map", "0:v:0"]
    if info.get("has_audio"):
        args += ["-map", "0:a:0"]
    args += ["-vf", vf, "-c:v", "libx264", "-profile:v", "high",
             "-pix_fmt", "yuv420p", "-crf", "19", "-preset", "fast",
             "-color_primaries", "bt709", "-color_trc", "bt709",
             "-colorspace", "bt709", "-threads", THREADS]
    if info.get("has_audio"):
        args += ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "256k",
                 "-ar", "48000", "-ac", "2"]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", str(tmp)]
    try:
        run_ffmpeg(args, info["duration"], progress_cb, cancel_event)
        tmp.replace(dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return [str(dst)]

PREVIEW_MAX_BITRATE = 4_500_000  # trên mức này 5G dễ dừng chờ đệm

def needs_preview_proxy(info):
    """Cần bản xem trước nhẹ khi file gốc nặng cho mạng di động hoặc
    iPhone không phát trực tiếp (HEVC/AV1, moov cuối, bitrate cao như
    quay màn hình chuyển CRF19 có thể 15-30 Mbps)."""
    if not info or not info.get("has_video"):
        return False
    if not iphone_compatible(info):
        return True
    if (info.get("bit_rate") or 0) > PREVIEW_MAX_BITRATE:
        return True
    if (info.get("width") or 0) > 720 or (info.get("height") or 0) > 1280:
        return True
    return False

def make_preview_proxy(src, dst):
    """Bản xem trước nhẹ CHỈ để phát trong tool: tối đa 720x1280, 30fps,
    H.264 trần ~3,5 Mbps, AAC 128k, Fast Start, keyframe mỗi 2 giây để
    tua nhanh. File tải về vẫn là bản iPhone chất lượng đầy đủ."""
    info = probe(src)
    dst = Path(dst); dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.mp4")
    vf = ("scale='min(720,iw)':'min(1280,ih)':"
          "force_original_aspect_ratio=decrease:force_divisible_by=2,"
          "fps=30,setsar=1,format=yuv420p")
    args = ["-i", src, "-map", "0:v:0"]
    if info.get("has_audio"):
        args += ["-map", "0:a:0"]
    args += ["-vf", vf, "-c:v", "libx264", "-profile:v", "high",
             "-pix_fmt", "yuv420p", "-crf", "23", "-maxrate", "3500k",
             "-bufsize", "7000k", "-preset", "superfast",
             "-g", "60", "-keyint_min", "60", "-sc_threshold", "0",
             "-threads", THREADS]
    if info.get("has_audio"):
        args += ["-c:a", "aac", "-profile:a", "aac_low", "-b:a", "128k",
                 "-ar", "48000", "-ac", "2"]
    else:
        args += ["-an"]
    args += ["-movflags", "+faststart", str(tmp)]
    try:
        run_ffmpeg(args, info["duration"])
        tmp.replace(dst)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return str(dst)

# 1. Tách MP3 từ video
def extract_mp3(src, dst, progress_cb=None, cancel_event=None, bitrate="320k"):
    run_ffmpeg(["-i", src, "-vn", "-c:a", "libmp3lame", "-b:a", bitrate,
                "-ar", "48000", dst], _dur(src), progress_cb, cancel_event)
    return [dst]

# 2. Tách toàn bộ âm thanh (WAV không nén)
def extract_audio(src, dst, progress_cb=None, cancel_event=None):
    run_ffmpeg(["-i", src, "-vn", "-c:a", "pcm_s16le", "-ar", "48000", dst],
               _dur(src), progress_cb, cancel_event)
    return [dst]

# 3. Demucs: cài lười (lazy) — image deploy nhẹ không chứa torch.
# Lần đầu bấm tách giọng mới cài vào volume bền DATA_DIR/.venv-demucs trong
# tiến trình con (có tiến độ, hủy được, timeout); các lần sau dùng lại.
# Hậu kỳ FFmpeg hoạt động đầy đủ trước/trong khi Demucs đang cài.
# Nhận diện KHÔNG import torch (health nhẹ, mô hình chỉ nạp RAM khi tách).
_DEMUCS_CACHE = None
_DEMUCS_INSTALLING = False
_DEMUCS_INSTALL_LOCK = threading.Lock()
_DEMUCS_SPECS = ["torch==2.5.1+cpu", "torchaudio==2.5.1+cpu", "demucs==4.0.1"]

def _data_dir():
    root = Path(__file__).resolve().parent
    return Path(os.environ.get("DATA_DIR") or os.environ.get("STUDIO_DATA_DIR")
                or (root / "data"))

def _demucs_venv_dir():
    override = os.environ.get("STUDIO_DEMUCS_VENV_DIR", "").strip()
    return Path(override) if override else _data_dir() / ".venv-demucs"

def demucs_executable():
    """Tìm demucs: biến môi trường > venv cạnh app (local) > venv trên
    volume DATA_DIR > PATH. Không import torch."""
    if os.environ.get("STUDIO_DEMUCS_FORCE_MISSING") == "1":
        return None
    env_bin = os.environ.get("STUDIO_DEMUCS_BIN", "").strip()
    if env_bin and Path(env_bin).exists():
        return env_bin
    here = Path(__file__).resolve().parent
    for cand in (here / ".venv-demucs" / "bin" / "demucs",
                 _demucs_venv_dir() / "bin" / "demucs",
                 here / ".venv" / "bin" / "demucs"):
        if cand.exists():
            return str(cand)
    return shutil.which("demucs")

def _demucs_model_cached():
    """Model htdemucs đã có trong cache torch chưa (không import torch)."""
    roots = []
    if os.environ.get("TORCH_HOME"):
        roots.append(Path(os.environ["TORCH_HOME"]))
    roots += [_data_dir() / ".cache" / "torch",
              Path.home() / ".cache" / "torch", Path("/app/.cache/torch")]
    return any(any((r / "hub" / "checkpoints").glob("*.th"))
               for r in roots if (r / "hub" / "checkpoints").is_dir())

def demucs_status(refresh=False):
    global _DEMUCS_CACHE
    if _DEMUCS_CACHE is not None and not refresh and not _DEMUCS_INSTALLING:
        return dict(_DEMUCS_CACHE)
    exe = demucs_executable()
    state = "available" if exe else ("installing" if _DEMUCS_INSTALLING
                                     else "not_installed")
    _DEMUCS_CACHE = {
        "available": bool(exe), "installing": _DEMUCS_INSTALLING,
        "state": state, "detail": exe or "",
        "model_cached": bool(exe) and _demucs_model_cached(),
        "model": os.environ.get("STUDIO_DEMUCS_MODEL", "htdemucs"),
        "message": ("Demucs sẵn sàng (chỉ nạp mô hình khi bạn yêu cầu, "
                    "giới hạn luồng CPU, giải phóng RAM ngay sau xử lý)."
                    if exe else
                    "Đang cài Demucs lần đầu vào bộ nhớ bền của tool… "
                    "các chức năng hậu kỳ khác vẫn dùng bình thường."
                    if _DEMUCS_INSTALLING else
                    "Demucs chưa cài; lần đầu bấm tách giọng, tool sẽ tự cài "
                    "vào bộ nhớ bền (mất vài phút, chỉ một lần), hậu kỳ "
                    "FFmpeg vẫn dùng ngay không phải chờ.")}
    return dict(_DEMUCS_CACHE)

def _run_stream(cmd, env, progress_cb, cancel_event, timeout, lo, hi, label):
    """Chạy lệnh con, báo tiến độ lo..hi theo dòng output, hủy/timeout giết
    cả process group. Trả list dòng cuối; lỗi -> RuntimeError kèm đuôi log."""
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE,
                            stderr=subprocess.STDOUT, text=True, env=env,
                            start_new_session=True)
    lines, deadline, n = [], time.time() + timeout, 0
    try:
        for line in proc.stdout:
            n += 1
            lines.append(line.rstrip())
            if len(lines) > 200:
                lines.pop(0)
            if progress_cb:
                progress_cb(min(hi, lo + int((hi - lo) * min(1.0, n / 120))))
            if cancel_event is not None and cancel_event.is_set():
                try: os.killpg(proc.pid, signal.SIGTERM)
                except Exception: pass
                raise JobCancelled(f"Đã hủy {label} theo yêu cầu.")
            if time.time() > deadline:
                try: os.killpg(proc.pid, signal.SIGKILL)
                except Exception: pass
                raise RuntimeError(f"{label} quá thời gian chờ ({timeout}s), "
                                   "bấm lại để thử tiếp.")
        proc.wait(timeout=max(1, deadline - time.time()))
    except subprocess.TimeoutExpired:
        try: os.killpg(proc.pid, signal.SIGKILL)
        except Exception: pass
        raise RuntimeError(f"{label} quá thời gian chờ ({timeout}s), bấm lại để thử tiếp.")
    if proc.returncode != 0:
        raise RuntimeError(f"{label} lỗi: " + "\n".join(lines[-12:]))
    return lines

def ensure_demucs(progress_cb=None, cancel_event=None):
    """Trả đường dẫn demucs; chưa có thì cài lười vào DATA_DIR/.venv-demucs.
    Chỉ chạy trong tác vụ Demucs (hàng đợi 1 tác vụ), không chặn hậu kỳ."""
    global _DEMUCS_INSTALLING
    exe = demucs_executable()
    if exe:
        return exe, False
    with _DEMUCS_INSTALL_LOCK:
        exe = demucs_executable()
        if exe:
            return exe, False
        venv = _demucs_venv_dir()
        timeout = int(os.environ.get("STUDIO_DEMUCS_INSTALL_TIMEOUT", "1800"))
        env = dict(os.environ, PIP_NO_CACHE_DIR="1",
                   PIP_DISABLE_PIP_VERSION_CHECK="1",
                   HOME=str(_data_dir()), CUDA_VISIBLE_DEVICES="")
        _DEMUCS_INSTALLING = True
        demucs_status(refresh=True)
        try:
            venv.parent.mkdir(parents=True, exist_ok=True)
            if progress_cb: progress_cb(2)
            if not (venv / "bin" / "python").exists():
                _run_stream([os.environ.get("STUDIO_PYTHON", "python3"),
                             "-m", "venv", str(venv)], env, progress_cb,
                            cancel_event, 300, 2, 8, "Tạo môi trường Demucs")
            req = Path(__file__).resolve().parent / "requirements-demucs.txt"
            pip_cmd = [str(venv / "bin" / "pip"), "install", "--no-cache-dir",
                       "--timeout", "120", "--retries", "5"]
            if req.exists():
                pip_cmd += ["-r", str(req)]
            else:
                pip_cmd += ["--extra-index-url",
                            "https://download.pytorch.org/whl/cpu"] + _DEMUCS_SPECS
            _run_stream(pip_cmd, env, progress_cb, cancel_event, timeout,
                        8, 68, "Cài Demucs lần đầu")
            exe = demucs_executable()
            if not exe:
                raise DemucsUnavailable(
                    "Cài Demucs xong nhưng không thấy chương trình demucs; "
                    "bấm lại để thử tiếp.")
            if progress_cb: progress_cb(70)
            return exe, True
        finally:
            _DEMUCS_INSTALLING = False
            demucs_status(refresh=True)

def separate_demucs(src, out_dir, progress_cb=None, cancel_event=None):
    exe, installed_now = ensure_demucs(progress_cb, cancel_event)
    st = demucs_status(refresh=True)
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    # Giới hạn tài nguyên: ít luồng, CPU, segment ngắn để giảm RAM đỉnh,
    # ưu tiên thấp (nice) để không tranh CPU với dịch vụ khác.
    threads = os.environ.get("STUDIO_DEMUCS_THREADS", "2")
    env = dict(os.environ, OMP_NUM_THREADS=threads, MKL_NUM_THREADS=threads,
               TORCH_NUM_THREADS=threads, CUDA_VISIBLE_DEVICES="",
               TOKENIZERS_PARALLELISM="false")
    # Venv trên volume: model cache cũng nằm trên volume để dùng lại sau
    # restart. Venv cạnh app (local): giữ cache mặc định đã có sẵn.
    if str(_demucs_venv_dir()) in exe:
        env["HOME"] = str(_data_dir())
        env["TORCH_HOME"] = str(_data_dir() / ".cache" / "torch")
    cmd = [exe, "-n", st["model"], "--two-stems=vocals", "-d", "cpu",
           "--segment", os.environ.get("STUDIO_DEMUCS_SEGMENT", "7"),
           "--overlap", os.environ.get("STUDIO_DEMUCS_OVERLAP", "0.1"),
           "-j", "0", "--mp3", "--mp3-bitrate", "320",
           "-o", str(out_dir), str(src)]
    nice = shutil.which("nice")
    if nice:
        cmd = [nice, "-n", "10"] + cmd
    lo = 70 if installed_now else 5
    if progress_cb: progress_cb(lo)
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            text=True, env=env, start_new_session=True)
    lines = []
    import re as _re
    for line in proc.stdout:
        lines.append(line.rstrip())
        if len(lines) > 200:
            lines.pop(0)
        m = _re.search(r"(\d{1,3})%", line)
        if m and progress_cb:
            progress_cb(max(lo, min(99, lo + int((99 - lo) * int(m.group(1)) / 100))))
        if cancel_event is not None and cancel_event.is_set():
            try: os.killpg(proc.pid, signal.SIGTERM)
            except Exception: pass
            raise JobCancelled("Đã hủy tách giọng Demucs.")
    proc.wait()
    if proc.returncode != 0:
        raise RuntimeError("Demucs lỗi: " + "\n".join(lines[-12:]))
    found = sorted(out_dir.rglob("vocals.mp3")) + sorted(out_dir.rglob("no_vocals.mp3"))
    if len(found) < 2:
        raise RuntimeError("Demucs chạy xong nhưng không thấy đủ file vocals/no_vocals.")
    if progress_cb: progress_cb(100)
    return [str(p) for p in found]

# 4. Xóa tiếng, giữ hình
def mute_video(src, dst, progress_cb=None, cancel_event=None, preset=True):
    args = ["-i", src, "-an"]
    if preset:
        args += ["-vf", fill_filter()] + reels_video_args()
    else:
        args += ["-c:v", "copy"]
    args += [dst]
    run_ffmpeg(args, _dur(src), progress_cb, cancel_event)
    return [dst]

# 5. Cắt theo thời gian (video hoặc audio)
def trim_media(src, dst, start=0, end=None, progress_cb=None, cancel_event=None, preset=True):
    info = probe(src)
    dur = max(0.1, (end - start) if end else info["duration"] - start)
    args = ["-ss", str(start), "-i", src]
    if end:
        args += ["-t", str(max(0.1, end - start))]
    if info["has_video"] and Path(dst).suffix.lower() in (".mp4", ".mov", ".mkv", ".webm"):
        if preset:
            args += ["-vf", fill_filter()] + reels_video_args()
        if info["has_audio"]:
            args += aac_args()
        else:
            args += ["-an"]
    elif Path(dst).suffix.lower() == ".mp3":
        args += ["-vn", "-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000"]
    else:
        args += ["-vn"] + aac_args()
    args += [dst]
    run_ffmpeg(args, dur, progress_cb, cancel_event)
    return [dst]

# 6+7. Ghép nhiều video, chuyển cảnh chồng mờ (mặc định 0,5s; 0 = cắt thẳng)
def merge_videos(srcs, dst, crossfade=0.5, progress_cb=None, cancel_event=None,
                 width=1080, height=1920):
    if len(srcs) < 2:
        raise ValueError("Cần ít nhất 2 video để ghép.")
    infos = [probe(s) for s in srcs]
    durs = [i["duration"] for i in infos]
    cf = max(0.0, float(crossfade or 0))
    if cf > 0:
        cf = min(cf, min(durs) / 2 - 0.05) if min(durs) > 0.2 else 0
    args = []
    for s in srcs:
        args += ["-i", s]
    fc = []
    for i, info in enumerate(infos):
        fc.append(f"[{i}:v]{fill_filter(width, height)},fps=30[v{i}]")
        if info["has_audio"]:
            fc.append(f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]")
        else:
            fc.append(f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=0:{durs[i]}[a{i}]")
    if cf <= 0:
        fc.append("".join(f"[v{i}][a{i}]" for i in range(len(srcs))) +
                  f"concat=n={len(srcs)}:v=1:a=1[vout][aout]")
        total = sum(durs)
    else:
        vcur, acur, offset = "v0", "a0", durs[0] - cf
        for i in range(1, len(srcs)):
            fc.append(f"[{vcur}][v{i}]xfade=transition=fade:duration={cf}:offset={offset:.3f}[vx{i}]")
            fc.append(f"[{acur}][a{i}]acrossfade=d={cf}[ax{i}]")
            vcur, acur = f"vx{i}", f"ax{i}"
            offset += durs[i] - cf
        fc.append(f"[{vcur}]null[vout]"); fc.append(f"[{acur}]anull[aout]")
        total = sum(durs) - cf * (len(srcs) - 1)
    args += ["-filter_complex", ";".join(fc), "-map", "[vout]", "-map", "[aout]"]
    args += reels_video_args(width, height) + aac_args() + [dst]
    run_ffmpeg(args, total, progress_cb, cancel_event)
    return [dst]

# 8. Ghép nhiều đoạn nhạc liền mạch (acrossfade)
def merge_music(srcs, dst, crossfade=1.0, progress_cb=None, cancel_event=None):
    if len(srcs) < 2:
        raise ValueError("Cần ít nhất 2 đoạn nhạc để ghép.")
    durs = [_dur(s) for s in srcs]
    cf = max(0.0, min(float(crossfade or 0), min(durs) / 2 - 0.05)) if min(durs) > 0.2 else 0
    args = []
    for s in srcs:
        args += ["-i", s]
    fc = [f"[{i}:a]aresample=48000,aformat=sample_fmts=fltp:channel_layouts=stereo[a{i}]"
          for i in range(len(srcs))]
    if cf <= 0:
        fc.append("".join(f"[a{i}]" for i in range(len(srcs))) +
                  f"concat=n={len(srcs)}:v=0:a=1[aout]")
        total = sum(durs)
    else:
        cur = "a0"
        for i in range(1, len(srcs)):
            fc.append(f"[{cur}][a{i}]acrossfade=d={cf}[ax{i}]"); cur = f"ax{i}"
        fc.append(f"[{cur}]anull[aout]")
        total = sum(durs) - cf * (len(srcs) - 1)
    args += ["-filter_complex", ";".join(fc), "-map", "[aout]",
             "-c:a", "libmp3lame", "-b:a", "320k", "-ar", "48000", dst]
    run_ffmpeg(args, total, progress_cb, cancel_event)
    return [dst]

# 9. Trộn nhạc nền + tiếng gốc, âm lượng độc lập
def mix_background(video, music, dst, music_volume=0.25, original_volume=1.0,
                   progress_cb=None, cancel_event=None, preset=True):
    info = probe(video); dur = info["duration"]
    orig = (f"[0:a]volume={float(original_volume)}[orig];" if info["has_audio"] else
            f"anullsrc=channel_layout=stereo:sample_rate=48000,atrim=0:{dur}[orig];")
    args = ["-i", video, "-stream_loop", "-1", "-i", music,
            "-filter_complex",
            orig +
            f"[1:a]volume={float(music_volume)},aresample=48000[bg];"
            f"[orig][bg]amix=inputs=2:duration=first:dropout_transition=0[aout]",
            "-map", "0:v", "-map", "[aout]", "-t", str(dur)]
    if preset:
        args += ["-vf", fill_filter()] + reels_video_args()
    else:
        args += ["-c:v", "copy"]  # hình đã đúng chuẩn: không nén lại
    args += aac_args() + ["-movflags", "+faststart", dst]
    run_ffmpeg(args, dur, progress_cb, cancel_event)
    return [dst]

# 10. Tăng/giảm tốc độ video (kèm tiếng)
def change_speed(src, dst, speed=1.5, progress_cb=None, cancel_event=None, preset=True):
    speed = float(speed)
    if not (0.25 <= speed <= 4):
        raise ValueError("Tốc độ phải từ 0,25x đến 4x.")
    # atempo chỉ nhận 0.5-100 mỗi mắt xích; xích khi cần
    tempos, s = [], speed
    while s > 2.0:
        tempos.append(2.0); s /= 2.0
    while s < 0.5:
        tempos.append(0.5); s /= 0.5
    tempos.append(s)
    atempo = ",".join(f"atempo={t:.4f}" for t in tempos)
    vf = f"setpts=PTS/{speed}"
    if preset:
        vf = fill_filter() + "," + vf
    info = probe(src)
    args = ["-i", src, "-vf", vf]
    if info["has_audio"]:
        args += ["-af", atempo]
    args += (reels_video_args() if preset else ["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    args += (aac_args() if info["has_audio"] else ["-an"]) + [dst]
    run_ffmpeg(args, info["duration"] / speed, progress_cb, cancel_event)
    return [dst]

# 11. Chèn logo/chữ ký: vị trí, kích thước (% chiều rộng), độ trong suốt
def overlay_logo(video, logo, dst, position="bottom-right", size_percent=18,
                 opacity=0.85, margin=36, progress_cb=None, cancel_event=None, preset=True):
    pos = {"top-left": f"{margin}:{margin}", "top-right": f"W-w-{margin}:{margin}",
           "bottom-left": f"{margin}:H-h-{margin}",
           "bottom-right": f"W-w-{margin}:H-h-{margin}",
           "center": "(W-w)/2:(H-h)/2"}.get(position, f"W-w-{margin}:H-h-{margin}")
    base_w = 1080 if preset else (probe(video)["width"] or 1080)
    logo_w = max(16, int(base_w * float(size_percent) / 100))
    vf_base = fill_filter() if preset else "format=yuv420p"
    fc = (f"[0:v]{vf_base}[base];"
          f"[1:v]scale={logo_w}:-1,format=yuva420p,colorchannelmixer=aa={float(opacity)}[lg];"
          f"[base][lg]overlay={pos}[vout]")
    info = probe(video)
    args = ["-i", video, "-i", logo, "-filter_complex", fc, "-map", "[vout]"]
    if info["has_audio"]:
        args += ["-map", "0:a"]
    args += (reels_video_args() if preset else ["-c:v", "libx264", "-pix_fmt", "yuv420p"])
    args += (aac_args() if info["has_audio"] else ["-an"]) + [dst]
    run_ffmpeg(args, info["duration"], progress_cb, cancel_event)
    return [dst]

# 12. Cắt khung hình theo tỉ lệ
RATIOS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}
def crop_ratio(src, dst, ratio="9:16", progress_cb=None, cancel_event=None):
    if ratio not in RATIOS:
        raise ValueError(f"Tỉ lệ không hỗ trợ: {ratio}")
    w, h = RATIOS[ratio]
    info = probe(src)
    args = ["-i", src, "-vf", fill_filter(w, h)]
    args += reels_video_args(w, h)
    args += (aac_args() if info["has_audio"] else ["-an"]) + [dst]
    run_ffmpeg(args, info["duration"], progress_cb, cancel_event)
    return [dst]

# 13. Trích xuất ảnh từ video
def extract_frame(src, dst, at=1.0, progress_cb=None, cancel_event=None):
    run_ffmpeg(["-ss", str(float(at)), "-i", src, "-frames:v", "1", "-q:v", "2", dst],
               1, progress_cb, cancel_event)
    return [dst]

def make_thumbnail(src, dst, at=1.0):
    """Ảnh bìa nhỏ (rộng tối đa 360px) cho lịch sử/danh sách file.
    Thử khung tại ~1 giây, video ngắn thì lùi về khung đầu. Trả True nếu tạo được."""
    dst = Path(dst); dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_suffix(".part.jpg")
    for ss in (float(at), None):  # ảnh tĩnh không seek được -> thử không -ss
        cmd = [FFMPEG, "-hide_banner", "-y", "-nostats"]
        if ss is not None:
            cmd += ["-ss", str(ss)]
        cmd += ["-i", str(src), "-frames:v", "1", "-update", "1",
                "-vf", "scale='min(360,iw)':-2,format=yuvj420p", "-q:v", "4",
                "-threads", "1", str(tmp)]  # 1 luồng: không tranh CPU với luồng phát video
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
        except Exception:
            return False
        if r.returncode == 0 and tmp.exists() and tmp.stat().st_size > 0:
            tmp.replace(dst)
            return True
        tmp.unlink(missing_ok=True)
    return False

# 14. Xuất riêng: video / mp3 / giọng nói / nhạc nền
def export_separate(src, out_dir, kind="video", progress_cb=None, cancel_event=None):
    out_dir = Path(out_dir); out_dir.mkdir(parents=True, exist_ok=True)
    stem = Path(src).stem
    if kind == "mp3":
        return extract_mp3(src, str(out_dir / f"{stem}.mp3"), progress_cb, cancel_event)
    if kind == "audio":
        return extract_audio(src, str(out_dir / f"{stem}.wav"), progress_cb, cancel_event)
    if kind in ("vocals", "music"):
        outs = separate_demucs(src, out_dir, progress_cb, cancel_event)
        want = "vocals" if kind == "vocals" else "no_vocals"
        return [o for o in outs if want in Path(o).name] or outs
    # video: chuẩn hoá preset Reels HD, giữ tiếng gốc
    dst = str(out_dir / f"{stem}-reels.mp4")
    info = probe(src)
    args = ["-i", src, "-vf", fill_filter()] + reels_video_args()
    args += (aac_args() if info["has_audio"] else ["-an"]) + [dst]
    run_ffmpeg(args, info["duration"], progress_cb, cancel_event)
    return [dst]
