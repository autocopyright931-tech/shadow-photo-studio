import os
import io
import time
import asyncio
import logging
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageEnhance, ImageFilter, ImageOps, ImageDraw
from flask import Flask, jsonify

from telegram import (
    Update,
    ReplyKeyboardMarkup,
    KeyboardButton,
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from telegram.constants import ChatMemberStatus
from telegram.ext import (
    Application,
    CommandHandler,
    MessageHandler,
    CallbackQueryHandler,
    ContextTypes,
    filters,
)

# ==========================================
# CONFIGURATION
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CUTOUT_API_KEY = os.getenv("CUTOUT_API_KEY", "").strip()
CUTOUT_URL = os.getenv("CUTOUT_URL", "https://api.cutoutlabs.com/v1.0/removebg").strip()

# Render নিজে এই ভ্যারিয়েবল সেট করে (https://your-app.onrender.com)
SELF_URL = os.getenv("RENDER_EXTERNAL_URL", "").strip()

CHANNEL_USERNAME = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"

TIMEZONE = ZoneInfo("Asia/Dhaka")
MAX_FILE_SIZE = 12 * 1024 * 1024

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logging.getLogger("httpx").setLevel(logging.WARNING)
logger = logging.getLogger("SHADOW_STUDIO")

web = Flask(__name__)

# একসাথে সর্বোচ্চ ৩টি ছবি প্রসেস হবে (Render ফ্রি RAM বাঁচাতে)
JOB_LIMIT = asyncio.Semaphore(3)


# ==========================================
# WEB SERVER + KEEP ALIVE
# ==========================================

@web.route("/")
def home():
    return "SHADOW PHOTO STUDIO IS RUNNING"


@web.route("/health")
def health():
    return jsonify({"status": "ok"})


def run_web():
    web.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000")),
        debug=False,
        use_reloader=False,
    )


def keep_alive():
    """প্রতি ৪ মিনিটে নিজেকে ping করে, যাতে Render ঘুমিয়ে না পড়ে।"""
    if not SELF_URL:
        logger.info("RENDER_EXTERNAL_URL নেই, keep-alive বন্ধ।")
        return

    while True:
        time.sleep(240)
        try:
            requests.get(SELF_URL + "/health", timeout=15)
        except Exception:
            logger.warning("Keep-alive ping failed")


# ==========================================
# KEYBOARDS
# ==========================================

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton("✨ ছবি উন্নত করুন"), KeyboardButton("🪄 ব্যাকগ্রাউন্ড পরিবর্তন")],
        [KeyboardButton("🪪 পাসপোর্ট ছবি"), KeyboardButton("🖨 প্রিন্ট ও লেমিনেশন")],
        [KeyboardButton("✂️ ছবি ক্রপ"), KeyboardButton("ℹ️ সাহায্য")],
        [KeyboardButton("❌ বাতিল")],
    ],
    resize_keyboard=True,
)

VERIFY_KEYBOARD = InlineKeyboardMarkup([
    [InlineKeyboardButton("📢 চ্যানেলে যোগ দিন", url=CHANNEL_URL)],
    [InlineKeyboardButton("✅ যাচাই করুন", callback_data="verify")],
])

BACKGROUND_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("⚪ সাদা", callback_data="bg_white"),
        InlineKeyboardButton("🔵 নীল", callback_data="bg_blue"),
    ],
    [
        InlineKeyboardButton("🟢 সবুজ", callback_data="bg_green"),
        InlineKeyboardButton("⚫ কালো", callback_data="bg_black"),
    ],
    [InlineKeyboardButton("🪄 স্বচ্ছ PNG", callback_data="bg_transparent")],
])

PASSPORT_KEYBOARD = InlineKeyboardMarkup([
    [InlineKeyboardButton("⚪ সাদা ব্যাকগ্রাউন্ড", callback_data="passport_white")],
    [InlineKeyboardButton("🔵 নীল ব্যাকগ্রাউন্ড", callback_data="passport_blue")],
])

