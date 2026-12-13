# DUY NGUYỄN – VIDEO & AUDIO STUDIO

Studio hậu kỳ video/âm thanh chạy **local / môi trường test**, chuyển đổi từ Mekong AI Director.
Chưa deploy bản chính — chỉ deploy lên service Director sau khi sếp duyệt kết quả nghiệm thu.

## Chạy local

```bash
cd ~/workspace/duy-nguyen-studio
python3 app.py
# Mở http://127.0.0.1:8765
```

Đổi cổng/host khi cần: `PORT=8765 HOST=127.0.0.1 python3 app.py`.
Trên Railway: nền tảng cấp `PORT`, app tự nghe `0.0.0.0:$PORT`, dữ liệu ở
`DATA_DIR=/data` (volume). Gói deploy sẵn: `Dockerfile`, `railway.json`,
hướng dẫn sao lưu Director cũ + rollback trong `DEPLOY.md`.

Đăng nhập: đặt `STUDIO_PASSWORD` (và `STUDIO_SECRET`) để bật đăng nhập cookie
ký HMAC nhớ 30 ngày trên iPhone; không đặt thì mở như bản local.

## Kiến trúc

- `app.py` — máy chủ Python **chỉ thư viện chuẩn** (`http.server`), không Flask/FastAPI,
  không API trả phí, không tiêu credit Google Ultra.
  - Hàng đợi tác vụ FIFO, **chạy 1 tác vụ/lúc** để giới hạn CPU/RAM, tách tài nguyên
    FFmpeg/Demucs khỏi Mekong AI Studio.
  - Tiến độ thật từ `ffmpeg -progress`, hủy tác vụ = dừng cả process group.
  - Lịch sử dự án lưu `data/history.json` (tối đa 200 mục).
  - Tải nhiều file cùng lúc; xem trước/tải xuống có **Range (206)**, đúng MIME
    (`video/mp4`, `audio/mpeg`), `Content-Disposition` attachment khi tải —
    thân thiện lưu video trên iPhone.
  - Dọn file tạm theo tác vụ; retention `STUDIO_RETENTION_DAYS` (14) +
    trần `STUDIO_MAX_DATA_MB` (4096) tự xóa cũ nhất trước, không xóa file
    của tác vụ đang chạy/chờ. Upload/download stream theo chunk.
  - Hàng đợi tối đa `STUDIO_MAX_QUEUE` (20), chạy 1 tác vụ/lúc.
- `studio_core.py` — lõi FFmpeg cho 18 chức năng, đo file bằng ffprobe.
- `static/index.html` — giao diện tiếng Việt, responsive iPhone/laptop,
  timeline trực quan, kéo-thả đổi thứ tự đoạn (kèm nút ↑↓ cho cảm ứng).
- `data/uploads/`, `data/outputs/`, `data/tmp/` — dữ liệu runtime (không đưa vào mã nguồn).
- `tests/test_studio.py` — kiểm thử bằng media thật tạo bằng ffmpeg, đo ffprobe,
  kiểm tra cả HTTP/upload/job/hủy/lịch sử/Range. Kết quả: `TEST-REPORT.md`,
  số liệu thô: `tests/results.json`, file mẫu/kết quả: `tests/work/`.

## 18 chức năng

1. Tách MP3 từ video · 2. Tách toàn bộ âm thanh (WAV) ·
3. Tách giọng/nhạc bằng Demucs (xem trạng thái dưới) · 4. Xóa tiếng giữ hình ·
5. Cắt video/audio theo thời gian · 6. Ghép nhiều video, kéo-thả thứ tự ·
7. Chuyển cảnh chồng mờ tùy chỉnh, mặc định 0,5 giây (0 = cắt thẳng) ·
8. Ghép nhiều đoạn nhạc liền mạch (acrossfade) ·
9. Âm lượng nhạc nền/tiếng gốc độc lập · 10. Tăng/giảm tốc độ ·
11. Logo/chữ ký: vị trí, kích thước %, độ rõ · 12. Cắt khung 9:16, 16:9, 1:1, 4:5 ·
13. Trích xuất ảnh từ video · 14. Xuất riêng video/MP3/WAV/giọng nói/nhạc nền ·
15. Xem trước video, nghe thử âm thanh · 16. Timeline trực quan ·
17. Tiến độ + hủy tác vụ · 18. Lịch sử dự án đã lưu.

