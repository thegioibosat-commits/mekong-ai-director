# BÁO CÁO KIỂM THỬ — DUY NGUYỄN – VIDEO & AUDIO STUDIO

Ngày kiểm thử: 13/12/2026 · Môi trường: VM local (Python 3.12.3, FFmpeg/ffprobe 8.1.2,
4 vCPU danh nghĩa, giới hạn CPU dùng chung khoảng 1,5 core, RAM hệ thống 8 GB,
RAM trống lúc bắt đầu thấp) · Không deploy bản chính · Không API trả phí ·
Không tiêu credit Google Ultra.

## Cách chạy test local

```bash
cd ~/workspace/duy-nguyen-studio
python3 tests/test_studio.py
python3 app.py   # http://127.0.0.1:8765
```

Bộ test tự tạo media thật bằng ffmpeg (video `testsrc2` chuyển động 720×1280 30fps
kèm tiếng sine 440/660 Hz, nhạc sine, logo PNG bằng Pillow), chạy từng chức năng,
đo đầu ra bằng ffprobe, rồi khởi động máy chủ thật để kiểm tra giao diện, tải nhiều
file, tạo/hủy tác vụ, lịch sử, Range preview và header tải xuống.
Số liệu thô: `tests/results.json`; file kết quả mẫu: `tests/work/`.

## Kết quả từng chức năng

| # | Kiểm thử | Kết quả | Bằng chứng đo được |
|---|---|---|---|
| 1 | 0. Media kiểm thử thật | ĐẠT | vid_a 720x1280 4.00s fps=30.0 |
| 2 | 1. Tách MP3 từ video | ĐẠT | mp3 4.01s 320kbps |
| 3 | 2. Tách toàn bộ âm thanh | ĐẠT | pcm_s16le 4.01s 48000Hz |
| 4 | 3. Demucs (đường lỗi trung thực) | ĐẠT | Chưa cài demucs/torch trên VM này; pipeline báo rõ, không tạo file giả: Demucs/torch chưa cài trong máy này (torch rất nặng, RAM hiện thấp) nên chưa tách giọng bằng AI được. Pipeline |
| 5 | 4. Xóa tiếng giữ hình | ĐẠT | video=h264 audio=False 1080x1920 |
| 6 | 5. Cắt video/audio theo thời gian | ĐẠT | video 1.50s (mong 1.5), audio 1.00s (mong 1.0) |
| 7 | 6+7. Ghép video + chồng mờ 0,5s | ĐẠT | 6.52s (mong ~6.5) 1080x1920 |
| 8 | 7b. Ghép cắt thẳng (crossfade=0) | ĐẠT | 7.02s (mong ~7) |
| 9 | 8. Ghép nhạc liền mạch | ĐẠT | 4.05s (mong ~4) mp3 |
| 10 | 9. Âm lượng nhạc nền/tiếng gốc độc lập | ĐẠT | mean_volume nhạc nhỏ/tiếng lớn=-30.1dB, nhạc lớn/tiếng nhỏ=-33.9dB |
| 11 | 10. Tăng tốc độ 2x | ĐẠT | 2.07s (mong ~2) |
| 12 | 11. Chèn logo vị trí/kích thước/độ rõ | ĐẠT | 1080x1920 logo 25% opacity 0.6 bottom-right, 4.01s |
| 13 | 12. Cắt khung 9:16/16:9/1:1/4:5 | ĐẠT | 9:16=1080x1920, 16:9=1920x1080, 1:1=1080x1080, 4:5=1080x1350 |
| 14 | 13. Trích xuất ảnh từ video | ĐẠT | 61343 bytes 720x1280 |
| 15 | 14. Xuất riêng video + preset Reels HD | ĐẠT | 1080x1920 h264/High yuv420p fps=30.0 tổng 12025kbps audio aac 150kbps 48000Hz moov_truoc_mdat=True |
| 16 | 14b. Xuất riêng MP3 | ĐẠT | vid_a.mp3 |
| 17 | 15+16. Giao diện VN + xem trước + timeline kéo thả | ĐẠT | HTML 12593 ký tự, đủ nhãn tiếng Việt/timeline/draggable; health ok=True |
| 18 | Upload nhiều file cùng lúc | ĐẠT | đã tải ['050702-4d7e07-vid_a.mp4', '050702-7b5dc2-music.mp3'] |
| 19 | 17+18. Tiến độ tác vụ + lịch sử lưu | ĐẠT | job extract_mp3 status=done progress=100% outputs=1 |
| 20 | 15b. Preview Range + tải xuống iPhone | ĐẠT | Range -> 206 bytes 0-99/163348 audio/mpeg; download Content-Disposition=attachment; filename*=UTF-8''050702-4d7e07-vid_a-extract_mp3 |
| 21 | 17b. Hủy tác vụ đang chạy | ĐẠT | job merge sau khi hủy: status=cancelled |
| 22 | 18b. Lịch sử dự án qua API | ĐẠT | 2 tác vụ trong lịch sử, mới nhất merge_videos/cancelled |

