# Vini3D 1.1.0

## Tính năng mới
- **Đặt thanh theo nét**: panel "Việc chính" trong thẻ Chi tiết. Chọn tiết diện, bấm "Đặt thanh theo nét", bấm từng đoạn nét dựng/đường chuẩn — thanh tự nằm dọc theo đoạn, đúng chiều dài và góc, tự đặt tên theo vai trò (Cột, Thanh ngang, Thanh dọc, Thanh dốc). Không cần nhập tọa độ tâm hay xoay trục.
- **Bắt điểm khi kéo**: kéo dời chi tiết tự bắt vào đầu nét, điểm giữa nét, tâm chi tiết khác và mặt đất; dòng đo hiện rõ đang bắt vào đâu. Nhân bản một chi tiết thì bản sao lệch sang bên cho dễ nắm kéo, không còn trùng khít bản gốc.
- **Nhân bản theo nhóm/dãy**: giữ Ctrl bấm chọn nhiều chi tiết trong danh sách, chọn hướng X/Y/Z, khoảng cách và số bản thêm, xác nhận hai bước để tạo cả dãy — ví dụ nhân bản cả một vì kèo thành nhiều vì kèo cách đều.

## Hiệu năng
- **Chống giật lag khi xoay/dời/zoom**: lúc đang kéo, phần mềm vẽ nhanh không tính nét khuất; thả chuột mới vẽ đầy đủ. Trên mô hình thử 82 chi tiết (19.152 cạnh), khung hình khi kéo giảm từ khoảng 1.458 ms xuống khoảng 21 ms.

## Sửa lỗi
- Hai cửa sổ ghi dữ liệu cùng lúc không còn tranh file tạm làm hỏng thư viện.
- Máy chủ nội bộ kiểm tra Host, chặn trang web lạ đọc dữ liệu qua địa chỉ local.
- Cửa sổ thứ hai báo đúng cổng thực tế.
- Vượt giới hạn dung lượng thư viện không còn làm bẩn các lần lưu sau.
- Tên file cấm trên Windows (CON, PRN, AUX, NUL, COM1–9, LPT1–9) được xử lý an toàn.

## Lưu ý
- File cài đặt chưa ký số, Windows SmartScreen có thể cảnh báo ở lần chạy đầu: bấm "Thông tin thêm" rồi "Vẫn chạy".
