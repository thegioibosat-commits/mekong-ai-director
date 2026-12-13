#!/usr/bin/env python3
"""Phase 2: AAC 320k nhạc thật phức tạp, ghép khác res/FPS, video dài 1/3/5/10 phút.
Chạy: python3 tests/test_phase2.py [aac|mixed|long|all]
Kết quả: tests/results-phase2.json (gộp dần theo mục). File lớn tự xóa sau đo."""
import json, os, resource, shutil, subprocess, sys, time, wave
from pathlib import Path
os.environ.setdefault("STUDIO_FFMPEG_THREADS", "2")
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import studio_core as core

WORK = ROOT / "tests" / "work-phase2"
WORK.mkdir(parents=True, exist_ok=True)
RESULTS = ROOT / "tests" / "results-phase2.json"

def load_results():
    try:
        return json.loads(RESULTS.read_text())
    except Exception:
        return {}

def save_results(data):
    RESULTS.write_text(json.dumps(data, ensure_ascii=False, indent=1))

def timed(fn):
    t0 = time.time()
    out = fn()
    dt = time.time() - t0
    peak_mb = resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024
    return out, round(dt, 2), round(peak_mb, 1)

def make_complex_music(path, seconds=20, sr=48000):
    """Nhạc stereo phức tạp: hợp âm đổi theo nhịp, bass, trống transient, noise."""
    import numpy as np
    rng = np.random.default_rng(42)
    t = np.arange(sr * seconds) / sr
    chords = [(220.0, 261.63, 329.63), (174.61, 220.0, 261.63),
              (196.0, 246.94, 293.66), (164.81, 196.0, 246.94)]
    left = np.zeros_like(t); right = np.zeros_like(t)
    bar = 2.0
    for i in range(int(seconds / bar)):
        seg = (t >= i * bar) & (t < (i + 1) * bar)
        tt = t[seg] - i * bar
        env = np.exp(-tt * 0.7) * (0.75 + 0.25 * np.sin(2 * np.pi * 2 * tt))
        for j, f in enumerate(chords[i % 4]):
            for harm, amp in [(1, 0.22), (2, 0.10), (3, 0.05), (4, 0.025)]:
                ph = rng.uniform(0, 6.28)
                left[seg] += amp * env * np.sin(2 * np.pi * f * harm * tt + ph)
                right[seg] += amp * env * np.sin(2 * np.pi * f * harm * 1.003 * tt + ph + 0.4)
        bass = chords[i % 4][0] / 2
        left[seg] += 0.30 * np.sin(2 * np.pi * bass * tt) * (0.6 + 0.4 * np.sin(2 * np.pi * 4 * tt))
        right[seg] += 0.30 * np.sin(2 * np.pi * bass * tt + 0.2) * (0.6 + 0.4 * np.cos(2 * np.pi * 4 * tt))
    # Trống: transient mỗi 0,5s + hihat noise xen kẽ stereo
    for beat in np.arange(0, seconds, 0.5):
        idx = int(beat * sr); n = int(0.12 * sr)
        tt = np.arange(n) / sr
        kick = 0.55 * np.sin(2 * np.pi * (120 - 60 * tt) * tt) * np.exp(-tt * 18)
        left[idx:idx + n] += kick; right[idx:idx + n] += kick * 0.9
        hidx = idx + int(0.25 * sr); hn = int(0.05 * sr)
        hat = 0.16 * rng.standard_normal(hn) * np.exp(-np.arange(hn) / sr * 60)
        left[hidx:hidx + hn] += hat; right[hidx:hidx + hn] += hat[::-1] * 0.8
    left += 0.015 * rng.standard_normal(len(t))
    right += 0.015 * rng.standard_normal(len(t))
    stereo = np.stack([left, right], axis=1)
    stereo = stereo / max(1e-9, np.abs(stereo).max()) * 0.92
    pcm = (stereo * 32767).astype("<i2")
    with wave.open(str(path), "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes(pcm.tobytes())
    return path

def ffmpeg(args):
    cmd = ["nice", "-n", "10", core.FFMPEG, "-hide_banner", "-y", "-nostats",
           "-loglevel", "error"] + [str(a) for a in args]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-800:])