CROP_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("১:১ স্কয়ার", callback_data="crop_square"),
        InlineKeyboardButton("৪:৫", callback_data="crop_45"),
    ],
    [
        InlineKeyboardButton("৩:৪", callback_data="crop_34"),
        InlineKeyboardButton("১৬:৯", callback_data="crop_169"),
    ],
    [InlineKeyboardButton("মূল অনুপাত", callback_data="crop_original")],
])

PRINT_KEYBOARD = InlineKeyboardMarkup([
    [InlineKeyboardButton("📸 4 × 6 ইঞ্চি", callback_data="print_4x6")],
    [InlineKeyboardButton("📸 5 × 7 ইঞ্চি", callback_data="print_5x7")],
    [InlineKeyboardButton("📄 A4 পেপার", callback_data="print_a4")],
])

SERVICE_PATTERN = (
    "^(bg_white|bg_blue|bg_green|bg_black|bg_transparent|"
    "passport_white|passport_blue|"
    "crop_square|crop_45|crop_34|crop_169|crop_original|"
    "print_4x6|print_5x7|print_a4)$"
)


# ==========================================
# GENERAL HELPERS
# ==========================================

def current_time():
    return datetime.now(TIMEZONE).strftime("%d-%m-%Y | %I:%M %p")


def welcome_text(user):
    return (
        "✨ SHADOW PHOTO STUDIO ✨\n\n"
        f"👤 নাম: {user.full_name}\n"
        f"🆔 আইডি: {user.id}\n"
        f"🕒 বর্তমান সময়: {current_time()}\n\n"
        "📸 নিচের মেনু থেকে সার্ভিস নির্বাচন করুন।"
    )


async def is_joined(bot, user_id):
    try:
        member = await bot.get_chat_member(CHANNEL_USERNAME, user_id)
        return (
            member.status in (
                ChatMemberStatus.MEMBER,
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.OWNER,
            )
            or getattr(member, "is_member", False)
        )
    except Exception:
        # বটকে চ্যানেলে Admin না করলে এখানে error আসে
        logger.exception("Channel membership check failed")
        return False


async def require_membership(update, context):
    if await is_joined(context.bot, update.effective_user.id):
        return True

    await update.effective_message.reply_text(
        "🔒 প্রথমে আমাদের চ্যানেলে যোগ দিন।\nতারপর যাচাই বাটনে চাপ দিন।",
        reply_markup=VERIFY_KEYBOARD,
    )
    return False


def open_image(data):
    image = Image.open(io.BytesIO(data))
    image = ImageOps.exif_transpose(image)
    image.load()

    if image.width * image.height > 40000000:
        raise ValueError("ছবির রেজোলিউশন অনেক বেশি।")

    return image


def save_jpeg(image, quality=95):
    output = io.BytesIO()
    image.convert("RGB").save(
        output,
        format="JPEG",
        quality=quality,
        optimize=True,
        dpi=(300, 300),
    )
    output.seek(0)
    return output


def center_crop(image, ratio, top_bias=0.5):
    width, height = image.size

    if width / height > ratio:
        new_width = int(height * ratio)
        left = (width - new_width) // 2
        return image.crop((left, 0, left + new_width, height))

    new_height = int(width / ratio)
    top = int((height - new_height) * top_bias)
    return image.crop((0, top, width, top + new_height))


# ==========================================
# IMAGE FUNCTIONS (চলবে আলাদা thread-এ)
# ==========================================

def enhance_photo(data):
    image = open_image(data).convert("RGB")
    width, height = image.size

    if max(width, height) < 2400:
        scale = min(2, 2400 / max(width, height))
        image = image.resize(
            (int(width * scale), int(height * scale)),
            Image.Resampling.LANCZOS,
        )

    image = ImageEnhance.Contrast(image).enhance(1.07)
    image = ImageEnhance.Color(image).enhance(1.05)
    image = ImageEnhance.Brightness(image).enhance(1.02)
    image = image.filter(ImageFilter.UnsharpMask(radius=1.5, percent=100, threshold=4))

    return save_jpeg(image, 96)


