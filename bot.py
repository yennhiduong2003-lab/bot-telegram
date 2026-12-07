"""
Bot Telegram trò chuyện + search như ChatGPT — chạy bằng Google Gemini (free).
Bụt viết cho Nhi 💛

Cách hoạt động:
- Nhi nhắn tin trên Telegram -> Telegram gửi tới bot (qua webhook).
- Bot gửi câu hỏi cho Gemini (có bật tìm kiếm Google) -> nhận câu trả lời -> gửi lại Nhi.
- Bot nhớ NGẮN HẠN: vài lượt gần nhất trong cuộc trò chuyện.
- Bot nhớ DÀI HẠN: tự ghi những điều quan trọng về người dùng (tên, sở thích, cách
  xưng hô...) vào Redis (Upstash) để nhớ mãi, kể cả khi khởi động/deploy lại.
  Nếu chưa cắm Redis (không có REDIS_URL) thì dùng bộ nhớ tạm trong RAM để chạy thử.
"""

import os
import json
import logging
from collections import defaultdict, deque

import telegramify_markdown
from google import genai
from google.genai import types
from telegram import Update, constants
from telegram.constants import ParseMode
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    ContextTypes,
    filters,
)

# ------------------------------------------------------------------
# Cấu hình (đọc từ biến môi trường — Nhi điền trên Koyeb, không ghi
# thẳng vào code để giữ bí mật token & key)
# ------------------------------------------------------------------
TELEGRAM_TOKEN = os.environ["TELEGRAM_TOKEN"]
GEMINI_API_KEY = os.environ["GEMINI_API_KEY"]
# Model Gemini: mặc định bản 2.5 Flash-Lite (free tier rộng rãi hơn bản flash thường,
# đã test chạy + search OK). Đổi qua biến GEMINI_MODEL nếu muốn.
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.5-flash-lite")

# Webhook (Koyeb cấp sẵn domain công khai cho app — Nhi dán vào WEBHOOK_URL)
WEBHOOK_URL = os.environ.get("WEBHOOK_URL", "").rstrip("/")
PORT = int(os.environ.get("PORT", "8000"))

# Bộ nhớ dài hạn: chuỗi kết nối Redis (Upstash). Để trống -> dùng RAM tạm.
REDIS_URL = os.environ.get("REDIS_URL", "")

# Số lượt hội thoại gần nhất được nhớ (ngắn hạn).
MAX_HISTORY = 16

SYSTEM_PROMPT = (
    "Bạn là một trợ lý AI thân thiện, trả lời bằng tiếng Việt tự nhiên, rõ ràng, "
    "ngắn gọn nhưng đầy đủ. Khi câu hỏi cần thông tin mới hoặc thời sự, hãy dùng "
    "công cụ tìm kiếm Google để trả lời chính xác và nêu nguồn nếu có.\n\n"
    "QUAN TRỌNG về cách trình bày (bạn đang trả lời trong ứng dụng chat Telegram):\n"
    "- TUYỆT ĐỐI KHÔNG dùng bảng (table) với dấu | và các dòng gạch ngang ---, "
    "vì Telegram không hiển thị được bảng.\n"
    "- Khi cần so sánh hoặc liệt kê, dùng gạch đầu dòng bằng '-' (mỗi ý một dòng), "
    "có thể in đậm **từ khoá** để nhấn mạnh.\n"
    "- Trình bày gọn gàng, dễ đọc trên điện thoại, như đang nhắn tin trò chuyện."
)

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger("bot")

genai_client = genai.Client(api_key=GEMINI_API_KEY)
SEARCH_TOOL = types.Tool(google_search=types.GoogleSearch())


# ==================================================================
# BỘ NHỚ: dùng Redis (Upstash) để nhớ lâu dài nếu có REDIS_URL.
# LUÔN có bộ nhớ RAM dự phòng: nếu Redis hỏng/mất kết nối thì bot tự
# chuyển sang RAM và vẫn trò chuyện bình thường (không bao giờ đứng im).
# ==================================================================
_ram_history: dict[int, deque] = defaultdict(lambda: deque(maxlen=MAX_HISTORY))
_ram_profile: dict[int, str] = {}