**Tổng: 22/22 kiểm thử đạt** (lượt chạy lại sau khi sửa lỗi đua ghi lịch sử; lượt đầu 17 đạt rồi lỗi tạo tác vụ HTTP, đã sửa khóa ghi lịch sử + bảo vệ worker và chạy lại toàn bộ).

## Preset Facebook Reels HD — đo thật

Xuất riêng video từ clip 720×1280 30fps 4,00s đo bằng ffprobe:
1080×1920, H.264 High Profile, yuv420p, fps giữ nguyên 30,0, tổng bitrate
12.025 kbps (mục tiêu video 12 Mbps, trần 16 Mbps), AAC 48 kHz,
moov đứng trước mdat (Fast Start đạt), color_space bt709 ở stream video.
AAC đã đặt `-b:a 320k` nhưng đo stream là 150 kbps với tiếng sine đơn kênh
upmix stereo — bộ mã hóa AAC gốc không lấp đầy bitrate với tín hiệu quá đơn giản;
đây là số đo thật, không tuyên bố đạt 320 kbps trên file mẫu này.
MP3 tách ra đo đúng 320 kbps.

## Tài nguyên đo được

Tác vụ đại diện (`python3 tests/benchmark.py`): ghép 2 clip 720×1280
(4s + 3s) crossfade 0,5s thành Reels 1080×1920 dài 6,518s, 10.006.720 byte,
12.282 kbps — thời gian thực **21,1 giây**, CPU tiến trình con **28,0 giây**,
RAM đỉnh tiến trình con **656,2 MB** trên VM bị giới hạn khoảng 1,5 core.
Toàn bộ bộ test 22 mục chạy **145,0 giây**. Máy chủ rảnh chỉ là tiến trình
Python stdlib; hàng đợi chạy 1 tác vụ/lúc, ffmpeg `-threads 2`.
Demucs: 0 RAM/0 CPU khi không yêu cầu (chưa cài trên VM này).

## Demucs — trạng thái thật

Chưa cài `demucs`/`torch` trên VM này. Kiểm thử xác nhận đường lỗi trung thực:
bấm tách giọng sẽ nhận thông báo tiếng Việt rõ ràng, không tạo file giả,
không báo thành công giả. Pipeline (hàng đợi, giới hạn 2 luồng CPU, chỉ chạy khi
yêu cầu, xóa trung gian, giải phóng tiến trình/RAM sau xử lý) đã sẵn trong
`studio_core.separate_demucs` và `app.py`. Cần cài Demucs trên máy triển khai
và nghiệm thu lại bằng file giọng/nhạc thật trước khi tuyên bố chức năng 3 đạt.

## So sánh tài nguyên trước / sau (phạm vi bản local này)

| Hạng mục | Trước (Director cũ / chưa rõ) | Sau (bản local này, đo được) |
|---|---|---|
| Thư viện máy chủ | Chưa đo trong nhiệm vụ này | Python stdlib, 0 gói trả phí, 0 credit |
| Tác vụ đồng thời | Chưa đo | 1 tác vụ FFmpeg/Demucs/lúc, ffmpeg `-threads 2` |
| Demucs | Chưa rõ | Chỉ chạy khi yêu cầu; hiện chưa cài nên 0 RAM cho Demucs |
| File tạm | Chưa rõ | Tự xóa theo tác vụ + nút dọn; lịch sử tối đa 200 mục |
| Chi phí hậu kỳ thường | Chưa rõ | 0 USD API, 0 credit Google Ultra trong kiểm thử |

