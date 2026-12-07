import os
import io
import asyncio
import logging
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from PIL import (
    Image, ImageEnhance, ImageFilter, ImageOps,
    ImageDraw
)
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

CHANNEL_USERNAME = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"

TIMEZONE = ZoneInfo("Asia/Dhaka")
MAX_FILE_SIZE = 12 * 1024 * 1024
CUTOUT_URL = "https://api.cutoutlabs.com/v1.0/removebg"

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger("SHADOW_STUDIO")

web = Flask(__name__)


# ==========================================
# WEB SERVER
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
        use_reloader=False
    )


# ==========================================
# MAIN MENU
# ==========================================

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [
            KeyboardButton("✨ ছবি উন্নত করুন"),
            KeyboardButton("🪄 ব্যাকগ্রাউন্ড পরিবর্তন")
        ],
        [
            KeyboardButton("🪪 পাসপোর্ট ছবি"),
            KeyboardButton("🖨 প্রিন্ট ও লেমিনেশন")
        ],
        [
            KeyboardButton("✂️ ছবি ক্রপ"),
            KeyboardButton("ℹ️ সাহায্য")
        ],
        [
            KeyboardButton("❌ বাতিল")
        ]
    ],
    resize_keyboard=True
)

VERIFY_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton(
            "📢 চ্যানেলে যোগ দিন",
            url=CHANNEL_URL
        )
    ],
    [
        InlineKeyboardButton(
            "✅ যাচাই করুন",
            callback_data="verify"
        )
    ]
])

BACKGROUND_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("⚪ সাদা", callback_data="bg_white"),
        InlineKeyboardButton("🔵 নীল", callback_data="bg_blue")
    ],
    [
        InlineKeyboardButton("🟢 সবুজ", callback_data="bg_green"),
        InlineKeyboardButton("⚫ কালো", callback_data="bg_black")
    ],
    [
        InlineKeyboardButton(
            "🪄 স্বচ্ছ PNG",
            callback_data="bg_transparent"
        )
    ]
])

PASSPORT_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton(
            "⚪ সাদা ব্যাকগ্রাউন্ড",
            callback_data="passport_white"
        )
    ],
    [
        InlineKeyboardButton(
            "🔵 নীল ব্যাকগ্রাউন্ড",
            callback_data="passport_blue"
        )
    ]
])

CROP_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton("১:১ স্কয়ার", callback_data="crop_square"),
        InlineKeyboardButton("৪:৫", callback_data="crop_45")
    ],
    [
        InlineKeyboardButton("৩:৪", callback_data="crop_34"),
        InlineKeyboardButton("১৬:৯", callback_data="crop_169")
    ],
    [
        InlineKeyboardButton(
            "মূল অনুপাত",
            callback_data="crop_original"
        )
    ]
])

PRINT_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton(
            "📸 4 × 6 ইঞ্চি",
            callback_data="print_4x6"
        )
    ],
    [
        InlineKeyboardButton(
            "📸 5 × 7 ইঞ্চি",
            callback_data="print_5x7"
        )
    ],
    [
        InlineKeyboardButton(
            "📄 A4 পেপার",
            callback_data="print_a4"
        )
    ]
])


# ==========================================
# GENERAL HELPERS
# ==========================================

def current_time():
    return datetime.now(TIMEZONE).strftime(
        "%d-%m-%Y | %I:%M %p"
    )


def welcome_text(user):
    return (
        "✨ SHADOW PHOTO STUDIO ✨\n\n"
        f"👤 নাম: {user.full_name}\n"
        f"🆔 আইডি: {user.id}\n"
        f"🕒 বর্তমান সময়: {current_time()}\n\n"
        "📸 নিচের মেনু থেকে সার্ভিস নির্বাচন করুন।"
    )


async def is_joined(bot, user_id):
    try:
        member = await bot.get_chat_member(
            CHANNEL_USERNAME,
            user_id
        )

        return (
            member.status in (
                ChatMemberStatus.MEMBER,
                ChatMemberStatus.ADMINISTRATOR,
                ChatMemberStatus.OWNER
            )
            or getattr(member, "is_member", False)
        )

    except Exception:
        logger.exception("Channel membership check failed")
        return False


async def require_membership(update, context):
    if await is_joined(
        context.bot,
        update.effective_user.id
    ):
        return True

    await update.effective_message.reply_text(
        "🔒 প্রথমে আমাদের চ্যানেলে যোগ দিন।\n"
        "তারপর Verify বাটনে চাপ দিন।",
        reply_markup=VERIFY_KEYBOARD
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
        dpi=(300, 300)
    )

    output.seek(0)
    return output