if REDIS_URL:
    import redis.asyncio as aioredis

    # Giới hạn thời gian chờ để Redis chết KHÔNG làm bot treo lâu.
    rdb = aioredis.from_url(
        REDIS_URL,
        decode_responses=True,
        socket_connect_timeout=5,
        socket_timeout=5,
    )
    logger.info("Bộ nhớ dài hạn: Redis (Upstash) — có dự phòng RAM nếu lỗi ✅")
else:
    rdb = None
    logger.info("Bộ nhớ dài hạn: RAM tạm (chưa cắm Redis) — sẽ quên khi khởi động lại ⚠️")

# Chỉ cảnh báo Redis hỏng 1 lần cho đỡ ngập log.
_redis_warned = False


def _redis_failed(exc: Exception) -> None:
    global _redis_warned
    if not _redis_warned:
        logger.warning("Redis không dùng được -> tạm chuyển sang bộ nhớ RAM. Lỗi: %s", exc)
        _redis_warned = True


async def mem_get_history(chat_id: int) -> list[dict]:
    if rdb:
        try:
            raw = await rdb.get(f"history:{chat_id}")
            return json.loads(raw) if raw else []
        except Exception as exc:  # noqa: BLE001 - Redis hỏng -> dùng RAM, không để bot sập
            _redis_failed(exc)
    return list(_ram_history[chat_id])


async def mem_save_history(chat_id: int, items: list[dict]) -> None:
    items = items[-MAX_HISTORY:]
    _ram_history[chat_id] = deque(items, maxlen=MAX_HISTORY)  # luôn giữ bản RAM dự phòng
    if rdb:
        try:
            await rdb.set(f"history:{chat_id}", json.dumps(items, ensure_ascii=False))
        except Exception as exc:  # noqa: BLE001
            _redis_failed(exc)


async def mem_get_profile(chat_id: int) -> str:
    if rdb:
        try:
            val = await rdb.get(f"profile:{chat_id}")
            if val is not None:
                return val
        except Exception as exc:  # noqa: BLE001
            _redis_failed(exc)
    return _ram_profile.get(chat_id, "")


async def mem_save_profile(chat_id: int, profile: str) -> None:
    _ram_profile[chat_id] = profile  # luôn giữ bản RAM dự phòng
    if rdb:
        try:
            await rdb.set(f"profile:{chat_id}", profile)
        except Exception as exc:  # noqa: BLE001
            _redis_failed(exc)


async def mem_clear_history(chat_id: int) -> None:
    _ram_history.pop(chat_id, None)
    if rdb:
        try:
            await rdb.delete(f"history:{chat_id}")
        except Exception as exc:  # noqa: BLE001
            _redis_failed(exc)


async def mem_clear_profile(chat_id: int) -> None:
    _ram_profile.pop(chat_id, None)
    if rdb:
        try:
            await rdb.delete(f"profile:{chat_id}")
        except Exception as exc:  # noqa: BLE001
            _redis_failed(exc)


def to_contents(items: list[dict]) -> list[types.Content]:
    return [
        types.Content(role=i["role"], parts=[types.Part(text=i["text"])])
        for i in items
    ]


# ==================================================================
# Cập nhật bộ nhớ dài hạn: sau mỗi lượt, nhờ model rút ra thông tin
# đáng nhớ về người dùng và ghi lại (gọn gàng).
# ==================================================================
# Từ khoá gợi ý tin nhắn có thông tin cá nhân đáng ghi nhớ -> mới cần cập nhật bộ nhớ.
# Giúp tiết kiệm lượt gọi AI: câu hỏi vặt (giá vàng, thời tiết...) thì bỏ qua.
MEMORY_TRIGGERS = (
    "tên", "gọi", "xưng", "thích", "ghét", "sở thích", "nghề", "làm việc", "công việc",
    "tuổi", "sinh", "quê", "nhà", "học", "nhớ", "đừng quên", "ghi nhớ", "yêu", "người yêu",
    "gia đình", "bố", "mẹ", "chị", "anh", "em là", "chị là", "anh là", "mình là", "tôi là",
    "sở trường", "mục tiêu", "ước mơ", "dị ứng", "kiêng",
)


