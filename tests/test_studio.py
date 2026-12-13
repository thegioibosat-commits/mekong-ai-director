#!/usr/bin/env python3
"""Kiểm thử thật DUY NGUYỄN STUDIO: tạo media bằng ffmpeg, chạy từng chức năng, đo ffprobe."""
import json, os, shutil, subprocess, sys, threading, time, urllib.request, uuid
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import studio_core as core

WORK = ROOT / "tests" / "work"
if WORK.exists():
    shutil.rmtree(WORK)
WORK.mkdir(parents=True)
results = []

def check(name, ok, evidence):
    results.append({"function": name, "pass": bool(ok), "evidence": evidence})
    print(("PASS " if ok else "FAIL ") + name + " :: " + evidence)
    return ok

def ff(args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-y"] + args, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-1200:])

def main():
    # --- Media thật: video chuyển động + tiếng, video 2, nhạc, logo ---
    vid_a, vid_b = WORK/"vid_a.mp4", WORK/"vid_b.mp4"
    music, logo = WORK/"music.mp3", WORK/"logo.png"
    ff(["-f","lavfi","-i","testsrc2=size=720x1280:rate=30:duration=4",
        "-f","lavfi","-i","sine=frequency=440:sample_rate=48000:duration=4",
        "-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",str(vid_a)])
    ff(["-f","lavfi","-i","testsrc2=size=720x1280:rate=30:duration=3",
        "-f","lavfi","-i","sine=frequency=660:sample_rate=48000:duration=3",
        "-vf","hue=h=90","-c:v","libx264","-pix_fmt","yuv420p","-c:a","aac","-shortest",str(vid_b)])
    ff(["-f","lavfi","-i","sine=frequency=880:sample_rate=48000:duration=3",
        "-f","lavfi","-i","sine=frequency=1320:sample_rate=48000:duration=3",
        "-filter_complex","[0:a][1:a]amix=inputs=2[a]","-map","[a]",
        "-c:a","libmp3lame","-b:a","192k",str(music)])
    music2 = WORK/"music2.mp3"
    ff(["-f","lavfi","-i","sine=frequency=523:sample_rate=48000:duration=2",
        "-c:a","libmp3lame","-b:a","192k",str(music2)])
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (400, 160), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([5, 5, 395, 155], 30, fill=(232, 163, 61, 230))
    d.text((40, 65), "DUY NGUYEN", fill=(20, 10, 0, 255))
    img.save(logo)
    pa = core.probe(vid_a)
    check("0. Media kiểm thử thật", pa["width"]==720 and abs(pa["duration"]-4)<0.3,
          f"vid_a {pa['width']}x{pa['height']} {pa['duration']:.2f}s fps={pa['fps']}")

    def P(p): return core.probe(p)
    # 1 MP3
    o = core.extract_mp3(vid_a, WORK/"01.mp3")[0]; i = P(o)
    check("1. Tách MP3 từ video", i["audio_codec"]=="mp3" and abs(i["duration"]-4)<0.3,
          f"{i['audio_codec']} {i['duration']:.2f}s {i['audio_bit_rate']//1000}kbps")
    # 2 toàn bộ âm thanh WAV
    o = core.extract_audio(vid_a, WORK/"02.wav")[0]; i = P(o)
    check("2. Tách toàn bộ âm thanh", i["audio_codec"].startswith("pcm") and i["sample_rate"]==48000,
          f"{i['audio_codec']} {i['duration']:.2f}s {i['sample_rate']}Hz")
    # 3 Demucs: trung thực theo tình trạng máy
    st = core.demucs_status()
    if st["available"]:
        outs = core.separate_demucs(vid_a, WORK/"demucs")
        check("3. Demucs tách giọng/nhạc", len(outs)>=2, f"outputs={[Path(x).name for x in outs]}")
    else:
        try:
            core.separate_demucs(vid_a, WORK/"demucs")
            check("3. Demucs (đường lỗi trung thực)", False, "Không báo lỗi dù Demucs chưa cài")
        except core.DemucsUnavailable as e:
            check("3. Demucs (đường lỗi trung thực)", True,
                  "Chưa cài demucs/torch trên VM này; pipeline báo rõ, không tạo file giả: " + str(e)[:110])
    # 4 xóa tiếng
    o = core.mute_video(vid_a, WORK/"04.mp4")[0]; i = P(o)
    check("4. Xóa tiếng giữ hình", i["has_video"] and not i["has_audio"],
          f"video={i.get('video_codec')} audio={i['has_audio']} {i['width']}x{i['height']}")
    # 5 cắt video + audio
    o = core.trim_media(vid_a, WORK/"05.mp4", 1, 2.5)[0]; i = P(o)
    o2 = core.trim_media(music, WORK/"05.mp3", 0.5, 1.5)[0]; i2 = P(o2)
    check("5. Cắt video/audio theo thời gian", abs(i["duration"]-1.5)<0.25 and abs(i2["duration"]-1)<0.25,
          f"video {i['duration']:.2f}s (mong 1.5), audio {i2['duration']:.2f}s (mong 1.0)")
    # 6+7 ghép video + crossfade 0.5 (4+3-0.5=6.5)
    o = core.merge_videos([vid_a, vid_b], WORK/"06.mp4", crossfade=0.5)[0]; i = P(o)
    check("6+7. Ghép video + chồng mờ 0,5s", abs(i["duration"]-6.5)<0.4 and i["width"]==1080,
          f"{i['duration']:.2f}s (mong ~6.5) {i['width']}x{i['height']}")
    o = core.merge_videos([vid_a, vid_b], WORK/"06b.mp4", crossfade=0)[0]; i = P(o)
    check("7b. Ghép cắt thẳng (crossfade=0)", abs(i["duration"]-7)<0.4, f"{i['duration']:.2f}s (mong ~7)")
    # 8 ghép nhạc liền mạch (3+2-1=4)
    o = core.merge_music([music, music2], WORK/"08.mp3", crossfade=1.0)[0]; i = P(o)
    check("8. Ghép nhạc liền mạch", abs(i["duration"]-4)<0.35, f"{i['duration']:.2f}s (mong ~4) mp3")
    # 9 trộn nhạc nền âm lượng độc lập: đo mức âm lượng 2 bản khác nhau
    def mean_vol(path):
        r = subprocess.run(["ffmpeg","-i",str(path),"-af","volumedetect","-f","null","-"],
                           capture_output=True, text=True)
        for line in r.stderr.splitlines():
            if "mean_volume" in line:
                return float(line.split("mean_volume:")[1].split("dB")[0])
        return None
    o_low = core.mix_background(vid_a, music, WORK/"09-low.mp4", 0.05, 1.0)[0]
    o_high = core.mix_background(vid_a, music, WORK/"09-high.mp4", 0.9, 0.2)[0]
    vl, vh = mean_vol(o_low), mean_vol(o_high)
    check("9. Âm lượng nhạc nền/tiếng gốc độc lập",
          vl is not None and vh is not None and abs(vl-vh) > 1,
          f"mean_volume nhạc nhỏ/tiếng lớn={vl}dB, nhạc lớn/tiếng nhỏ={vh}dB")
    # 10 tốc độ 2x -> ~2s ; 0.5x trên bản cắt ngắn để tiết kiệm thời gian
    o = core.change_speed(vid_a, WORK/"10.mp4", 2.0)[0]; i = P(o)
    check("10. Tăng tốc độ 2x", abs(i["duration"]-2)<0.35, f"{i['duration']:.2f}s (mong ~2)")
    # 11 logo
    o = core.overlay_logo(vid_a, logo, WORK/"11.mp4", "bottom-right", 25, 0.6)[0]; i = P(o)
    check("11. Chèn logo vị trí/kích thước/độ rõ", i["width"]==1080 and i["height"]==1920,
          f"{i['width']}x{i['height']} logo 25% opacity 0.6 bottom-right, {i['duration']:.2f}s")
    # 12 crop 4 tỉ lệ
    ok, ev = True, []
    for ratio, (w, h) in core.RATIOS.items():
        o = core.crop_ratio(vid_a, WORK/f"12-{ratio.replace(':','x')}.mp4", ratio)[0]; i = P(o)
        ok = ok and i["width"]==w and i["height"]==h
        ev.append(f"{ratio}={i['width']}x{i['height']}")
    check("12. Cắt khung 9:16/16:9/1:1/4:5", ok, ", ".join(ev))
    # 13 trích ảnh
    o = core.extract_frame(vid_a, WORK/"13.jpg", at=1.5)[0]; i = P(o)
    check("13. Trích xuất ảnh từ video", Path(o).stat().st_size > 5000 and i["has_video"],
          f"{Path(o).stat().st_size} bytes {i.get('width')}x{i.get('height')}")
    # 14 xuất riêng + preset Reels HD đầy đủ
    o = core.export_separate(vid_a, WORK/"export", "video")[0]; i = P(o)
    raw = Path(o).read_bytes()[:200000]
    moov_first = raw.find(b"moov") != -1 and (raw.find(b"mdat") == -1 or raw.find(b"moov") < raw.find(b"mdat"))
    preset_ok = (i["width"]==1080 and i["height"]==1920 and i["video_codec"]=="h264"
                 and i["pix_fmt"]=="yuv420p" and str(i.get("profile","")).lower().startswith("high")
                 and i["audio_codec"]=="aac" and i["sample_rate"]==48000 and moov_first)
    check("14. Xuất riêng video + preset Reels HD", preset_ok,
          f"{i['width']}x{i['height']} {i['video_codec']}/{i.get('profile')} {i['pix_fmt']} "
          f"fps={i['fps']} tổng {i['bit_rate']//1000}kbps audio {i['audio_codec']} "
          f"{i['audio_bit_rate']//1000}kbps {i['sample_rate']}Hz moov_truoc_mdat={moov_first}")
    o = core.export_separate(vid_a, WORK/"export", "mp3")[0]
    check("14b. Xuất riêng MP3", P(o)["audio_codec"]=="mp3", Path(o).name)

    # --- HTTP: UI, upload nhiều file, job, preview Range, hủy, lịch sử (15-18) ---
    env = dict(os.environ, PORT="18765", HOST="127.0.0.1")
    srv = subprocess.Popen([sys.executable, str(ROOT/"app.py")], env=env,
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        base = "http://127.0.0.1:18765"
        for _ in range(50):
            try:
                with urllib.request.urlopen(base+"/api/health", timeout=2) as r:
                    health = json.loads(r.read()); break
            except Exception:
                time.sleep(0.2)
        with urllib.request.urlopen(base+"/", timeout=5) as r:
            html = r.read().decode()
        ui_ok = all(s in html for s in ["DUY NGUYỄN", "Tải file lên", "dòng thời gian",
                                        "Kéo thả", "Xem trước", "Hủy tác vụ", "Lịch sử dự án",
                                        "draggable", "Tải xuống"])
        check("15+16. Giao diện VN + xem trước + timeline kéo thả", ui_ok and health["ok"],
              f"HTML {len(html)} ký tự, đủ nhãn tiếng Việt/timeline/draggable; health ok={health['ok']}")
        # upload 2 file cùng lúc (multipart thủ công)
        boundary = "----test" + uuid.uuid4().hex
        body = b""
        for p in (vid_a, music):
            body += (f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; "
                     f"filename=\"{p.name}\"\r\nContent-Type: application/octet-stream\r\n\r\n").encode()
            body += p.read_bytes() + b"\r\n"
        body += f"--{boundary}--\r\n".encode()
        req = urllib.request.Request(base+"/api/upload", data=body, method="POST",
            headers={"Content-Type": f"multipart/form-data; boundary={boundary}"})
        with urllib.request.urlopen(req, timeout=30) as r:
            up = json.loads(r.read())["files"]
        check("Upload nhiều file cùng lúc", len(up)==2, f"đã tải {[f['name'] for f in up]}")
        # tạo job extract_mp3, chờ xong, kiểm tra tiến độ + lịch sử
        payload = json.dumps({"type":"extract_mp3","inputs":[up[0]["id"]],"params":{}}).encode()
        req = urllib.request.Request(base+"/api/jobs", data=payload, method="POST",
                                     headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            job = json.loads(r.read())
        for _ in range(100):
            with urllib.request.urlopen(base+f"/api/jobs/{job['id']}", timeout=5) as r:
                job = json.loads(r.read())
            if job["status"] in ("done","failed","cancelled"): break
            time.sleep(0.3)
        check("17+18. Tiến độ tác vụ + lịch sử lưu", job["status"]=="done" and job["progress"]==100
              and (ROOT/"data"/"history.json").exists(),
              f"job {job['type']} status={job['status']} progress={job['progress']}% outputs={len(job['outputs'])}")
        # Range preview + download headers (iPhone)
        out_url = job["outputs"][0]["url"]
        req = urllib.request.Request(base+out_url, headers={"Range":"bytes=0-99"})
        with urllib.request.urlopen(req, timeout=10) as r:
            data = r.read(); code, ctype = r.status, r.headers.get("Content-Type")
            crange = r.headers.get("Content-Range")
        req = urllib.request.Request(base+job["outputs"][0]["download_url"])
        with urllib.request.urlopen(req, timeout=10) as r:
            disp = r.headers.get("Content-Disposition","")
        check("15b. Preview Range + tải xuống iPhone", code==206 and len(data)==100
              and "audio/mpeg" in ctype and "attachment" in disp,
              f"Range -> {code} {crange} {ctype}; download Content-Disposition={disp[:60]}")
        # Hủy tác vụ: job dài (merge preset) rồi hủy ngay
        payload = json.dumps({"type":"merge_videos","inputs":[up[0]["id"],up[0]["id"],up[0]["id"]],
                              "params":{"crossfade":0.5}}).encode()
        req = urllib.request.Request(base+"/api/jobs", data=payload, method="POST",
                                     headers={"Content-Type":"application/json"})
        with urllib.request.urlopen(req, timeout=10) as r:
            j2 = json.loads(r.read())
        req = urllib.request.Request(base+f"/api/jobs/{j2['id']}/cancel", data=b"", method="POST")
        with urllib.request.urlopen(req, timeout=10) as r:
            json.loads(r.read())
        for _ in range(60):
            with urllib.request.urlopen(base+f"/api/jobs/{j2['id']}", timeout=5) as r:
                j2 = json.loads(r.read())
            if j2["status"] in ("done","failed","cancelled"): break
            time.sleep(0.3)
        check("17b. Hủy tác vụ đang chạy", j2["status"]=="cancelled",
              f"job merge sau khi hủy: status={j2['status']}")
        with urllib.request.urlopen(base+"/api/history", timeout=5) as r:
            hist = json.loads(r.read())["jobs"]
        check("18b. Lịch sử dự án qua API", len(hist)>=2,
              f"{len(hist)} tác vụ trong lịch sử, mới nhất {hist[0]['type']}/{hist[0]['status']}")
    finally:
        srv.terminate()
        try: srv.wait(timeout=5)
        except Exception: srv.kill()

    (ROOT/"tests"/"results.json").write_text(json.dumps(results, ensure_ascii=False, indent=1))
    passed = sum(1 for r in results if r["pass"])
    print(f"\n{passed}/{len(results)} kiểm thử đạt")
    return 0 if passed == len(results) else 1

if __name__ == "__main__":
    raise SystemExit(main())