Bảng này chỉ so phạm vi studio local; số liệu Railway/CPU/RAM/phí Agents của
8 dịch vụ dự kiến loại bỏ thuộc giai đoạn sao lưu/tinh gọn riêng, chưa đo ở đây.

## Còn thiếu để deploy lên service Director (sau khi sếp duyệt)

1. Cài + nghiệm thu Demucs thật trên máy triển khai.
2. Xác thực dài hạn cho service công khai; retention/giới hạn volume uploads/outputs.
3. Kiểm tra tải/lưu/phát trên iPhone thật qua đường dẫn test.
4. Sao lưu + kiểm tra phụ thuộc 8 dịch vụ dự kiến loại bỏ trước khi tắt bất kỳ dịch vụ nào.
5. Chưa deploy bản chính theo đúng chỉ đạo.

---

# PHASE 2 — 13/12/2026 (sếp duyệt bản local, yêu cầu hoàn thiện + đường dẫn test iPhone)

Số liệu thô: `tests/results-phase2.json` · Script: `tests/test_phase2.py`
(`aac|mixed|long`) · Gói deploy: `Dockerfile`, `railway.json`, `DEPLOY.md`.
Chưa deploy Railway trong phase này (đăng nhập/sao lưu Director cũ xử lý riêng),
không mua dịch vụ, không tiêu credit Google Ultra.

## AAC 320 kbps — nhạc thật phức tạp: ĐẠT

Nhạc stereo 20s tự tổng hợp phức tạp (hợp âm đổi theo nhịp + bass + kick +
hihat noise + nhiễu nền, 48 kHz) ghép video 720×1280 rồi xuất preset Reels:
**AAC đo 323.810 bps, 48 kHz, 2 kênh** (cả xuất Reels lẫn mã hóa AAC trực tiếp),
video 1080×1920 H.264 High yuv420p 30fps, tổng 12.378.034 bps,
xuất 41,21s, RAM đỉnh tiến trình con 494,6 MB. Kết luận: mức 150 kbps ở phase 1
là do tiếng sine quá đơn giản; với nhạc thật AAC đạt quanh 320 kbps như đặt
(`-profile:a aac_low -b:a 320k -ar 48000 -ac 2`).

## Ghép nhiều video khác độ phân giải/FPS: ĐẠT

720×1280@30 + 1920×1080@24 + 1080×1080@60, mỗi đoạn 4s, chồng mờ 0,5s:
đầu ra **1080×1920, 30fps, 11,038s** (kỳ vọng 11,0s), AAC 229.858 bps
(tiếng sine đơn giản), 16,58 MB, mã hóa 32,02s, RAM đỉnh con 890,5 MB.

## Video dài 1 / 3 / 5 / 10 phút: ĐẠT ở phạm vi đo dưới đây

Nguồn 360×640@15 + tiếng sine/noise; tách MP3 toàn file; cắt đoạn 6s giữa file
xuất preset Reels đầy đủ; mã hóa lại toàn bộ thời lượng ở tải giảm 360×640
ultrafast để kiểm tra logic thời lượng dài. File lớn đã xóa sau đo.

| Dài | Nguồn | Tách MP3 toàn file | Cắt 6s Reels 1080×1920 | Mã hóa giảm toàn file | RAM đỉnh con |
|---|---|---|---|---|---|
| 1 phút | 60,00s · 6,46 MB | 0,93s · MP3 60,01s | 8,58s | 2,16s · 60,01s | 468,3 MB |
| 3 phút | 180,00s · 19,36 MB | 2,49s · MP3 180,01s | 8,49s | 6,44s · 180,01s | 468,3 MB |
| 5 phút | 300,00s · 32,26 MB | 4,13s · MP3 300,01s | 8,67s | 11,27s · 300,01s | 468,9 MB |
| 10 phút | 600,00s · 64,50 MB | 8,08s · MP3 600,00s | 8,40s | 21,39s · 600,00s | 469,6 MB |