def should_update_memory(text: str) -> bool:
    low = text.lower()
    return any(k in low for k in MEMORY_TRIGGERS)


async def update_profile(chat_id: int, profile: str, user_text: str, answer: str) -> None:
    prompt = (
        "Bạn đang quản lý 'sổ ghi nhớ' lâu dài về một người dùng để trợ lý AI phục vụ "
        "tốt hơn. Chỉ ghi những thông tin BỀN VỮNG, đáng nhớ về người dùng: tên, biệt "
        "danh, cách muốn được xưng hô, tên người dùng đặt cho bot, sở thích, nghề nghiệp, "
        "thói quen, yêu cầu về cách trả lời... KHÔNG ghi câu hỏi vặt hay thông tin nhất "
        "thời.\n\n"
        f"SỔ GHI NHỚ HIỆN TẠI:\n{profile or '(trống)'}\n\n"
        f"Người dùng vừa nói: \"{user_text}\"\n"
        f"Trợ lý vừa trả lời: \"{answer}\"\n\n"
        "Hãy trả về TOÀN BỘ sổ ghi nhớ sau khi cập nhật, dạng gạch đầu dòng ngắn gọn "
        "tiếng Việt. Nếu không có gì mới đáng ghi, trả lại sổ cũ y nguyên. "
        "CHỈ trả về nội dung sổ, không thêm lời giải thích."
    )
    try:
        r = await genai_client.aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=prompt,
            config=types.GenerateContentConfig(),
        )
        new_profile = (r.text or "").strip()
        if new_profile and new_profile != profile:
            await mem_save_profile(chat_id, new_profile[:2000])
            logger.info("Đã cập nhật bộ nhớ dài hạn cho chat %s", chat_id)
    except Exception:  # noqa: BLE001 - lỗi cập nhật bộ nhớ không được làm hỏng cuộc trò chuyện
        logger.warning("Không cập nhật được bộ nhớ dài hạn (bỏ qua)")


# ==================================================================
# Các lệnh & xử lý tin nhắn
# ==================================================================
async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await update.message.reply_text(
        "Chào bạn! 👋 Mình là trợ lý AI có thể trò chuyện, tìm kiếm thông tin và "
        "trả lời câu hỏi. Mình còn nhớ được những điều bạn dặn nữa đó!\n\n"
        "- /reset: quên cuộc trò chuyện hiện tại (vẫn nhớ thông tin về bạn)\n"
        "- /quenhet: xoá luôn mọi thứ mình nhớ về bạn"
    )


