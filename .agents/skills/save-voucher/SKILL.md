---
name: save-voucher
description: Giải thích, bảo trì và kiểm thử cơ chế mở Chrome trước rồi chạy JavaScript fetch trong trang Shopee của save_voucher.py. Dùng khi cần lần theo quá trình khởi tạo trình duyệt, mượn worker, nhận callback hoặc chẩn đoán timeout.
---

# Mở Chrome trước, gọi fetch khi có yêu cầu lưu mã

Đọc [save_voucher.py](../../../save_voucher.py) từ khối `__main__`. Theo dõi riêng thời điểm Chrome được mở và thời điểm người dùng gửi mã. Ứng dụng mở sẵn Chrome để tái sử dụng cho nhiều lượt lưu. Việc trang Shopee tải xong chỉ đưa trình duyệt vào trạng thái sẵn sàng.

## 1. Khởi tạo trình duyệt

1. `__main__` chạy `init_browser_pool()` trên luồng nền rồi khởi động Flask ở cổng 2008. Giao diện có thể xuất hiện trong khi Chrome vẫn đang mở.
2. `init_browser_pool()` lên lịch tạo `NUM_BROWSERS` worker, mặc định là 5. Mỗi `init_worker()` tạo một thư mục hồ sơ tạm riêng. Trong `_create_chrome_driver()`, khóa `uc_spawn_lock` tuần tự hóa bước tạo Chrome. Các trình duyệt có thể tải trang song song sau khi nhả khóa.
3. `_build_chrome_options()` dùng `--headless=new`, nên Chrome chạy nền dù màn hình không hiện cửa sổ. Driver mở `https://shopee.vn/` bằng `driver.get()` rồi chờ cố định 5 giây. Khoảng chờ này không xác minh trạng thái đăng nhập hay nội dung trang.
4. Sau khi khởi tạo thành công, ứng dụng tăng `ready` và đưa worker vào `driver_pool`. Giao diện gọi `GET /api/status` để xem tiến độ. `available` cho biết số worker đang rảnh tại thời điểm đọc.

## 2. Phân biệt hai lệnh fetch khi lưu một mã

| Nơi thực thi | Đích nhận | Vai trò |
| --- | --- | --- |
| Trang giao diện Flask, trong `runAccountWorker()` | `POST /api/save_voucher` | Gửi một cặp `voucher_code` và `spc_st` cho Python. |
| Trang Shopee trong Chrome do Python điều khiển, trong `_SAVE_VOUCHER_JS` | `POST https://shopee.vn/api/v2/voucher_wallet/save_voucher` | Gửi JSON chứa `voucher_code` trong ngữ cảnh phiên của trình duyệt. |

Khi lần theo một yêu cầu, kiểm tra các bước nối giữa hai lệnh trên.

1. `api_save_voucher()` kiểm tra đầu vào rồi gọi `driver_pool.get(timeout=90)`. Mỗi yêu cầu mượn một worker. Hai mã liên tiếp của cùng tài khoản có thể dùng hai worker khác nhau.
2. `save_voucher_browser()` cập nhật phiên khi giá trị đã chuẩn hóa khác `current_spc_st` của worker. Hàm gọi `driver.execute_async_script(_SAVE_VOUCHER_JS, voucher_code)` trên trang đang mở.
3. JavaScript lấy mã từ `arguments[0]` và hàm hoàn tất từ đối số cuối. `fetch` dùng `credentials: 'include'` để trình duyệt gửi cookie phù hợp với đích đến. Sau khi đọc `res.json()`, JavaScript gọi `callback(data)` để trả kết quả về Python. Khi sửa đoạn này, bảo đảm mỗi nhánh thành công hoặc lỗi đều gọi callback đúng một lần.
4. Flask trả worker vào hàng đợi trong `finally`, diễn giải kết quả rồi trả JSON cho giao diện. Đọc `success`, `already_saved` và `error_msg`. HTTP 200 ở Flask vẫn có thể đi kèm `success: false`. Script hiện chỉ chuyển phần JSON của phản hồi Shopee về Python, nên mã HTTP gốc không có trong kết quả này.

## 3. Xác định bước bị chậm hoặc lỗi

| Dấu hiệu | Điểm cần kiểm tra |
| --- | --- |
| Trang cục bộ đã mở nhưng chưa có worker | Đọc `initializing`, `ready` và `failed` tại `/api/status`. Nếu đã khởi tạo xong và `ready = 0`, Flask trả 503 ngay khi nhận yêu cầu hợp lệ. |
| Chờ khoảng 90 giây rồi nhận 503 | Hết thời gian mượn worker. Yêu cầu này chưa chạy JavaScript lưu mã. |
| `Fetch Error` | Bộ hẹn giờ 10 giây gọi `AbortController.abort()` nếu chưa nhận phản hồi. Script xóa bộ hẹn giờ trước khi đọc JSON. Lỗi mạng hoặc lỗi đọc JSON cũng đi vào nhánh này. |
| `Script Timeout` | WebDriver chờ tối đa 20 giây cho callback. Python dùng cùng nhãn cho mọi ngoại lệ từ `execute_async_script()`. Xem thông báo đã ẩn dữ liệu nhạy cảm để tìm nguyên nhân. |

Khi kiểm thử thay đổi, dùng driver giả ghi lại thứ tự mở trang, mượn worker, chạy script và trả worker. Mô phỏng phản hồi JSON thành công, lỗi đọc JSON và ngoại lệ WebDriver. Kiểm tra worker được trả đúng một lần kể cả khi có lỗi. Dùng dữ liệu phiên giả và tránh ghi cookie hoặc token vào báo cáo.
