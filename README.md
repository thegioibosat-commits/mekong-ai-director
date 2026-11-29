# Mekong AI Director V1.0

Trung tâm sản xuất phim ngắn AI: quản lý dự án, Chat AI (ChatGPT/Gemini/Muse), ảnh tham chiếu, prompt, sản xuất video qua Google Flow/Gemini, hậu kỳ FFmpeg phía máy chủ, quản lý chi phí và lịch đăng Facebook.

- Dữ liệu dự án, ảnh, video lưu bền vững phía máy chủ (Railway volume `/data`), đồng bộ iPhone/laptop.
- Hậu kỳ FFmpeg máy chủ: ghép chồng mờ 0,5s/1s, nhạc nền, lời dẫn MP3, âm lượng từng nguồn, logo, xuất MP4 H.264 1080×1920.
- API key (nếu có) chỉ đặt qua biến môi trường máy chủ: `OPENAI_API_KEY`, `GEMINI_API_KEY`. Không có khóa trong mã nguồn.
- Chạy: `node server.js` (cần FFmpeg). Triển khai Railway bằng Dockerfile.

Sao lưu/khôi phục: nút trong mục Quản lý dự án và Chi phí & cài đặt (ZIP đầy đủ).