**Ước lượng (không phải đo thật):** tốc độ mã hóa đoạn Reels đo thật khoảng
1,4 giây xử lý/giây video ở nguồn 15fps này → xuất Reels toàn bộ video 10 phút
ước khoảng **14 phút** và khoảng **858 MB** ở 12 Mbps. Nguồn 30fps/phức tạp hơn
sẽ lâu hơn. Upload/download đã chuyển sang stream theo chunk để file dài
không nạp vào RAM.

## Demucs — ĐÃ tách thật trên VM này (thử lại 13/12, sau phase 2)

Số liệu thô: `tests/results-demucs.json`. Phase 2 cài thất bại do
`torchaudio` tải qua proxy timeout; lượt thử lại tải wheel trước
(`pip download --timeout 120 --retries 10`, index CPU của PyTorch) rồi cài
từ wheel local: **thành công** `torch==2.5.1+cpu`, `torchaudio==2.5.1+cpu`
(wheel chỉ 1,7 MB), `demucs==4.0.1` vào `.venv-demucs` (902 MB). Import
torch/demucs đạt, RAM đỉnh 204 MB, CUDA tắt. Model `htdemucs` tải/cache
80,2 MB, nạp thử RAM đỉnh 456 MB, tiến trình thoát là giải phóng RAM.

Tách thật qua chính `studio_core.separate_demucs` (giới hạn 1 luồng,
segment 5s, overlap 0,1, nice 10, CPU; cấu hình mặc định app là 2 luồng/
segment 7s):

| File mix 12s stereo | Thời gian | RAM đỉnh tiến trình con | vocals mean | no_vocals mean |
|---|---|---|---|---|
| Nhạc sine + giọng sine thuần (mix −11,6 dB) | 65,4s | 1.582 MB | −61,7 dB | −11,7 dB |
| Hợp âm nhạc + giọng hát tổng hợp formant (mix −13,3 dB) | 56,4s | 1.646 MB | −16,1 dB | −16,9 dB |

Cả hai lượt cho đủ `vocals.mp3` + `no_vocals.mp3` 12,04s, MP3 320 kbps,
481.698 byte/file. Lượt 1 giọng sine thuần không được model nhận là giọng
người nên năng lượng nằm ở no_vocals; lượt 2 năng lượng tách rõ hai phía.
Health nay báo `demucs.available=true`, `model_cached=true` (app kiểm tra
executable + checkpoint cache mà không import torch; mô hình chỉ vào RAM
khi bấm tách, tiến trình con riêng thoát là giải phóng RAM). Lưu ý RAM
đỉnh suy luận ~1,6 GB: service triển khai cần đủ RAM trống tương ứng.
Chưa thay thế nghiệm thu bằng giọng người thật trên service Director test.
Wheel tạm ~196 MB đã dọn; giữ venv + cache model.

## Giao diện iPhone + đăng nhập dài hạn + smoke HTTP: ĐẠT

Nút/ô nhập tối thiểu 52px, nút tải lên/xử lý 58px, link tải là nút lớn
“Tải xuống / lưu về iPhone”, safe-area iPhone, responsive 640px.
`STUDIO_PASSWORD` bật đăng nhập cookie ký HMAC nhớ 30 ngày; smoke thật:
health 200 (không cần đăng nhập, nhẹ), API chưa đăng nhập 401, login 303 +
cookie, trang chính 200, upload multipart stream 200, job tách MP3 done 100%
(MP3 320.000 bps), tải Range 206 `bytes 0-99/82605` attachment `audio/mpeg`,
cleanup 200 (retention 14 ngày, trần dữ liệu 4.096 MB).
Chưa kiểm tra trên iPhone thật — cần đường dẫn test sau deploy để sếp chạm thử.

## Gói deploy service Director hiện có

`Dockerfile` (python:3.12-slim + ffmpeg + Demucs CPU, `DATA_DIR=/data`,
nghe `0.0.0.0:$PORT`, healthcheck `/api/health`), `railway.json`
(Dockerfile builder, healthcheck, restart ON_FAILURE tối đa 3),
`.dockerignore`, `requirements-demucs.txt`, `DEPLOY.md` gồm sao lưu
Director cũ bắt buộc trước deploy, tên biến môi trường, các bước test iPhone
và rollback. App hỗ trợ `DATA_DIR=/data`, retention/trần dung lượng tự dọn,
hàng đợi tối đa 20, chạy 1 tác vụ/lúc.