def save_png(image):
    output = io.BytesIO()
    image.save(output, format="PNG", optimize=True)
    output.seek(0)
    return output


# ==========================================
# IMAGE ENHANCER
# ==========================================

def enhance_photo(data):
    image = open_image(data).convert("RGB")

    width, height = image.size

    if max(width, height) < 2400:
        scale = min(2, 2400 / max(width, height))

        image = image.resize(
            (int(width * scale), int(height * scale)),
            Image.Resampling.LANCZOS
        )

    image = ImageEnhance.Contrast(image).enhance(1.07)
    image = ImageEnhance.Color(image).enhance(1.05)
    image = ImageEnhance.Brightness(image).enhance(1.02)

    image = image.filter(
        ImageFilter.UnsharpMask(
            radius=1.5,
            percent=100,
            threshold=4
        )
    )

    return save_jpeg(image, 96)


# ==========================================
# BACKGROUND REMOVAL
# ==========================================

def remove_background(data):
    if not CUTOUT_API_KEY:
        raise RuntimeError("API_KEY_MISSING")

    image = open_image(data).convert("RGB")
    upload = save_jpeg(image, 95)

    response = requests.post(
        CUTOUT_URL,
        headers={
            "X-Api-Key": CUTOUT_API_KEY
        },
        files={
            "image_file": (
                "photo.jpg",
                upload.getvalue(),
                "image/jpeg"
            )
        },
        data={
            "size": "auto",
            "format": "png"
        },
        timeout=120
    )

    if response.status_code in (401, 403):
        raise RuntimeError("API_KEY_INVALID")

    if response.status_code == 402:
        raise RuntimeError("API_QUOTA")

    if response.status_code == 429:
        raise RuntimeError("API_LIMIT")

    if response.status_code == 503:
        raise RuntimeError("API_UNAVAILABLE")

    response.raise_for_status()

    if not response.content.startswith(b"\x89PNG"):
        raise RuntimeError("INVALID_IMAGE")

    return response.content


# ==========================================
# BACKGROUND COLOR CHANGE
# ==========================================

def change_background(data, color):
    image = open_image(data).convert("RGBA")

    background = Image.new(
        "RGBA",
        image.size,
        color
    )

    background.alpha_composite(image)

    return save_jpeg(background, 96)


# ==========================================
# PASSPORT PHOTO
# ==========================================

def passport_photo(data, color):
    image = open_image(data).convert("RGBA")

    ratio = 35 / 45
    width, height = image.size

    if width / height > ratio:
        new_width = int(height * ratio)
        left = (width - new_width) // 2

        image = image.crop((
            left, 0, left + new_width, height
        ))
    else:
        new_height = int(width / ratio)
        top = (height - new_height) // 2

        image = image.crop((
            0, top, width, top + new_height
        ))

    image = image.resize(
        (413, 531),
        Image.Resampling.LANCZOS
    )

    canvas = Image.new(
        "RGBA",
        (413, 531),
        color
    )

    canvas.alpha_composite(image)

    return save_jpeg(canvas, 96)


# ==========================================
# CROP
# ==========================================

def crop_photo(data, ratio):
    image = open_image(data)
    width, height = image.size

    if ratio is None:
        return save_jpeg(image)

    if width / height > ratio:
        new_width = int(height * ratio)
        left = (width - new_width) // 2

        image = image.crop((
            left, 0, left + new_width, height
        ))
    else:
        new_height = int(width / ratio)
        top = (height - new_height) // 2

        image = image.crop((
            0, top, width, top + new_height
        ))

    return save_jpeg(image, 96)


# ==========================================
# PRINT + DIGITAL LAMINATION
# ==========================================

