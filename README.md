# Mekong AI Director V1.0

Ứng dụng web độc lập quản lý và điều hướng sản xuất phim ngắn AI. Không sửa hoặc ảnh hưởng Mekong AI Video Studio V2.1.0.

## Chạy cục bộ
`node server.js` rồi mở http://localhost:8080

## Dữ liệu
Dữ liệu dự án lưu tự động trong trình duyệt (localStorage), video cảnh lưu trong IndexedDB trên cùng thiết bị/trình duyệt, có sao lưu/khôi phục JSON cho dữ liệu dự án.

## Kết nối AI
V1.0 không lưu API key trong frontend và không giả lập phản hồi AI. GPT/Muse/Gemini/Flow được dùng qua cơ chế chuyển giao gói câu lệnh + nút mở nền tảng; kết quả AI dán ngược vào mục Chat AI để nhập thành phân cảnh.
