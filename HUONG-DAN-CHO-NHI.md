# 🤖 Hướng dẫn đưa Bot Telegram lên Cloud (cho Nhi)

> Bụt viết cho Dương Nhi. Cứ làm tuần tự từng bước, chỗ nào rối thì nhắn Bụt nha! 💛
> Toàn bộ đều **miễn phí, không cần thẻ tín dụng**.

Mình sẽ làm 5 bước:
1. Tạo bot trên Telegram (lấy **TELEGRAM_TOKEN**)
2. Lấy chìa khoá AI Gemini (lấy **GEMINI_API_KEY**)
3. Đưa code lên GitHub
4. Đưa code lên Koyeb để chạy 24/7
5. Bật webhook & thử bot trên điện thoại

---

## Bước 1 — Tạo bot Telegram, lấy TOKEN 🔑

1. Mở **Telegram** trên điện thoại, ô tìm kiếm gõ: **@BotFather** (chọn cái có dấu tích xanh).
2. Bấm **Start**, rồi gõ: `/newbot`
3. BotFather hỏi **tên bot** (tên hiển thị, đặt gì cũng được, ví dụ: `Trợ lý của Nhi`).
4. Rồi hỏi **username** — phải kết thúc bằng `bot`, ví dụ: `tro_ly_cua_nhi_bot` (nếu trùng thì đổi tên khác).
5. Xong, BotFather gửi một dòng chữ kiểu:
   `123456789:AAH...rất-dài...` → **đây chính là TELEGRAM_TOKEN**.
   👉 Copy lại, cất vào ghi chú. **Tuyệt đối không gửi token này cho ai.**

---

## Bước 2 — Lấy chìa khoá AI Gemini (free) 🧠

1. Vào trang: **https://aistudio.google.com/apikey** (đăng nhập bằng Gmail của Nhi).
2. Bấm **Create API key** (Tạo khoá API).
3. Nó hiện ra một chuỗi dài kiểu `AIza....` → **đây là GEMINI_API_KEY**. Copy, cất lại.

> 💡 **An toàn tiền bạc:** Cứ dùng khoá này ở chế độ free, **ĐỪNG bấm "Enable billing"/"Bật thanh toán"** ở đâu cả. Như vậy Google không thể trừ tiền — hết lượt miễn phí thì bot chỉ báo "hết lượt", không phát sinh phí.

---

## Bước 3 — Đưa code lên GitHub 📦

GitHub là "tủ chứa code" miễn phí, để Koyeb lấy code về chạy.

1. Vào **https://github.com** → **Sign up** tạo tài khoản (miễn phí, dùng Gmail của Nhi).
2. Đăng nhập xong, bấm dấu **+** góc trên phải → **New repository**.
3. Đặt tên repo, ví dụ `bot-telegram`. Chọn **Private** (riêng tư) cũng được. Bấm **Create repository**.
4. Ở trang repo vừa tạo, bấm dòng chữ **"uploading an existing file"** (hoặc nút **Add file → Upload files**).
5. Mở thư mục `bot-telegram` trên máy Nhi (nằm trong thư mục `Bụt` ngoài Desktop), **kéo-thả các file sau** vào trang web:
   - `bot.py`
   - `requirements.txt`
   - `Dockerfile`
   - `.gitignore`
   - (KHÔNG cần upload file `.env.example` và `HUONG-DAN-CHO-NHI.md` cũng được)
6. Bấm **Commit changes** (nút xanh) để lưu.

> ⚠️ Đừng bao giờ upload file chứa token/key thật lên GitHub. Code của Bụt đã tách riêng nên upload mấy file trên là an toàn.

---

## Bước 3.5 — Tạo bộ nhớ lâu dài cho bot (Upstash) 🧠

Để bot nhớ tên, sở thích... của Nhi **mãi mãi** (kể cả deploy lại):
1. Vào **https://upstash.com** → **Sign Up** (đăng nhập Google/GitHub, **không cần thẻ**).
2. Bấm **Create Database** → loại **Redis**, đặt tên (vd `bot-nho`), Region chọn **Singapore**, bấm **Create**.
3. Mở database → mục **Connect** → copy chuỗi bắt đầu bằng `rediss://...` → đây là **REDIS_URL** (thêm vào biến môi trường ở Bước 4).

---

## Bước 4 — Đưa lên Koyeb để chạy 24/7 ☁️

1. Vào **https://www.koyeb.com** → **Sign up**, chọn **đăng nhập bằng GitHub** cho nhanh (bấm Authorize).
2. Vào bảng điều khiển, bấm **Create Service** (hoặc **Create App**).
3. Chọn nguồn là **GitHub** → cho phép Koyeb truy cập → chọn đúng repo `bot-telegram` vừa tạo.
4. Phần **Builder**: Koyeb sẽ tự nhận ra `Dockerfile` → để mặc định là được.
5. Phần **Instance**: chọn loại **Free** (Eco/Free — loại 0 đồng).
6. Phần **Environment variables** (Biến môi trường) — bấm **Add variable** và thêm lần lượt:

   | Name (Tên) | Value (Giá trị) |
   |---|---|
   | `TELEGRAM_TOKEN` | dán token ở Bước 1 |
   | `GEMINI_API_KEY` | dán key ở Bước 2 |
   | `REDIS_URL` | dán chuỗi `rediss://...` từ Upstash (để bot nhớ lâu dài) |

   (Chưa thêm `WEBHOOK_URL` vội — làm ở Bước 5.)
7. Phần **Exposed ports / Health check**: để cổng **8000** (mặc định thường đã đúng).
8. Bấm **Deploy**. Chờ vài phút cho Koyeb build xong (đèn chuyển xanh **Healthy**).

---

## Bước 5 — Bật webhook & thử bot 📱

1. Sau khi deploy, Koyeb cho Nhi một **địa chỉ công khai**, kiểu:
   `https://ten-app-cua-ban-xxxx.koyeb.app` → **copy địa chỉ này**.
2. Quay lại phần **Environment variables** của service trên Koyeb, **Add variable** thêm:

   | Name | Value |
   |---|---|
   | `WEBHOOK_URL` | dán địa chỉ Koyeb vừa copy (ví dụ `https://...koyeb.app`) |

3. Bấm **Save / Redeploy** để Koyeb chạy lại với biến mới.
4. Chờ đèn xanh **Healthy** lần nữa.
5. Mở **Telegram trên điện thoại**, tìm bot của Nhi (theo username đã đặt ở Bước 1), bấm **Start** và **nhắn thử**:
   - "Chào bạn, bạn là ai?"
   - "Thời tiết Hà Nội hôm nay thế nào?" (câu này để thử khả năng search)

Nếu bot trả lời → **xong rồi, tuyệt vời!** 🎉 Bot giờ chạy 24/7, Nhi tắt máy tính nó vẫn hoạt động.

---

## Khi có trục trặc 🔧

- **Bot không trả lời:** Vào Koyeb → service → tab **Logs**, chụp màn hình gửi Bụt, Bụt soi giúp.
- **Báo "hết lượt":** đã dùng hết lượt free trong ngày, chờ hôm sau, hoặc nhắn Bụt đổi sang model free khác.
- **Lỗi tên model:** nếu logs báo không tìm thấy model, thêm biến `GEMINI_MODEL` với giá trị `gemini-2.5-flash` (bản này chắc chắn có), rồi redeploy.
- **Bất cứ chỗ nào rối:** cứ nhắn Bụt, mình đi cùng Nhi từng bước! 🤗