## Preset xuất mặc định — Facebook Reels HD

1080×1920 · MP4 H.264 High Profile, yuv420p · giữ FPS nguồn (không ép fps khi xuất đơn;
khi ghép nhiều video dùng fps=30 để xfade ổn định) · bitrate mục tiêu 12 Mbps,
tối đa 16 Mbps (`-b:v 12M -maxrate 16M`) · AAC đặt 320 kbps, 48 kHz, stereo ·
SDR Rec.709 (bt709) · Fast Start (`-movflags +faststart`, moov trước mdat) ·
không tăng nét giả, mỗi thao tác mã hóa một lần từ file gốc đã chọn.

Đo thật phase 2 với nhạc stereo phức tạp 20s: **AAC 323.810 bps**, 48 kHz,
2 kênh. Tiếng sine quá đơn giản vẫn có thể đo thấp hơn mức đặt. Chi tiết
`TEST-REPORT.md`, số liệu `tests/results-phase2.json`.

## Demucs — trạng thái thật

Demucs **chỉ chạy khi người dùng bấm yêu cầu**, giới hạn 2 luồng CPU
(`OMP/MKL/TORCH_NUM_THREADS=2`, `CUDA_VISIBLE_DEVICES=""`), tiến trình kết thúc
sau xử lý để giải phóng RAM, file trung gian bị xóa sau khi copy kết quả.

Trên VM kiểm thử này **đã tách giọng thật** (thử lại 13/12): cài thành công
`torch/torchaudio 2.5.1+cpu` + `demucs==4.0.1` vào `.venv-demucs`, model
`htdemucs` cache 80,2 MB. File mix 12 giây tách trong 56,4 giây (1 luồng,
segment 5s), RAM đỉnh tiến trình con 1.646 MB, vocals −16,1 dB /
no_vocals −16,9 dB. Health báo `available=true`, `model_cached=true` mà
không import torch. Số liệu: `tests/results-demucs.json`.

Bản Docker triển khai đã cài sẵn torch CPU + `demucs==4.0.1`, nạp sẵn model
`htdemucs` vào image; mô hình chỉ vào RAM khi bấm tách (tiến trình con riêng,
nice 10, 2 luồng, segment 7s, thoát là giải phóng RAM). Nghiệm thu tách thật
trên service Director test sau deploy.

## Giới hạn tài nguyên

- 1 tác vụ FFmpeg/Demucs tại một thời điểm; `STUDIO_FFMPEG_THREADS` mặc định `2`.
- Giới hạn tải lên: `STUDIO_MAX_UPLOAD_MB` mặc định 500 MB/lượt.
- Lịch sử tối đa 200 tác vụ; file tạm từng tác vụ tự xóa khi xong/hủy/lỗi.
- Không tự mua dịch vụ, không API trả phí, không credit Google Ultra cho hậu kỳ.

## Kiểm thử

```bash
cd ~/workspace/duy-nguyen-studio
python3 tests/test_studio.py          # phase 1: 22 chức năng
python3 tests/test_phase2.py aac      # AAC nhạc phức tạp
python3 tests/test_phase2.py mixed    # ghép khác độ phân giải/FPS
python3 tests/test_phase2.py long     # video 1/3/5/10 phút
```

## Còn thiếu để có đường dẫn test iPhone (ngoài phạm vi mã nguồn này)

1. Đăng nhập Railway + sao lưu Director cũ (mã/dữ liệu/cấu hình) trước deploy —
   xem checklist trong `DEPLOY.md`. Chưa deploy trong phase 2.
2. Deploy lên service Director hiện có, đặt `STUDIO_PASSWORD`/`STUDIO_SECRET`,
   gắn volume `/data`, rồi kiểm tra tải/lưu/phát + Demucs thật trên iPhone.
3. Kiểm tra phụ thuộc trước khi tắt bất kỳ dịch vụ nào khác.
