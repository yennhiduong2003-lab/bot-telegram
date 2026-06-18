"""
Bot Telegram trò chuyện + search như ChatGPT — chạy bằng Google Gemini (free).
Bụt viết cho Nhi 💛

Cách hoạt động:
- Nhi nhắn tin trên Telegram -> Telegram gửi tới bot (qua webhook).
- Bot gửi câu hỏi cho Gemini (có bật tìm kiếm Google) -> nhận câu trả lời -> gửi lại Nhi.
- Bot nhớ vài tin nhắn gần nhất trong mỗi cuộc trò chuyện để trả lời mạch lạc.
"""

import os
import logging
from collections import defaultdict, deque

from google import genai
from google.genai import types
from telegram import Update, constants
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ------------------------------------------------------------------
# Cấu hình (đọc từ biến môi trường — Nhi sẽ điền trên Koyeb, không ghi
# thẳng vào code để giữ bí mật token & key)
# ------------------------------------------------------------------
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
# Model Gemini: mặc định bản 3 Flash (free + search free 5.000 lượt/tháng).
# Nếu Google đổi tên model, chỉ cần sửa biến GEMINI_MODEL trên Koyeb.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-3-flash-preview")

# Webhook (Koyeb cấp sẵn domain công khai cho app — Nhi dán vào WEBHOOK_URL)
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "").rstrip("/")
PORT = int(os.environ.get("PORT", "8000"))

# Số tin nhắn gần nhất được nhớ trong mỗi cuộc trò chuyện (user + bot).
MAX_HISTORY = 12

SYSTEM_PROMPT = (
    "Bạn là một trợ lý AI thân thiện, trả lời bằng tiếng Việt tự nhiên, rõ ràng, "
    "ngắn gọn nhưng đầy đủ. Khi câu hỏi cần thông tin mới hoặc thời sự, hãy dùng "
    "công cụ tìm kiếm Google để trả lời chính xác và nêu nguồn nếu có."
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("bot")

# Bộ nhớ hội thoại tạm trong RAM: mỗi chat_id giữ tối đa MAX_HISTORY lượt.
history: dict[int, deque] = defaultdict(lambda: deque(maxlen=MAX_HISTORY))

# Client Gemini (dùng bản async để không làm nghẽn bot).
genai_client = genai.Client(api_key=GEMINI_API_KEY)

GENAI_CONFIG = types.GenerateContentConfig(
    system_instruction=SYSTEM_PROMPT,
    tools=[types.Tool(google_search=types.GoogleSearch())],
)


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Lời chào khi Nhi gõ /start."""
    await update.message.reply_text(
        "Chào bạn! 👋 Mình là trợ lý AI có thể trò chuyện, tìm kiếm thông tin và "
        "trả lời câu hỏi. Cứ nhắn mình bất cứ điều gì nhé!\n\n"
        "Gõ /reset nếu muốn bắt đầu lại cuộc trò chuyện."
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Xoá lịch sử trò chuyện của chat hiện tại."""
    history.pop(update.effective_chat.id, None)
    await update.message.reply_text("Đã xoá lịch sử trò chuyện. Mình nghe đây! 😊")


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Xử lý mọi tin nhắn văn bản: hỏi Gemini rồi trả lời."""
    chat_id = update.effective_chat.id
    user_text = update.message.text

    # Hiện trạng thái "đang gõ..." cho tự nhiên.
    await context.bot.send_chat_action(chat_id=chat_id, action=constants.ChatAction.TYPING)

    convo = history[chat_id]
    convo.append(types.Content(role="user", parts=[types.Part(text=user_text)]))

    try:
        response = await genai_client.aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=list(convo),
            config=GENAI_CONFIG,
        )
        answer = (response.text or "").strip()
        if not answer:
            answer = "Xin lỗi, mình chưa nghĩ ra câu trả lời. Bạn thử hỏi lại cách khác nhé?"
        # Lưu câu trả lời vào lịch sử để giữ mạch hội thoại.
        convo.append(types.Content(role="model", parts=[types.Part(text=answer)]))
    except Exception as exc:  # noqa: BLE001 - báo lỗi thân thiện cho người dùng
        logger.exception("Lỗi khi gọi Gemini")
        msg = str(exc).lower()
        if "429" in msg or "quota" in msg or "resource_exhausted" in msg:
            answer = (
                "Hôm nay mình đã dùng hết lượt miễn phí rồi 😅. "
                "Bạn thử lại sau một lúc nhé!"
            )
        else:
            answer = "Ui, có lỗi xảy ra khi mình xử lý. Bạn thử lại sau chút nha!"
        # Bỏ tin user vừa thêm để không kẹt lịch sử lỗi.
        if convo and convo[-1].role == "user":
            convo.pop()

    # Telegram giới hạn 4096 ký tự/tin -> tự chia nhỏ nếu trả lời dài.
    for i in range(0, len(answer), 4000):
        await update.message.reply_text(answer[i : i + 4000])


def main() -> None:
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))

    if WEBHOOK_URL:
        # Chế độ webhook (dùng trên Koyeb / cloud có domain công khai).
        logger.info("Khởi động ở chế độ webhook tại %s", WEBHOOK_URL)
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{WEBHOOK_URL}/{TELEGRAM_TOKEN}",
            drop_pending_updates=True,
        )
    else:
        # Chế độ polling (dùng khi chạy thử trên máy tính, không cần domain).
        logger.info("Khởi động ở chế độ polling (chạy trên máy cá nhân)")
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