def test_aac(res):
    music = make_complex_music(WORK / "music-complex.wav", 20)
    src = WORK / "aac-src.mp4"
    ffmpeg(["-f", "lavfi", "-i", "testsrc2=size=720x1280:rate=30:duration=20",
            "-i", music, "-shortest", "-c:v", "libx264", "-preset", "ultrafast",
            "-crf", "26", "-threads", "2", "-c:a", "pcm_s16le", src])
    out = WORK / "aac-reels.mp4"
    _, dt, peak = timed(lambda: core.export_separate(str(src), str(WORK), "video"))
    exported = WORK / "aac-src-reels.mp4"
    info = core.probe(exported)
    # AAC trực tiếp từ nhạc (không video) để đối chiếu
    m4a = WORK / "music.m4a"
    ffmpeg(["-i", music] + core.aac_args() + [m4a])
    minfo = core.probe(m4a)
    res["aac"] = {
        "source": "nhạc stereo phức tạp 20s: hợp âm+bass+kick+hihat+noise, 48kHz",
        "reels_export_s": dt, "child_peak_rss_mb": peak,
        "video": {k: info.get(k) for k in ("width", "height", "fps", "profile", "pix_fmt")},
        "aac_bit_rate_bps": info.get("audio_bit_rate"),
        "aac_sample_rate": info.get("sample_rate"), "aac_channels": info.get("channels"),
        "aac_direct_bit_rate_bps": minfo.get("audio_bit_rate"),
        "total_bit_rate_bps": info.get("bit_rate"),
        "pass_aac_near_320k": bool(info.get("audio_bit_rate", 0) >= 300_000),
    }
    print("AAC:", json.dumps(res["aac"], ensure_ascii=False))
    for p in (src, exported, m4a, music):
        p.unlink(missing_ok=True)
    return res

def test_mixed(res):
    specs = [("720x1280", 30, "sine=frequency=440:sample_rate=48000"),
             ("1920x1080", 24, "sine=frequency=554:sample_rate=44100"),
             ("1080x1080", 60, "sine=frequency=659:sample_rate=48000")]
    srcs = []
    for i, (size, fps, tone) in enumerate(specs):
        p = WORK / f"mixed-{i}.mp4"
        ffmpeg(["-f", "lavfi", "-i", f"testsrc2=size={size}:rate={fps}:duration=4",
                "-f", "lavfi", "-i", tone, "-t", "4", "-c:v", "libx264",
                "-preset", "ultrafast", "-crf", "26", "-threads", "2",
                "-c:a", "aac", "-ac", "2", p])
        srcs.append(str(p))
    out = WORK / "mixed-merged.mp4"
    _, dt, peak = timed(lambda: core.merge_videos(srcs, str(out), crossfade=0.5))
    info = core.probe(out)
    expected = 4 * 3 - 0.5 * 2
    res["mixed_merge"] = {
        "inputs": [f"{s}@{f}fps 4s" for s, f, _ in specs],
        "crossfade_s": 0.5, "expected_duration_s": expected,
        "duration_s": round(info["duration"], 3),
        "width": info.get("width"), "height": info.get("height"),
        "fps": info.get("fps"), "audio_codec": info.get("audio_codec"),
        "aac_bit_rate_bps": info.get("audio_bit_rate"),
        "encode_s": dt, "child_peak_rss_mb": peak,
        "size_mb": round(info["size"] / 1048576, 2),
        "pass": bool(info.get("width") == 1080 and info.get("height") == 1920
                     and abs(info["duration"] - expected) < 0.35
                     and info.get("has_audio")),
    }
    print("MIXED:", json.dumps(res["mixed_merge"], ensure_ascii=False))
    for p in srcs + [str(out)]:
        Path(p).unlink(missing_ok=True)
    return res