## Deploy nhẹ v2 + Demucs cài lười (13/12/2026)

- Dockerfile v2: `python:3.12-slim` + ffmpeg, không torch/demucs/model lúc
  build; `DATA_DIR=/data`, healthcheck `/api/health`.
- Demucs cài lười vào `DATA_DIR/.venv-demucs` ở lần tách đầu tiên (tiến độ,
  hủy, timeout), model cache `DATA_DIR/.cache/torch`; venv cạnh app (local)
  vẫn được nhận diện trước. Trạng thái: available/installing/not_installed.
- Test local: `py_compile` đạt; health 200 với Demucs available + model_cached
  (venv local có thật); mô phỏng thiếu venv bằng `STUDIO_DEMUCS_FORCE_MISSING=1`
  cho `not_installed` trung thực, không xóa venv thật; smoke tách MP3 từ video
  3s ra MP3 3,02s 320 kbps; trang chủ 200.
- Chưa nghiệm thu Demucs/iPhone trên Railway cho tới khi bản mới thật sự
  xuất hiện trên đường dẫn trực tuyến.

## Video Downloader (staging/local, chưa deploy)

Xem chi tiết [DOWNLOADER-REPORT.md](DOWNLOADER-REPORT.md). Tóm tắt test thật
13/12/2026: MP4 trực tiếp, YouTube Shorts 720p + MP3, Facebook Reels bản
gốc, Instagram bản gốc đều tải đạt và đo bằng ffprobe; TikTok probe đạt, bản
gốc lần đầu timeout CDN, thử lại 720p đạt. Hàng đợi/hủy, bàn giao cắt + tách
MP3, Range/attachment và chặn SSRF đều đạt. Module còn ở working tree
staging, chưa đẩy lên main/production.

## Bản test v2 + Video Downloader — push 2026-12-13 14:15 +07

- Commit test: `88d79d473a4ed51168ac1016faaff334d0b2a49b`
  "DUY NGUYEN lightweight v2 + Video Downloader test" trên
  `thegioibosat-commits/mekong-ai-director` nhánh `main` (21 file,
  HEAD xác minh lại sau push khớp commit này).
- Hồi quy local trước push: `py_compile` app/studio_core/downloader đạt;
  health 200 (Demucs available + model_cached, Downloader available);
  trang chủ đúng tiêu đề DUY NGUYỄN; tải lên video 3s đạt; tách MP3
  đạt 3,02s/320 kbps/48 kHz; cắt 0,5–2,0s đạt 1,5s 1080×1920;
  probe + tải MP4 trực tiếp công khai đạt (960×540, 5,06s, 1,13 MB,
  bản gốc không nén lại); chặn URL nội bộ/SSRF đạt.
- Monitor domain 14:15:51–14:36:03 +07, 40 lượt/30 giây
  (`deploy-monitor-v3-20261213.log`): bản cũ vẫn phục vụ suốt thời gian
  (`/` 302 `/login`, tiêu đề "Đăng nhập MEKONG AI FILM STUDIO",
  `/api/health` 401). App mới chưa xuất hiện; chưa nghiệm thu
  iPhone/Demucs/Reels 10 phút trên service test.
- Railway build/runtime log, nguồn repo/branch của service, trạng thái
  auto-deploy: chưa xác minh được vì chưa đăng nhập Railway dashboard
  (thẻ đăng nhập đang chờ sếp). Đã xác minh phía GitHub: đúng repo,
  nhánh `main`, HEAD `88d79d47…`; domain công khai vẫn bản cũ.

### Trạng thái từng chức năng