async def reset(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    await mem_clear_history(update.effective_chat.id)
    await update.message.reply_text(
        "Đã làm mới cuộc trò chuyện. Mình vẫn nhớ thông tin về bạn nha! 😊"
    )


async def quenhet(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    chat_id = update.effective_chat.id
    await mem_clear_history(chat_id)
    await mem_clear_profile(chat_id)
    await update.message.reply_text("Mình đã xoá hết mọi thứ và quên sạch rồi. 🧹")


async def chat(update: Update, context: ContextTypes.DEFAULT_TYPE) -> None:
    """Xử lý mọi tin nhắn văn bản: đọc bộ nhớ -> hỏi Gemini -> trả lời -> ghi nhớ."""
    chat_id = update.effective_chat.id
    user_text = update.message.text

    await context.bot.send_chat_action(chat_id=chat_id, action=constants.ChatAction.TYPING)

    history = await mem_get_history(chat_id)
    profile = await mem_get_profile(chat_id)

    # Ghép phần "ghi nhớ lâu dài" vào lời dặn để bot luôn nhớ về người dùng.
    system_prompt = SYSTEM_PROMPT
    if profile:
        system_prompt += (
            "\n\nGHI NHỚ LÂU DÀI VỀ NGƯỜI DÙNG (luôn tôn trọng và áp dụng):\n" + profile
        )
    config = types.GenerateContentConfig(
        system_instruction=system_prompt,
        tools=[SEARCH_TOOL],
    )

    contents = to_contents(history)
    contents.append(types.Content(role="user", parts=[types.Part(text=user_text)]))

    try:
        response = await genai_client.aio.models.generate_content(
            model=GEMINI_MODEL,
            contents=contents,
            config=config,
        )
        answer = (response.text or "").strip()
        if not answer:
            answer = "Xin lỗi, mình chưa nghĩ ra câu trả lời. Bạn thử hỏi lại cách khác nhé?"

        # Lưu lượt này vào lịch sử ngắn hạn.
        history.append({"role": "user", "text": user_text})
        history.append({"role": "model", "text": answer})
        await mem_save_history(chat_id, history)

        await send_reply(update, answer)

        # Sau khi trả lời, chỉ cập nhật bộ nhớ dài hạn khi tin nhắn có dấu hiệu
        # thông tin cá nhân -> tiết kiệm lượt gọi AI miễn phí.
        if should_update_memory(user_text):
            await update_profile(chat_id, profile, user_text, answer)
    except Exception as exc:  # noqa: BLE001 - báo lỗi thân thiện cho người dùng
        logger.exception("Lỗi khi gọi Gemini")
        msg = str(exc).lower()
        if "429" in msg or "quota" in msg or "resource_exhausted" in msg:
            answer = "Hôm nay mình đã dùng hết lượt miễn phí rồi 😅. Bạn thử lại sau một lúc nhé!"
        else:
            answer = "Ui, có lỗi xảy ra khi mình xử lý. Bạn thử lại sau chút nha!"
        await send_reply(update, answer)


def split_text(text: str, limit: int = 3500) -> list[str]:
    """Chia text dài thành các đoạn <= limit, ưu tiên cắt ở ranh giới dòng."""
    chunks, current = [], ""
    for line in text.split("\n"):
        if len(current) + len(line) + 1 > limit and current:
            chunks.append(current)
            current = ""
        while len(line) > limit:  # dòng đơn lẻ quá dài thì cắt cứng
            chunks.append(line[:limit])
            line = line[limit:]
        current += line + "\n"
    if current.strip():
        chunks.append(current)
    return chunks or [text]


async def send_reply(update: Update, answer: str) -> None:
    """Gửi câu trả lời: dịch markdown sang định dạng Telegram, có dự phòng."""
    for chunk in split_text(answer):
        try:
            pretty = telegramify_markdown.markdownify(chunk)
            await update.message.reply_text(pretty, parse_mode=ParseMode.MARKDOWN_V2)
        except Exception:  # noqa: BLE001 - nếu định dạng lỗi, gửi chữ trơn để chắc chắn tới nơi
            logger.warning("Không gửi được dạng MarkdownV2, gửi chữ trơn thay thế")
            await update.message.reply_text(chunk)


def main() -> None:
    app = Application.builder().token(TELEGRAM_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("reset", reset))
    app.add_handler(CommandHandler("quenhet", quenhet))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, chat))

    if WEBHOOK_URL:
        logger.info("Khởi động ở chế độ webhook tại %s", WEBHOOK_URL)
        app.run_webhook(
            listen="0.0.0.0",
            port=PORT,
            url_path=TELEGRAM_TOKEN,
            webhook_url=f"{WEBHOOK_URL}/{TELEGRAM_TOKEN}",
            drop_pending_updates=True,
        )
    else:
        logger.info("Khởi động ở chế độ polling (chạy trên máy cá nhân)")
        app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