def remove_background(data):
    if not CUTOUT_API_KEY:
        raise RuntimeError("API_KEY_MISSING")

    image = open_image(data).convert("RGB")

    # বড় ছবি API-তে পাঠানোর আগে ছোট করা হচ্ছে (দ্রুত ও সস্তা)
    image.thumbnail((2500, 2500), Image.Resampling.LANCZOS)
    upload = save_jpeg(image, 92)

    response = requests.post(
        CUTOUT_URL,
        headers={"X-Api-Key": CUTOUT_API_KEY},
        files={"image_file": ("photo.jpg", upload.getvalue(), "image/jpeg")},
        data={"size": "auto", "format": "png"},
        timeout=(10, 90),
    )

    code = response.status_code
    if code in (401, 403):
        raise RuntimeError("API_KEY_INVALID")
    if code == 402:
        raise RuntimeError("API_QUOTA")
    if code == 429:
        raise RuntimeError("API_LIMIT")
    if code == 503:
        raise RuntimeError("API_UNAVAILABLE")

    response.raise_for_status()

    if not response.content.startswith(b"\x89PNG"):
        raise RuntimeError("INVALID_IMAGE")

    return response.content


def change_background(data, color):
    image = open_image(data).convert("RGBA")
    background = Image.new("RGBA", image.size, color)
    background.alpha_composite(image)
    return save_jpeg(background, 96)


def passport_photo(data, color):
    image = open_image(data).convert("RGBA")

    # মাথার উপরে একটু জায়গা রাখতে উপরের দিকে বেশি ঝুঁকে ক্রপ
    image = center_crop(image, 35 / 45, top_bias=0.15)
    image = image.resize((413, 531), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (413, 531), color)
    canvas.alpha_composite(image)

    return save_jpeg(canvas, 96)


def crop_photo(data, ratio):
    image = open_image(data)

    if ratio is None:
        return save_jpeg(image)

    return save_jpeg(center_crop(image, ratio), 96)


