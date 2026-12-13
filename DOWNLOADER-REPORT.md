# VIDEO DOWNLOADER — báo cáo staging/local (13/12/2026)

**Trạng thái: STAGING/LOCAL ONLY.** Module này chưa đẩy lên `main`, chưa
deploy production. Chỉ triển khai sau khi sếp duyệt báo cáo này. Bản v2 nhẹ
đã đẩy riêng ở commit `5cf4ddd53e943447050902885a595ca9db15d361` (không chứa
downloader).

## Chức năng đã làm

- Nhận link Facebook Reels, TikTok, YouTube Shorts/video, Instagram và link
  MP4/MOV/WEBM trực tiếp; tự nhận diện nền tảng.
- Kiểm tra trước khi tải: ảnh bìa, tiêu đề, thời lượng, độ phân giải, dung
  lượng ước tính (nếu nền tảng cho biết), người đăng.
- Chất lượng: bản gốc (ưu tiên), 4K, 1080p, 720p (khung giới hạn giữ video
  dọc FHD), hoặc MP3. Ghép luồng bằng FFmpeg copy qua yt-dlp merge, không mã
  hóa lại không cần thiết; chọn MP3 thì chuyển âm thanh sang MP3 320K.
- Hàng đợi nhiều link chạy từng tác vụ một (chung hàng đợi xử lý, trần 20),
  tiến độ thời gian thực, hủy được cả khi đang chờ lẫn đang tải.
- Sau khi tải: nút đưa thẳng vào Cắt / Ghép / Tách MP3 / Thêm nhạc nền;
  nút Phân tích nội dung đối thủ bằng AI là móc nối trung thực — cần kết nối
  Gemini/Mekong hiện có, không giả kết quả, không tiêu credit Ultra.
- Lưu về iPhone/laptop: nút tải lớn, `Content-Disposition: attachment`,
  hỗ trợ Range (206) để Safari phát/tải tiếp.
- Giao diện tiếng Việt, nút ≥52px, iPhone + laptop.

## An toàn / giới hạn

- Chỉ nội dung **công khai**. Không bypass DRM/bảo vệ nội dung, không video
  riêng tư, không cookies-from-browser, không vượt tường đăng nhập. Video
  cần đăng nhập/riêng tư/bị nền tảng chặn IP máy chủ sẽ báo lỗi rõ ràng.
- SSRF: chỉ http/https, chặn link chứa credentials, chặn host nội bộ
  (localhost, .local, .internal, .lan, .home, host một nhãn), allowlist host
  nền tảng hoặc link file trực tiếp, mọi IP phân giải phải công khai (trừ
  dải fake-IP proxy 198.18.0.0/15 của môi trường test), kiểm tra lại ngay
  trước khi tải. Rủi ro tồn dư: yt-dlp tự phân giải DNS khi tải và tự theo
  redirect của CDN nền tảng, nên DNS rebinding không loại trừ tuyệt đối được
  ở tầng ứng dụng; allowlist host giảm mạnh bề mặt tấn công.
- Trần: file 500 MB (`STUDIO_DL_MAX_MB`), thời lượng 3600s
  (`STUDIO_DL_MAX_DURATION`), timeout probe 90s / tải 1800s, socket timeout,
  retry 3. Tên file được làm sạch. File tạm/output theo retention + trần dung
  lượng chung của tool; hàng đợi 1 tác vụ/lúc giới hạn CPU/RAM.
- yt-dlp 2026.12.12 (venv local 40 MB). Dockerfile staging cài yt-dlp bằng
  pip (nhẹ vài MB) — **chưa đẩy**. Nền tảng thay đổi thường xuyên nên cần cập
  nhật yt-dlp định kỳ; bản cũ có thể ngừng hoạt động với một số link.

## Kiểm thử thật từng nền tảng (local, 13/12/2026)