| Nhóm | Trạng thái |
|---|---|
| Hậu kỳ cũ (MP3, audio, mute, cắt, ghép, crossfade, nhạc, volume, tốc độ, logo, crop, trích khung, xuất Reels) | Đạt local/staging (22/22 + giai đoạn 2); hồi quy MP3/cắt đạt lại 13/12; chờ nghiệm thu trên service test + iPhone |
| Demucs tách giọng/nhạc | Đạt thật local; bản deploy cài lười vào volume khi bấm dùng; chờ giọng thật trên service test |
| Downloader MP4 trực tiếp | Đạt staging + hồi quy 13/12 |
| Downloader YouTube Shorts | Đạt staging (720p + MP3) |
| Downloader Facebook Reels công khai | Đạt staging bản gốc 1080×1920 |
| Downloader Instagram công khai | Đạt staging bản gốc 1920×1080 |
| Downloader TikTok | Đạt staging 720p sau khi bản gốc timeout CDN lần đầu |
| Hàng đợi/tiến độ/hủy/bàn giao hậu kỳ | Đạt staging |
| Phân tích AI đối thủ | Điểm nối sẵn, cần kết nối Gemini/Mekong thật, không giả kết quả |
| Deploy service test + iPhone lưu/phát | Chưa đạt — chờ đăng nhập Railway, kiểm tra log/nguồn service, kích hoạt deploy nếu auto-deploy tắt |

Bước còn lại: sếp đăng nhập Railway → kiểm tra service Director
(repo/branch/commit, build/runtime log, volume `/data`, biến mật khẩu)
→ kích hoạt deploy commit `88d79d47…` nếu cần → nghiệm thu iPhone,
xuất Reels 10 phút thật, Demucs giọng thật trên service test.
Production/hệ thống cũ giữ nguyên tới khi sếp duyệt bàn giao chính thức.

## Bản iPhone H.264 tự động (2026-12-13)
- Nguyên nhân không lưu/phát được trên iPhone: Reel Facebook bản gốc AV1 Main 720x1280 + HE-AAC.
- Sau tải link/xử lý, tool probe codec; không phải H.264 yuv420p + AAC-LC trong MP4/MOV thì tự tạo bản iPhone H.264 High yuv420p (giữ độ phân giải, trần 1080x1920, giữ fps, CRF 19 preset fast, AAC-LC 256k 48kHz, Fast Start) làm nút chính "Tải xuống / lưu về iPhone (H.264)", giữ "Bản gốc" nút phụ. Đã hợp iPhone thì không nén lại. File tải lên/lịch sử cũ có nút "Chuyển bản iPhone (H.264)"; xem trước file AV1 báo rõ thay vì màn hình đen.
- Đo thật file Reel AV1 15,045s: chuyển 15,7s → H.264 High yuv420p 720x1280 30fps + AAC-LC 48kHz stereo, 15,071s, 3.916.493 byte, moov tại byte 36 trước mdat 18022. Hủy giữa chừng không để lại file dở.
- E2E local: upload AV1 nhận diện needs_iphone, job chuyển đổi done 100%, tải Range 206 attachment, tách MP3 ~321 kbps, probe MP4 trực tiếp ok, giao diện sáng #FFF7E8 + bottom nav còn nguyên.

## Giao diện có hình video toàn tool (2026-12-13)
- Lịch sử/danh sách file/thứ tự/dòng thời gian/đầu vào xử lý/xem trước/kết quả tải link đều hiện ảnh bìa khung hình thật (FFmpeg, rộng ≤360px, cache `DATA_DIR/thumbs`, tạo lười qua `/thumb/...`, cần đăng nhập như file; dọn theo retention + trần 600 ảnh).
- Âm thanh hiện biểu tượng ♪ + nhãn "Âm thanh"; ảnh tải lên hiện chính ảnh đó; xem trước video có poster.
- Tên thân thiện tiếng Việt cho mọi loại tác vụ/trạng thái (vd `iphone_convert`→"Chuyển bản iPhone", `done`→"Hoàn thành", `interrupted`→"Đã dừng"); tiêu đề sạch bỏ mã băm/mã số dài/hậu tố kỹ thuật; thẻ lịch sử có ảnh bìa 92×132, chạm để phát ngay trong thẻ, nút tải full-width bên dưới.
- Kiểm thử local: lịch sử cũ kiểu ảnh chụp màn hình được bổ sung nhãn/tiêu đề/ảnh bìa; thumbnail 200 JPEG 25.412 byte, chưa đăng nhập 401, cache dùng lại; upload AV1/MP3/ảnh đều có hình hoặc biểu tượng nhạc; job Tách MP3 thật hoàn thành 320 kbps; health/downloader probe MP4 trực tiếp OK; JS `node --check` đạt.

