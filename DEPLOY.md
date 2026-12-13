# Triển khai DUY NGUYỄN – VIDEO & AUDIO STUDIO lên service Director hiện có

Mục tiêu: dùng lại service **Mekong AI Director** trên Railway làm đường dẫn test
mở được trên iPhone. Không mua thêm dịch vụ, không tiêu credit Google Ultra,
không đụng Mekong AI Studio bản chính. Chỉ deploy khi sếp duyệt; bản local/test
đã nghiệm thu trong `TEST-REPORT.md`.

## 1. Sao lưu bản Director cũ TRƯỚC khi triển khai (bắt buộc)

1. Railway → project chứa service Director → ghi lại: tên project/service,
   deployment đang Active (ID + commit), domain hiện tại, volume gắn ở đâu
   (đường dẫn mount, dung lượng), danh sách **tên** biến môi trường
   (không ghi giá trị bí mật vào tài liệu/chat).
2. Sao lưu mã nguồn cũ: giữ nguyên repo/branch/commit đang chạy; tạo tag hoặc
   branch `backup-director-YYYYMMDD` trỏ đúng commit đó. Không force-push đè.
3. Sao lưu dữ liệu volume cũ: tải/ nén toàn bộ thư mục dữ liệu của Director cũ
   (nếu service có endpoint xuất dữ liệu thì dùng; nếu không, dùng Railway
   volume backup/snapshot nếu gói hiện tại có, hoặc chạy lệnh nén trong
   service rồi tải file nén về). Kiểm tra file sao lưu mở được và ghi dung lượng.
4. Chụp màn hình Settings của service (build/start command, healthcheck,
   resource limits) để khôi phục đúng cấu hình cũ.
5. Chỉ tiếp tục khi sao lưu mã + dữ liệu + cấu hình đều xong và kiểm chứng được.

## 2. Biến môi trường cần đặt trên service (chỉ tên, giá trị do sếp giữ)

| Biến | Ý nghĩa |
|---|---|
| `PORT` | Railway tự cấp, không tự đặt |
| `HOST` | `0.0.0.0` (Dockerfile đã đặt; app cũng tự suy ra khi có `PORT`) |
| `DATA_DIR` | `/data` — phải trùng đường dẫn mount của volume |
| `STUDIO_PASSWORD` | Mật khẩu đăng nhập studio (bắt buộc trên service công khai) |
| `STUDIO_SECRET` | Chuỗi bí mật ký cookie 30 ngày (nên đặt riêng, dài, ngẫu nhiên) |
| `STUDIO_MAX_UPLOAD_MB` | Trần tải lên mỗi lượt, mặc định `500` |
| `STUDIO_MAX_QUEUE` | Trần hàng đợi tác vụ, mặc định `20` (chạy 1 tác vụ/lúc) |
| `STUDIO_RETENTION_DAYS` | Tự xóa upload/kết quả cũ hơn số ngày này, mặc định `14` |
| `STUDIO_MAX_DATA_MB` | Trần dung lượng uploads+outputs, mặc định `4096` |
| `STUDIO_FFMPEG_THREADS` | Luồng FFmpeg, mặc định `2` |
| `STUDIO_DEMUCS_THREADS` | Luồng CPU Demucs, mặc định `2` |
| `STUDIO_DEMUCS_MODEL` | Mặc định `htdemucs` (đã nạp sẵn vào image) |
| `STUDIO_DEMUCS_SEGMENT` / `STUDIO_DEMUCS_OVERLAP` | Mặc định `7` / `0.1` để giảm RAM đỉnh |

Không đặt khóa API trả phí nào cho hậu kỳ thông thường. Demucs chạy CPU
miễn phí, chỉ nạp mô hình vào RAM khi người dùng bấm tách giọng, tiến trình
con thoát ngay sau xử lý để giải phóng RAM.

## 3. Triển khai test

1. Đẩy mã `duy-nguyen-studio/` lên repo/branch test của service Director
   (không đè branch bản chính khi chưa duyệt). Railway build bằng `Dockerfile`
   theo `railway.json`, healthcheck `GET /api/health`.
2. Gắn volume tại `/data` (dùng lại volume Director nếu đã sao lưu và sếp
   đồng ý; dữ liệu cũ giữ trong bản sao lưu, app mới dùng `uploads/`,
   `outputs/`, `tmp/`, `history.json` dưới `/data`).
3. Đặt biến môi trường mục 2, deploy, chờ healthcheck xanh.
4. Mở domain test trên iPhone: đăng nhập một lần (cookie nhớ 30 ngày),
   tải video thật, chạy tách MP3 / ghép / xuất Reels, xem trước, tải/lưu
   video về máy, nghe lại. Ghi kết quả vào `TEST-REPORT.md`.
5. Kiểm tra Demucs bằng file nhạc có giọng thật trên service test, đo thời
   gian/RAM trong Railway metrics. Nếu RAM service quá thấp, giảm
   `STUDIO_DEMUCS_SEGMENT` xuống `5` trước khi cân nhắc nâng tài nguyên
   (nâng tài nguyên là chi phí — phải hỏi sếp, không tự mua).

## 4. Rollback an toàn

1. Railway → service Director → Deployments → chọn deployment cũ đã sao lưu
   ở mục 1 → Redeploy/Rollback.
2. Khôi phục biến môi trường + build/start command cũ theo ảnh chụp Settings.
3. Nếu dữ liệu volume đã bị app mới ghi thêm: khôi phục từ bản sao lưu mục 1
   (chỉ ghi đè sau khi đã giữ lại bản sao của trạng thái hiện tại).
4. Mở lại domain, kiểm tra Director cũ hoạt động và dữ liệu/phiên đăng nhập
   cũ còn nguyên trước khi báo rollback xong.

## 5. Giới hạn tài nguyên đã khóa trong mã

- 1 tác vụ FFmpeg/Demucs tại một thời điểm; hàng đợi tối đa 20.
- FFmpeg `-threads 2`, Demucs 2 luồng CPU, không CUDA, ưu tiên thấp (nice).
- Upload/download stream theo chunk, không nạp file dài vào RAM.
- File tạm tự xóa sau tác vụ; retention 14 ngày + trần 4 GB dữ liệu
  (xóa cũ nhất trước, không xóa file của tác vụ đang chạy/chờ).
- Healthcheck nhẹ, không import torch.