| Nền tảng | Link công khai dùng test | Probe | Tải | File đo bằng ffprobe |
|---|---|---|---|---|
| MP4 trực tiếp | media.makeviral.ai explainer-why-sleep.mp4 | Đạt | Đạt, bản gốc | 5.705.308 byte, 1080×1920, 16,81s, H.264 + AAC |
| YouTube Shorts | youtube embed 7piHfqbPES0 (Buffer, 58s) | Đạt: 1440×2560, bìa, ~36,7 MB ước tính | Đạt 720p; MP3 đạt | 720p: 6.086.843 byte, 720×1280, 58,35s, VP9+Opus; MP3: 2.336.685 byte, 58,35s |
| TikTok | @bufferapp/video/7499820600626515242 | Đạt: 1080×1920, 58s | Bản gốc lần đầu timeout CDN sau 3 retry; thử lại 720p **đạt** | 3.677.749 byte, 720×1280, 58,33s, HEVC+AAC |
| Facebook Reels | facebook.com/reel/1863947697952668 (NASA) | Đạt: 1080×1920, 45,8s | Đạt, bản gốc | 9.271.634 byte, 1080×1920, 45,82s, AV1+AAC |
| Instagram | instagram.com/reel/DfhyUf-vhkA (NASA) | Lần đầu timeout; qua API đạt: 1920×1080 | Đạt, bản gốc | 21.698.725 byte, 1920×1080, 86,72s, VP9+AAC |

- Hàng đợi + hủy: gửi 2 tác vụ, tác vụ thứ hai ở trạng thái chờ và hủy
  thành công; tiến độ thật ghi nhận (ví dụ YouTube 0→5→42→99→100%).
- Bàn giao hậu kỳ: file MP4 trực tiếp đã tải được cắt 0–3s và tách MP3 qua
  chính hàng đợi/job hiện có, cả hai hoàn thành.
- Tải về máy: Range `bytes=0-99` trả 206 + attachment + `video/mp4`.
- SSRF: chặn 127.0.0.1, 192.168.x, [::1], metadata.google.internal, scheme
  ftp, link chứa mật khẩu, host ngoài allowlist không phải file trực tiếp.
- Giới hạn trung thực: TikTok/Instagram có thể timeout hoặc chặn IP máy chủ
  tùy thời điểm; Facebook/Instagram nhiều link cần đăng nhập sẽ không tải
  được theo đúng nguyên tắc chỉ nội dung công khai. Chưa nghiệm thu trên
  iPhone thật/Railway vì module còn ở staging.

## File thay đổi ở staging (chưa commit/push)

- Mới: `downloader.py`, `requirements-downloader.txt`, `DOWNLOADER-REPORT.md`
- Sửa: `app.py` (job download, `/api/download/probe`, health), 
  `static/index.html` (mục 1b + bàn giao hậu kỳ), `Dockerfile` (cài yt-dlp),
  `.gitignore`, `.dockerignore`, `TEST-REPORT.md`, `DEPLOY.md`
- Local không đẩy: `.venv-downloader/` (yt-dlp test), 
  `deploy-monitor-v2-20261213.log`

## Đưa vào bản test v2 — 2026-12-13

Sếp duyệt 14:01 +07 đưa Downloader vào cùng bản DUY NGUYỄN nhẹ v2,
cùng giao diện/service, chỉ bản test. Commit
`88d79d473a4ed51168ac1016faaff334d0b2a49b` trên `main` đã gồm
`downloader.py`, `requirements-downloader.txt` (yt-dlp nhẹ trong image)
và báo cáo này. Hồi quy 13/12: probe + tải MP4 trực tiếp đạt bản gốc,
chặn SSRF đạt, health báo Downloader available. Monitor domain
14:15–14:36 +07: app mới chưa xuất hiện trên Railway (bản cũ vẫn phục
vụ), chờ đăng nhập Railway để xem log/kích hoạt deploy rồi nghiệm thu
iPhone. Kết quả từng nền tảng ở phần staging phía trên giữ nguyên.