## Sửa xem trước dừng liên tục trên iPhone (2026-12-13 tối)
- Nguyên nhân: bản iPhone CRF19 của quay màn hình bitrate cao (mẫu 26s 1080x1920 đo 9,79 Mbps/30,3 MB) phát thẳng qua 5G bị chờ đệm; máy chủ HTTP/1.0 bắt tay lại từng Range; /api/files spawn ffprobe hàng loạt; khóa ảnh bìa toàn cục.
- Sửa: bản xem trước nhẹ tự tạo nền (tối đa 720x1280, 30fps, H.264 trần 3,5 Mbps, AAC 128k, Fast Start, keyframe 2s, cache DATA_DIR/previews trần 300) chỉ để phát; nút tải vẫn bản iPhone đầy đủ. Tạo sẵn sau tải lên/tác vụ xong; giao diện hiện poster + "Đang tải bản xem trước…".
- Máy chủ: HTTP/1.1 keep-alive, TCP_NODELAY, Range 206 chuẩn (đầu/giữa/cuối/suffix), sendfile, ETag/cache riêng tư, cache ffprobe, ảnh bìa tối đa 2/lúc khóa theo từng file.
- Đo thật: proxy mẫu 26s = 720x1280, 1,5 Mbps, 4,65 MB, moov trước mdat; Range 4/4 đúng byte trên cùng kết nối; 64 yêu cầu đồng thời (stream+lịch sử+ảnh bìa+danh sách) đều 200/206; MP3 321 kbps; probe MP4 trực tiếp ok; giao diện sáng + ảnh bìa giữ nguyên.
- Lưu thẳng vào Ảnh: nút chính "Lưu vào Ảnh" dùng Web Share API (fetch theo đoạn hiện %, hủy được, canShare/share file H.264 để iOS hiện "Lưu Video"); iOS hết hạn cử chỉ chạm thì nút đổi "Bấm để lưu vào Ảnh" bấm lại lưu ngay; trình duyệt không hỗ trợ thì fallback Tải file + hướng dẫn. Áp dụng kết quả xử lý/tải link/lịch sử/xem trước. Kiểm thử mock canShare/share + fallback đạt, JS syntax đạt.

## Nút Xoá mọi ô video/âm thanh (2026-12-13 19:04 +07)

- Nút đỏ "🗑 Xoá" (≥44px) trên: file tải lên, kết quả, danh sách thứ tự,
  dòng thời gian, dải đầu vào Xử lý, xem trước, kết quả xử lý/tải link,
  từng file trong lịch sử + "Xoá cả mục này", xoá link đã kiểm tra.
- Hỏi xác nhận tiếng Việt nêu tên file/mục trước khi xoá; xoá xong hiện
  thông báo "Đã xoá", giao diện cập nhật không cần tải lại; file đang xem
  bị xoá thì dừng và xoá trình phát.
- Backend `POST /api/delete/file`, `POST /api/delete/job`: cần đăng nhập,
  chống đường dẫn lạ, chỉ xoá trong uploads/outputs, xoá kèm ảnh bìa +
  bản xem trước + cặp bản gốc/bản iPhone, gỡ khỏi lịch sử (mục trống gỡ
  luôn), file/tác vụ đang chạy bị chặn 409 với lỗi tiếng Việt rõ ràng.
- Kiểm thử local thật: upload video+MP3+ảnh, xoá từng file 200 (file +
  ảnh bìa biến mất, danh sách cập nhật), chưa đăng nhập 401, 4 kiểu
  traversal đều 400, xoá output lẻ gỡ mục lịch sử trống, xoá bản iPhone
  xoá cả cặp gốc, xoá cả mục lịch sử xoá file kết quả, bảo vệ tác vụ
  đang chạy 409, health/MP3/probe MP4 trực tiếp/giao diện sáng/ảnh bìa/
  Lưu vào Ảnh đều đạt.