def laminated_print(data, size):
    image = open_image(data).convert("RGB")

    sizes = {
        "4x6": (1200, 1800),
        "5x7": (1500, 2100),
        "a4": (2480, 3508),
    }

    if size not in sizes:
        raise ValueError("প্রিন্ট সাইজ পাওয়া যায়নি।")

    target_w, target_h = sizes[size]

    if image.width > image.height and size != "a4":
        target_w, target_h = target_h, target_w

    canvas = Image.new("RGB", (target_w, target_h), (255, 255, 255))

    margin = max(35, int(min(target_w, target_h) * 0.035))
    image.thumbnail(
        (target_w - margin * 2 - 16, target_h - margin * 2 - 16),
        Image.Resampling.LANCZOS,
    )

    card = Image.new("RGB", (image.width + 16, image.height + 16), (255, 255, 255))
    card.paste(image, (8, 8))

    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle(
        (0, 0, card.width - 1, card.height - 1),
        radius=12,
        outline=(215, 220, 228),
        width=5,
    )

    overlay = Image.new("RGBA", card.size, (0, 0, 0, 0))
    gloss = ImageDraw.Draw(overlay)
    gloss.polygon(
        [
            (0, 0),
            (card.width, 0),
            (int(card.width * 0.65), int(card.height * 0.35)),
            (0, int(card.height * 0.15)),
        ],
        fill=(255, 255, 255, 48),
    )
    gloss.line(
        [(0, int(card.height * 0.16)), (int(card.width * 0.65), 0)],
        fill=(255, 255, 255, 85),
        width=max(2, card.width // 300),
    )

    card = Image.alpha_composite(card.convert("RGBA"), overlay).convert("RGB")

    x = (target_w - card.width) // 2
    y = (target_h - card.height) // 2
    canvas.paste(card, (x, y))

    return save_jpeg(canvas, 97)


# ==========================================
# TELEGRAM PHOTO DOWNLOAD
# ==========================================

async def get_image_bytes(update, context):
    message = update.effective_message

    if message.photo:
        file_id = message.photo[-1].file_id
        file_size = message.photo[-1].file_size

    elif message.document:
        document = message.document

        if not document.mime_type or not document.mime_type.startswith("image/"):
            raise ValueError("শুধু ছবি পাঠান।")

        file_id = document.file_id
        file_size = document.file_size

    else:
        raise ValueError("একটি ছবি পাঠান।")

    if file_size and file_size > MAX_FILE_SIZE:
        raise ValueError("ছবির সাইজ ১২ MB-এর বেশি।")

    telegram_file = await context.bot.get_file(file_id)
    return bytes(await telegram_file.download_as_bytearray())


# ==========================================
# ERROR MESSAGES
# ==========================================

def readable_error(error):
    errors = {
        "API_KEY_MISSING": "Background API Key সেট করা নেই।",
        "API_KEY_INVALID": "Background API Key ভুল অথবা নিষ্ক্রিয়।",
        "API_QUOTA": "Background API-এর কোটা শেষ হয়েছে।",
        "API_LIMIT": "API ব্যবহারের সীমা শেষ হয়েছে। পরে চেষ্টা করুন।",
        "API_UNAVAILABLE": "Background API এখন সাময়িকভাবে কাজ করছে না।",
        "INVALID_IMAGE": "API থেকে সঠিক ছবি পাওয়া যায়নি।",
    }

    if isinstance(error, ValueError):
        return str(error)

    if isinstance(error, requests.exceptions.Timeout):
        return "API সাড়া দিতে দেরি করছে। আবার চেষ্টা করুন।"

    return errors.get(
        str(error),
        "ছবি প্রসেস করা যায়নি। অন্য ছবি দিয়ে চেষ্টা করুন।",
    )


# ==========================================
# PROCESS PHOTO
# ==========================================

BG_COLORS = {
    "bg_white": (255, 255, 255, 255),
    "bg_blue": (40, 105, 190, 255),
    "bg_green": (0, 150, 80, 255),
    "bg_black": (0, 0, 0, 255),
}

CROP_RATIOS = {
    "crop_square": 1,
    "crop_45": 4 / 5,
    "crop_34": 3 / 4,
    "crop_169": 16 / 9,
    "crop_original": None,
}


async def process_photo(update, context):
    message = update.effective_message
    mode = context.user_data.get("mode")

    if not mode:
        await message.reply_text(
            "আগে মেনু থেকে একটি সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD,
        )
        return

    status = await message.reply_text("⏳ ছবি প্রসেস হচ্ছে... অপেক্ষা করুন।")

    try:
        data = await get_image_bytes(update, context)

        async with JOB_LIMIT:
            if mode == "enhance":
                result = await asyncio.to_thread(enhance_photo, data)
                filename = "enhanced_photo.jpg"
                caption = "✨ ছবি উন্নত করা সম্পন্ন হয়েছে।"

            elif mode == "bg_transparent":
                output = await asyncio.to_thread(remove_background, data)
                result = io.BytesIO(output)
                filename = "transparent_photo.png"
                caption = "🪄 ব্যাকগ্রাউন্ড সরানো হয়েছে।"

            elif mode in BG_COLORS:
                output = await asyncio.to_thread(remove_background, data)
                result = await asyncio.to_thread(change_background, output, BG_COLORS[mode])
                filename = "background_changed.jpg"
                caption = "🪄 ব্যাকগ্রাউন্ড পরিবর্তন সম্পন্ন।"

            elif mode in ("passport_white", "passport_blue"):
                output = await asyncio.to_thread(remove_background, data)
                color = (255, 255, 255, 255) if mode == "passport_white" else (40, 105, 190, 255)
                result = await asyncio.to_thread(passport_photo, output, color)
                filename = "passport_photo.jpg"
                caption = "🪪 পাসপোর্ট সাইজ ছবি তৈরি হয়েছে।"

            elif mode in CROP_RATIOS:
                result = await asyncio.to_thread(crop_photo, data, CROP_RATIOS[mode])
                filename = "cropped_photo.jpg"
                caption = "✂️ ছবি ক্রপ সম্পন্ন হয়েছে।"

            elif mode.startswith("print_"):
                size = mode.replace("print_", "")
                result = await asyncio.to_thread(laminated_print, data, size)
                filename = "laminated_print_ready.jpg"
                caption = (
                    "🖨 প্রিন্ট ও ডিজিটাল লেমিনেশন ডিজাইন সম্পন্ন!\n\n"
                    "✨ Glossy Finish\n📐 300 DPI\n📸 Print Ready"
                )

            else:
                raise ValueError("সার্ভিস পাওয়া যায়নি।")

        result.seek(0)
        await message.reply_document(
            document=result,
            filename=filename,
            caption=caption,
            read_timeout=120,
            write_timeout=120,
        )

        context.user_data.pop("mode", None)

        try:
            await status.delete()
        except Exception:
            pass

        await message.reply_text(
            "✅ কাজ সম্পন্ন হয়েছে!\nঅন্য ছবি তৈরি করতে মেনু থেকে সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD,
        )

    except Exception as error:
        logger.exception("Photo processing error")
        try:
            await status.edit_text("❌ " + readable_error(error))
        except Exception:
            pass


# ==========================================
# COMMANDS
# ==========================================

async def start(update, context):
    context.user_data.clear()

    if not await require_membership(update, context):
        return

    await update.effective_message.reply_text(
        welcome_text(update.effective_user),
        reply_markup=MAIN_KEYBOARD,
    )


async def help_command(update, context):
    if not await require_membership(update, context):
        return

    await update.effective_message.reply_text(
        "✨ SHADOW PHOTO STUDIO HELP\n\n"
        "✨ ছবি উন্নত করুন — ছবির মান বাড়ান\n"
        "🪄 ব্যাকগ্রাউন্ড — রং পরিবর্তন / স্বচ্ছ PNG\n"
        "🪪 পাসপোর্ট ছবি — 35×45 mm অনুপাত\n"
        "🖨 প্রিন্ট ও লেমিনেশন — Glossy Photo Layout\n"
        "✂️ ছবি ক্রপ — বিভিন্ন অনুপাত\n\n"
        "প্রথমে সার্ভিস নির্বাচন করুন, তারপর ছবি পাঠান।",
        reply_markup=MAIN_KEYBOARD,
    )


async def cancel(update, context):
    context.user_data.clear()

    await update.effective_message.reply_text(
        "❌ কাজ বাতিল করা হয়েছে।",
        reply_markup=MAIN_KEYBOARD,
    )


# ==========================================
# CALLBACKS
# ==========================================

async def verify_callback(update, context):
    query = update.callback_query
    await query.answer()

    if await is_joined(context.bot, query.from_user.id):
        await query.edit_message_text("✅ চ্যানেল যাচাই সফল হয়েছে।")
        await context.bot.send_message(
            chat_id=query.from_user.id,
            text=welcome_text(query.from_user),
            reply_markup=MAIN_KEYBOARD,
        )
    else:
        await query.answer("❌ আগে চ্যানেলে যোগ দিন।", show_alert=True)


async def service_callback(update, context):
    query = update.callback_query
    await query.answer()

    if not await is_joined(context.bot, query.from_user.id):
        await query.edit_message_text(
            "🔒 প্রথমে আমাদের চ্যানেলে যোগ দিন।",
            reply_markup=VERIFY_KEYBOARD,
        )
        return

    context.user_data["mode"] = query.data

    await query.edit_message_text(
        "✅ সার্ভিস নির্বাচন করা হয়েছে।\n\nএখন আপনার ছবিটি পাঠান।"
    )


# ==========================================
# HANDLERS
# ==========================================

async def menu_handler(update, context):
    text = (update.effective_message.text or "").strip()

    if not await require_membership(update, context):
        return

    reply = update.effective_message.reply_text

    if text == "✨ ছবি উন্নত করুন":
        context.user_data["mode"] = "enhance"
        await reply("✨ যে ছবিটি উন্নত করতে চান সেটি পাঠান।")

    elif text == "🪄 ব্যাকগ্রাউন্ড পরিবর্তন":
        context.user_data.pop("mode", None)
        await reply("ব্যাকগ্রাউন্ডের রং নির্বাচন করুন:", reply_markup=BACKGROUND_KEYBOARD)

    elif text == "🪪 পাসপোর্ট ছবি":
        context.user_data.pop("mode", None)
        await reply("ব্যাকগ্রাউন্ড নির্বাচন করুন:", reply_markup=PASSPORT_KEYBOARD)

    elif text == "🖨 প্রিন্ট ও লেমিনেশন":
        context.user_data.pop("mode", None)
        await reply(
            "প্রিন্ট সাইজ নির্বাচন করুন:\n\n"
            "প্রতিটি সাইজে ডিজিটাল Glossy Lamination Effect থাকবে।",
            reply_markup=PRINT_KEYBOARD,
        )

    elif text == "✂️ ছবি ক্রপ":
        context.user_data.pop("mode", None)
        await reply("ছবির অনুপাত নির্বাচন করুন:", reply_markup=CROP_KEYBOARD)

    elif text == "ℹ️ সাহায্য":
        await help_command(update, context)

    elif text == "❌ বাতিল":
        await cancel(update, context)

    else:
        await reply("মেনু থেকে একটি সার্ভিস নির্বাচন করুন।", reply_markup=MAIN_KEYBOARD)


async def photo_handler(update, context):
    if not await require_membership(update, context):
        return

    await process_photo(update, context)


async def error_handler(update, context):
    logger.error("Telegram error", exc_info=context.error)


async def post_init(application):
    await application.bot.set_my_commands([
        ("start", "বট চালু করুন"),
        ("help", "সাহায্য"),
        ("cancel", "কাজ বাতিল করুন"),
    ])
    logger.info("Bot commands configured")


# ==========================================
# RUN BOT
# ==========================================

async def run_bot():
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .concurrent_updates(True)      # একজনের কাজ আটকে থাকলে অন্যদের বট থামবে না
        .connect_timeout(20)
        .read_timeout(30)
        .write_timeout(30)
        .pool_timeout(30)
        .get_updates_read_timeout(30)
        .build()
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("cancel", cancel))

    application.add_handler(CallbackQueryHandler(verify_callback, pattern="^verify$"))
    application.add_handler(CallbackQueryHandler(service_callback, pattern=SERVICE_PATTERN))

    application.add_handler(
        MessageHandler(filters.PHOTO | filters.Document.IMAGE, photo_handler)
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, menu_handler)
    )

    application.add_error_handler(error_handler)

    async with application:
        await post_init(application)

        await application.updater.start_polling(drop_pending_updates=True)
        await application.start()

        logger.info("SHADOW PHOTO STUDIO IS ONLINE")

        try:
            await asyncio.Event().wait()
        finally:
            await application.updater.stop()
            await application.stop()


def main():
    if not BOT_TOKEN:
        raise RuntimeError("Render Environment Variables-এ BOT_TOKEN সেট করুন।")

    threading.Thread(target=run_web, daemon=True, name="Flask-Web").start()
    threading.Thread(target=keep_alive, daemon=True, name="Keep-Alive").start()

    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