def test_long(res):
    rows = []
    seg_encode_rate = None
    for minutes in (1, 3, 5, 10):
        dur = minutes * 60
        src = WORK / f"long-{minutes}m.mp4"
        _, gen_s, _ = timed(lambda: ffmpeg([
            "-f", "lavfi", "-i", f"testsrc2=size=360x640:rate=15:duration={dur}",
            "-f", "lavfi", "-i", "sine=frequency=330:sample_rate=48000",
            "-f", "lavfi", "-i", "anoisesrc=color=pink:sample_rate=48000:amplitude=0.08",
            "-filter_complex", "[1:a][2:a]amix=inputs=2:duration=first[a]",
            "-map", "0:v", "-map", "[a]", "-t", str(dur),
            "-c:v", "libx264", "-preset", "ultrafast", "-crf", "30", "-threads", "2",
            "-c:a", "aac", "-b:a", "96k", "-ac", "2", src]))
        info = core.probe(src)
        mp3 = WORK / f"long-{minutes}m.mp3"
        _, mp3_s, peak1 = timed(lambda: core.extract_mp3(str(src), str(mp3)))
        mp3_info = core.probe(mp3)
        # Đoạn 6s giữa file xuất preset Reels đầy đủ (đo thật, dùng để ước lượng)
        seg = WORK / f"long-{minutes}m-seg.mp4"
        _, seg_s, peak2 = timed(lambda: core.trim_media(
            str(src), str(seg), start=dur / 2, end=dur / 2 + 6))
        seg_info = core.probe(seg)
        seg_encode_rate = seg_s / 6.0
        # Toàn bộ thời lượng ở tải mã hóa giảm (360x640 ultrafast) — kiểm tra
        # logic thời lượng dài mà không đốt CPU cho 1080x1920 12Mbps toàn file
        reduced = WORK / f"long-{minutes}m-reduced.mp4"
        _, red_s, peak3 = timed(lambda: ffmpeg([
            "-i", src, "-vf", "scale=360:640,fps=15", "-c:v", "libx264",
            "-preset", "ultrafast", "-crf", "30", "-threads", "2",
            "-c:a", "aac", "-b:a", "128k", "-ac", "2",
            "-movflags", "+faststart", reduced]))
        red_info = core.probe(reduced)
        row = {
            "minutes": minutes, "source_duration_s": round(info["duration"], 2),
            "source_size_mb": round(info["size"] / 1048576, 2),
            "generate_s": gen_s,
            "extract_mp3_full_s": mp3_s,
            "mp3_duration_s": round(mp3_info["duration"], 2),
            "mp3_size_mb": round(mp3_info["size"] / 1048576, 2),
            "trim_mid_6s_reels_encode_s": seg_s,
            "trim_seg": {k: seg_info.get(k) for k in ("width", "height", "fps")},
            "trim_seg_duration_s": round(seg_info["duration"], 2),
            "full_reduced_encode_s": red_s,
            "full_reduced_duration_s": round(red_info["duration"], 2),
            "full_reduced_size_mb": round(red_info["size"] / 1048576, 2),
            "child_peak_rss_mb": max(peak1, peak2, peak3),
            "pass": bool(abs(info["duration"] - dur) < 1.5
                         and abs(mp3_info["duration"] - dur) < 1.5
                         and abs(red_info["duration"] - dur) < 1.5
                         and seg_info.get("width") == 1080),
        }
        rows.append(row)
        print(f"LONG {minutes}m:", json.dumps(row, ensure_ascii=False))
        for p in (src, mp3, seg, reduced):
            p.unlink(missing_ok=True)
        res["long_videos"] = rows
        save_results(res)  # lưu dần, lỡ dừng vẫn còn số liệu
    if seg_encode_rate:
        res["long_videos_estimate"] = {
            "note": "ƯỚC LƯỢNG (không phải đo thật): suy từ tốc độ mã hóa đoạn 6s Reels đo thật ở trên",
            "reels_encode_s_per_video_s": round(seg_encode_rate, 2),
            "est_10min_full_reels_encode_min": round(seg_encode_rate * 600 / 60, 1),
            "est_10min_reels_size_mb_at_12mbps": round(12e6 * 600 / 8 / 1048576),
        }
    return res

if __name__ == "__main__":
    which = sys.argv[1] if len(sys.argv) > 1 else "all"
    res = load_results()
    res["phase"] = 2
    res["date"] = time.strftime("%Y-%m-%d %H:%M %Z")
    if which in ("aac", "all"):
        res = test_aac(res); save_results(res)
    if which in ("mixed", "all"):
        res = test_mixed(res); save_results(res)
    if which in ("long", "all"):
        res = test_long(res); save_results(res)
    print("RESULTS:", RESULTS)