## Kho MP3 + đề xuất ghép nhạc (2026-12-13)
- Mục 5. Kho MP3 + nút Kho MP3 ở thanh dưới: tải MP3 nhiều file vào kho
  (`DATA_DIR/mp3_library` + metadata JSON, trần 1024 MB, giữ tới khi tự xoá,
  không bị dọn retention), nghe thử, "Dùng làm nhạc nền", Xoá có xác nhận,
  hiện tổng số file/dung lượng. Trùng nội dung (hash) không lưu trùng.
- Tự lưu vào kho: MP3 tách từ video, giọng/nhạc Demucs, MP3 tải từ link,
  ghép nhạc. Lưu nguyên bản, không nén lại.
- Ghép video / xuất Reels HD khi kho có nhạc và chưa chọn nhạc nền: hiện
  bảng "Ghép nhạc từ Kho MP3 vào video không?" nghe thử từng file, Chọn file
  này / Không ghép nhạc; từ chối thì ghép như cũ, không hỏi lại cùng lượt ghép.
  Nhạc tự lặp/cắt theo độ dài video, âm lượng nhạc/tiếng gốc độc lập.
- Kiểm thử local thật: upload MP3 vào kho + chặn file không phải MP3, dedupe,
  phát MP3 200 audio/mpeg, chưa đăng nhập 401, tách MP3 tự vào kho (1→2 file),
  ghép 2 video + nhạc kho: 5,54s AAC, năng lượng 220 Hz −42,2 dB so với
  −61,0 dB khi không ghép; xoá khỏi kho xong phát lại 404; SSRF probe bị chặn.

## Nút thao tác gọn (2026-12-13)
- Thẻ lịch sử/kết quả/tải lên/Kho MP3: nút chính (Lưu vào Ảnh / Dùng làm nhạc nền) full-width 52px; nút phụ lưới 2 cột 48px (▶ Xem · Tải file · Bản gốc · Chuyển iPhone); Xoá viền đỏ nhỏ trong lưới; Xoá cả mục này là nút chữ ở đáy thẻ; bỏ nút Xoá trùng trong cùng thẻ lịch sử.
- Kiểm thử local: health ok, trang chủ có lưới 2 cột, probe link nội bộ bị chặn, tách MP3 từ Reel iPhone hoàn thành và tự lưu Kho MP3, JS node --check đạt.

## Đăng bài 5 nền tảng + Reels + Ảnh (2026-12-14)
- Mục 7 Đăng bài: chọn video/ảnh có hình thu nhỏ, tiêu đề/nội dung/hashtag, bật/tắt Facebook/TikTok/YouTube/Instagram/Zalo, đăng ngay hoặc hẹn giờ Asia/Ho_Chi_Minh, hàng đợi Chờ đăng/Đang đăng/Đã đăng/Lỗi/Huỷ, huỷ/đổi giờ/xoá/thử lại, lưu bền posts.json qua khởi động lại.
- Định dạng mặc định Reels/Shorts dọc 9:16: Facebook video_reels Fanpage, Instagram media_type REELS, YouTube Shorts (#Shorts), TikTok video dọc; cảnh báo chưa dọc/quá dài + nút Cắt 9:16 ngay. Ảnh: Facebook 1/nhiều ảnh, Instagram feed/carousel/Story, TikTok photo mode cần PUBLIC_BASE_URL + tên miền đã xác minh, YouTube ảnh báo không hỗ trợ, Zalo báo chưa kết nối chính thức.
- Kiểm thử local: health 200, upload video+2 ảnh, validation thiếu nền tảng/giờ quá khứ/trộn video-ảnh đều 400 tiếng Việt, bài hẹn giờ queued + đổi giờ + huỷ, đăng ngay chưa kết nối -> failed từng nền tảng "Chưa kết nối …" (không giả thành công), retry queued, delete 200, khởi động lại còn 2 bài, Kho MP3 200, probe SSRF 400, JS node --check đạt.
- Kết nối qua Railway Variables (không hiện giá trị): FACEBOOK_PAGE_ID, FACEBOOK_PAGE_ACCESS_TOKEN, TIKTOK_ACCESS_TOKEN, YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN, INSTAGRAM_USER_ID, INSTAGRAM_ACCESS_TOKEN, PUBLIC_BASE_URL (đăng ảnh Instagram/TikTok). Zalo không có API đăng bài cá nhân chính thức.