def laminated_print(data, size):
    image = open_image(data).convert("RGB")

    sizes = {
        "4x6": (1200, 1800),
        "5x7": (1500, 2100),
        "a4": (2480, 3508)
    }

    if size not in sizes:
        raise ValueError("প্রিন্ট সাইজ পাওয়া যায়নি।")

    target_w, target_h = sizes[size]

    # Landscape photo gets landscape paper.
    if image.width > image.height and size != "a4":
        target_w, target_h = target_h, target_w

    # White print canvas
    canvas = Image.new(
        "RGB",
        (target_w, target_h),
        (255, 255, 255)
    )

    margin = max(35, int(min(target_w, target_h) * 0.035))

    available_w = target_w - margin * 2
    available_h = target_h - margin * 2

    image.thumbnail(
        (available_w, available_h),
        Image.Resampling.LANCZOS
    )

    x = (target_w - image.width) // 2
    y = (target_h - image.height) // 2

    # White photo card with soft border
    card = Image.new(
        "RGB",
        (image.width + 16, image.height + 16),
        (255, 255, 255)
    )

    card.paste(image, (8, 8))

    draw = ImageDraw.Draw(card)
    draw.rounded_rectangle(
        (0, 0, card.width - 1, card.height - 1),
        radius=12,
        outline=(215, 220, 228),
        width=5
    )

    # Glossy lamination effect
    overlay = Image.new(
        "RGBA",
        card.size,
        (0, 0, 0, 0)
    )

    gloss = ImageDraw.Draw(overlay)

    gloss.polygon(
        [
            (0, 0),
            (card.width, 0),
            (int(card.width * 0.65), int(card.height * 0.35)),
            (0, int(card.height * 0.15))
        ],
        fill=(255, 255, 255, 48)
    )

    gloss.line(
        [
            (0, int(card.height * 0.16)),
            (int(card.width * 0.65), 0)
        ],
        fill=(255, 255, 255, 85),
        width=max(2, card.width // 300)
    )

    card = Image.alpha_composite(
        card.convert("RGBA"),
        overlay
    ).convert("RGB")

    canvas.paste(card, (x - 8, y - 8))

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

        if (
            not document.mime_type
            or not document.mime_type.startswith("image/")
        ):
            raise ValueError("শুধু ছবি পাঠান।")

        file_id = document.file_id
        file_size = document.file_size

    else:
        raise ValueError("একটি ছবি পাঠান।")

    if file_size and file_size > MAX_FILE_SIZE:
        raise ValueError("ছবির সাইজ ১২ MB-এর বেশি।")

    telegram_file = await context.bot.get_file(file_id)

    data = bytes(
        await telegram_file.download_as_bytearray()
    )

    open_image(data)

    return data


# ==========================================
# ERROR MESSAGES
# ==========================================

def readable_error(error):
    errors = {
        "API_KEY_MISSING":
            "Background API Key সেট করা নেই।",

        "API_KEY_INVALID":
            "Background API Key ভুল অথবা নিষ্ক্রিয়।",

        "API_QUOTA":
            "Background API-এর কোটা শেষ হয়েছে।",

        "API_LIMIT":
            "API ব্যবহারের সীমা শেষ হয়েছে। পরে চেষ্টা করুন।",

        "API_UNAVAILABLE":
            "Background API এখন সাময়িকভাবে কাজ করছে না।",

        "INVALID_IMAGE":
            "API থেকে সঠিক ছবি পাওয়া যায়নি।"
    }

    return errors.get(
        str(error),
        "ছবি প্রসেস করা যায়নি। অন্য ছবি দিয়ে চেষ্টা করুন।"
    )


# ==========================================
# SEND RESULT
# ==========================================

async def send_result(message, result, filename, caption):
    result.seek(0)

    await message.reply_document(
        document=result,
        filename=filename,
        caption=caption
    )


# ==========================================
# PROCESS PHOTO
# ==========================================

async def process_photo(update, context):
    message = update.effective_message
    mode = context.user_data.get("mode")

    if not mode:
        await message.reply_text(
            "আগে মেনু থেকে একটি সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD
        )
        return

    status = await message.reply_text(
        "⏳ ছবি প্রসেস হচ্ছে... অপেক্ষা করুন।"
    )

    try:
        data = await get_image_bytes(update, context)

        if mode == "enhance":
            result = await asyncio.to_thread(
                enhance_photo, data
            )
            filename = "enhanced_photo.jpg"
            caption = "✨ ছবি উন্নত করা সম্পন্ন হয়েছে।"

        elif mode == "bg_transparent":
            output = await asyncio.to_thread(
                remove_background, data
            )
            result = io.BytesIO(output)
            filename = "transparent_photo.png"
            caption = "🪄 ব্যাকগ্রাউন্ড সরানো হয়েছে।"

        elif mode.startswith("bg_"):
            output = await asyncio.to_thread(
                remove_background, data
            )

            colors = {
                "bg_white": (255, 255, 255, 255),
                "bg_blue": (40, 105, 190, 255),
                "bg_green": (0, 150, 80, 255),
                "bg_black": (0, 0, 0, 255)
            }

            result = await asyncio.to_thread(
                change_background,
                output,
                colors[mode]
            )

            filename = "background_changed.jpg"
            caption = "🪄 ব্যাকগ্রাউন্ড পরিবর্তন সম্পন্ন।"

        elif mode.startswith("passport_"):
            output = await asyncio.to_thread(
                remove_background, data
            )

            color = (
                (255, 255, 255, 255)
                if mode == "passport_white"
                else (40, 105, 190, 255)
            )

            result = await asyncio.to_thread(
                passport_photo,
                output,
                color
            )

            filename = "passport_photo.jpg"
            caption = "🪪 পোর্ট্রেট ছবি তৈরি হয়েছে।"

        elif mode.startswith("crop_"):
            ratios = {
                "crop_square": 1,
                "crop_45": 4 / 5,
                "crop_34": 3 / 4,
                "crop_169": 16 / 9,
                "crop_original": None
            }

            result = await asyncio.to_thread(
                crop_photo,
                data,
                ratios[mode]
            )

            filename = "cropped_photo.jpg"
            caption = "✂️ ছবি ক্রপ সম্পন্ন হয়েছে।"

        elif mode.startswith("print_"):
            size = mode.replace("print_", "")

            result = await asyncio.to_thread(
                laminated_print,
                data,
                size
            )

            filename = "laminated_print_ready.jpg"
            caption = (
                "🖨 প্রিন্ট ও ডিজিটাল লেমিনেশন ডিজাইন সম্পন্ন!\n\n"
                "✨ Glossy Finish\n"
                "📐 300 DPI\n"
                "📸 Print Ready"
            )

        else:
            raise ValueError("সার্ভিস পাওয়া যায়নি।")

        await send_result(
            message,
            result,
            filename,
            caption
        )

        context.user_data.pop("mode", None)

        await status.delete()

        await message.reply_text(
            "✅ কাজ সম্পন্ন হয়েছে!\n"
            "অন্য ছবি তৈরি করতে মেনু থেকে সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD
        )

    except Exception as error:
        logger.exception("Photo processing error")

        try:
            await status.edit_text(
                "❌ " + readable_error(error)
            )
        except Exception:
            pass


# ==========================================
# START
# ==========================================

async def start(update, context):
    context.user_data.clear()

    if not await require_membership(update, context):
        return

    await update.effective_message.reply_text(
        welcome_text(update.effective_user),
        reply_markup=MAIN_KEYBOARD
    )


# ==========================================
# HELP
# ==========================================

async def help_command(update, context):
    if not await require_membership(update, context):
        return

    await update.effective_message.reply_text(
        "✨ SHADOW PHOTO STUDIO HELP\n\n"
        "✨ ছবি উন্নত করুন — ছবি Enhance\n"
        "🪄 ব্যাকগ্রাউন্ড — রং পরিবর্তন\n"
        "🪪 পাসপোর্ট ছবি — সাধারণ পোর্ট্রেট সাইজ\n"
        "🖨 প্রিন্ট ও লেমিনেশন — Glossy Photo Layout\n"
        "✂️ ছবি ক্রপ — বিভিন্ন অনুপাত\n\n"
        "প্রথমে সার্ভিস নির্বাচন করুন, তারপর ছবি পাঠান।",
        reply_markup=MAIN_KEYBOARD
    )


# ==========================================
# CANCEL
# ==========================================

async def cancel(update, context):
    context.user_data.clear()

    await update.effective_message.reply_text(
        "❌ কাজ বাতিল করা হয়েছে।",
        reply_markup=MAIN_KEYBOARD
    )


# ==========================================
# VERIFY
# ==========================================

async def verify_callback(update, context):
    query = update.callback_query
    await query.answer()

    if await is_joined(context.bot, query.from_user.id):
        await query.edit_message_text(
            "✅ চ্যানেল যাচাই সফল হয়েছে।"
        )

        await context.bot.send_message(
            chat_id=query.from_user.id,
            text=welcome_text(query.from_user),
            reply_markup=MAIN_KEYBOARD
        )
    else:
        await query.edit_message_text(
            "❌ আগে চ্যানেলে যোগ দিন।",
            reply_markup=VERIFY_KEYBOARD
        )


# ==========================================
# SERVICE BUTTONS
# ==========================================

async def service_callback(update, context):
    query = update.callback_query
    await query.answer()

    context.user_data["mode"] = query.data

    await query.edit_message_text(
        "✅ সার্ভিস নির্বাচন করা হয়েছে।\n\n"
        "এখন আপনার ছবিটি পাঠান।"
    )


# ==========================================
# MENU HANDLER
# ==========================================

async def menu_handler(update, context):
    text = update.effective_message.text.strip()

    if not await require_membership(update, context):
        return

    context.user_data.pop("mode", None)

    if text == "✨ ছবি উন্নত করুন":
        context.user_data["mode"] = "enhance"

        await update.effective_message.reply_text(
            "✨ যে ছবিটি উন্নত করতে চান সেটি পাঠান।"
        )

    elif text == "🪄 ব্যাকগ্রাউন্ড পরিবর্তন":
        await update.effective_message.reply_text(
            "ব্যাকগ্রাউন্ডের রং নির্বাচন করুন:",
            reply_markup=BACKGROUND_KEYBOARD
        )

    elif text == "🪪 পাসপোর্ট ছবি":
        await update.effective_message.reply_text(
            "ব্যাকগ্রাউন্ড নির্বাচন করুন:",
            reply_markup=PASSPORT_KEYBOARD
        )

    elif text == "🖨 প্রিন্ট ও লেমিনেশন":
        await update.effective_message.reply_text(
            "প্রিন্ট সাইজ নির্বাচন করুন:\n\n"
            "প্রতিটি সাইজে ডিজিটাল Glossy Lamination Effect থাকবে।",
            reply_markup=PRINT_KEYBOARD
        )

    elif text == "✂️ ছবি ক্রপ":
        await update.effective_message.reply_text(
            "ছবির অনুপাত নির্বাচন করুন:",
            reply_markup=CROP_KEYBOARD
        )

    elif text == "ℹ️ সাহায্য":
        await help_command(update, context)

    elif text == "❌ বাতিল":
        await cancel(update, context)

    else:
        await update.effective_message.reply_text(
            "মেনু থেকে একটি সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD
        )


# ==========================================
# PHOTO HANDLER
# ==========================================

async def photo_handler(update, context):
    if not await require_membership(update, context):
        return

    await process_photo(update, context)


# ==========================================
# TEXT HANDLER
# ==========================================

async def text_handler(update, context):
    await menu_handler(update, context)


# ==========================================
# ERROR HANDLER
# ==========================================

async def error_handler(update, context):
    logger.error(
        "Telegram error",
        exc_info=context.error
    )


# ==========================================
# BOT COMMANDS
# ==========================================

async def post_init(application):
    await application.bot.set_my_commands([
        ("start", "বট চালু করুন"),
        ("help", "সাহায্য"),
        ("cancel", "কাজ বাতিল করুন")
    ])

    logger.info("Bot commands configured")


# ==========================================
# PYTHON 3.14 SAFE EVENT LOOP
# ==========================================

async def run_bot():
    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .build()
    )

    application.add_handler(
        CommandHandler("start", start)
    )

    application.add_handler(
        CommandHandler("help", help_command)
    )

    application.add_handler(
        CommandHandler("cancel", cancel)
    )

    application.add_handler(
        CallbackQueryHandler(
            verify_callback,
            pattern="^verify$"
        )
    )

    application.add_handler(
        CallbackQueryHandler(
            service_callback,
            pattern="^(bg_white|bg_blue|bg_green|bg_black|bg_transparent|passport_white|passport_blue|crop_square|crop_45|crop_34|crop_169|crop_original|print_4x6|print_5x7|print_a4)$"
        )
    )

    application.add_handler(
        MessageHandler(
            filters.PHOTO | filters.Document.IMAGE,
            photo_handler
        )
    )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            text_handler
        )
    )

    application.add_error_handler(error_handler)

    async with application:
        await post_init(application)

        if application.updater:
            await application.updater.start_polling(
                drop_pending_updates=True
            )

        await application.start()

        logger.info("SHADOW PHOTO STUDIO IS ONLINE")

        try:
            await asyncio.Event().wait()

        finally:
            if application.updater:
                await application.updater.stop()

            await application.stop()


# ==========================================
# MAIN
# ==========================================

def main():
    if not BOT_TOKEN:
        raise RuntimeError(
            "Render Environment Variables-এ BOT_TOKEN সেট করুন।"
        )

    threading.Thread(
        target=run_web,
        daemon=True,
        name="Flask-Web"
    ).start()

    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
