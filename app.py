import os
import io
import asyncio
import logging
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
from PIL import Image, ImageEnhance, ImageFilter, ImageOps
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
# SHADOW PHOTO STUDIO
# ==========================================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
CUTOUT_API_KEY = os.getenv("CUTOUT_API_KEY", "").strip()

CHANNEL_USERNAME = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"

TIMEZONE = ZoneInfo("Asia/Dhaka")
CUTOUT_URL = "https://api.cutoutlabs.com/v1.0/removebg"

MAX_FILE_SIZE = 15 * 1024 * 1024

logging.basicConfig(
    format="%(asctime)s - %(levelname)s - %(message)s",
    level=logging.INFO
)

logger = logging.getLogger("SHADOW_STUDIO")

app = Flask(__name__)


# ==========================================
# FLASK SERVER
# ==========================================

@app.route("/")
def home():
    return "SHADOW PHOTO STUDIO IS RUNNING"


@app.route("/health")
def health():
    return jsonify({
        "status": "ok",
        "service": "SHADOW PHOTO STUDIO"
    })


def run_web():
    app.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000")),
        debug=False,
        use_reloader=False
    )


# ==========================================
# BANGLA KEYBOARDS
# ==========================================

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [
            KeyboardButton("✨ ছবি উন্নত করুন"),
            KeyboardButton("🪄 ব্যাকগ্রাউন্ড পরিবর্তন")
        ],
        [
            KeyboardButton("🪪 পাসপোর্ট ছবি"),
            KeyboardButton("🖨 ছবি প্রিন্ট")
        ],
        [
            KeyboardButton("✂️ ছবি ক্রপ"),
            KeyboardButton("ℹ️ সাহায্য")
        ],
        [
            KeyboardButton("❌ বাতিল")
        ]
    ],
    resize_keyboard=True,
    input_field_placeholder="একটি সার্ভিস নির্বাচন করুন..."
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

PASSPORT_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton(
            "⚪ সাদা ব্যাকগ্রাউন্ড",
            callback_data="pass_white"
        )
    ],
    [
        InlineKeyboardButton(
            "🔵 নীল ব্যাকগ্রাউন্ড",
            callback_data="pass_blue"
        )
    ]
])

BACKGROUND_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton(
            "⚪ সাদা",
            callback_data="bg_white"
        ),
        InlineKeyboardButton(
            "🔵 নীল",
            callback_data="bg_blue"
        )
    ],
    [
        InlineKeyboardButton(
            "🟢 সবুজ",
            callback_data="bg_green"
        ),
        InlineKeyboardButton(
            "⚫ কালো",
            callback_data="bg_black"
        )
    ],
    [
        InlineKeyboardButton(
            "🪄 স্বচ্ছ PNG",
            callback_data="bg_transparent"
        )
    ]
])

CROP_KEYBOARD = InlineKeyboardMarkup([
    [
        InlineKeyboardButton(
            "১:১ স্কয়ার",
            callback_data="crop_square"
        ),
        InlineKeyboardButton(
            "৪:৫ পোর্ট্রেট",
            callback_data="crop_45"
        )
    ],
    [
        InlineKeyboardButton(
            "৩:৪ পোর্ট্রেট",
            callback_data="crop_34"
        ),
        InlineKeyboardButton(
            "১৬:৯ ল্যান্ডস্কেপ",
            callback_data="crop_169"
        )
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
            "৪ × ৬ ইঞ্চি",
            callback_data="print_4x6"
        ),
        InlineKeyboardButton(
            "৫ × ৭ ইঞ্চি",
            callback_data="print_5x7"
        )
    ],
    [
        InlineKeyboardButton(
            "A4 পেপার",
            callback_data="print_a4"
        )
    ]
])


# ==========================================
# BASIC HELPERS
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
        f"🔗 ইউজারনেম: @{user.username or 'নেই'}\n"
        f"🕒 বর্তমান সময়: {current_time()}\n\n"
        "📸 আপনার পছন্দের সার্ভিস নির্বাচন করুন।"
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
        logger.exception("Membership check failed")
        return False


async def require_membership(update, context):
    user = update.effective_user

    if await is_joined(context.bot, user.id):
        return True

    await update.effective_message.reply_text(
        "🔒 প্রথমে আমাদের Telegram Channel-এ যোগ দিন।\n\n"
        "যোগ দেওয়ার পর যাচাই বাটনে চাপ দিন।",
        reply_markup=VERIFY_KEYBOARD
    )

    return False


# ==========================================
# IMAGE HELPERS
# ==========================================

def open_image(image_bytes):
    image = Image.open(
        io.BytesIO(image_bytes)
    )

    image = ImageOps.exif_transpose(image)
    image.load()

    if image.width < 1 or image.height < 1:
        raise ValueError("ছবিটি সঠিক নয়।")

    if image.width * image.height > 40000000:
        raise ValueError("ছবির রেজোলিউশন অনেক বেশি।")

    return image


def save_jpeg(image, quality=95, dpi=300):
    output = io.BytesIO()

    image.convert("RGB").save(
        output,
        format="JPEG",
        quality=quality,
        optimize=True,
        dpi=(dpi, dpi)
    )

    output.seek(0)
    return output


def save_png(image):
    output = io.BytesIO()

    image.save(
        output,
        format="PNG",
        optimize=True
    )

    output.seek(0)
    return output


# ==========================================
# PHOTO ENHANCER
# ==========================================

def enhance_photo(image_bytes):
    image = open_image(image_bytes).convert("RGB")

    width, height = image.size

    # Upscaling small images
    if max(width, height) < 2400:
        scale = min(
            2,
            2400 / max(width, height)
        )

        image = image.resize(
            (
                int(width * scale),
                int(height * scale)
            ),
            Image.Resampling.LANCZOS
        )

    image = ImageEnhance.Contrast(image).enhance(1.07)
    image = ImageEnhance.Color(image).enhance(1.04)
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
# BACKGROUND REMOVAL API
# ==========================================

def remove_background(image_bytes):
    if not CUTOUT_API_KEY:
        raise RuntimeError("API_KEY_MISSING")

    response = requests.post(
        CUTOUT_URL,
        headers={
            "X-Api-Key": CUTOUT_API_KEY
        },
        files={
            "image_file": (
                "photo.jpg",
                image_bytes,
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

    response.raise_for_status()

    if not response.content.startswith(b"\x89PNG"):
        raise RuntimeError("INVALID_API_IMAGE")

    return response.content


# ==========================================
# CHANGE BACKGROUND
# ==========================================

def change_background(image_bytes, color):
    image = open_image(image_bytes).convert("RGBA")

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

def make_passport(image_bytes, color):
    image = open_image(image_bytes).convert("RGBA")

    target_ratio = 35 / 45

    width, height = image.size

    if width / height > target_ratio:
        new_width = int(height * target_ratio)
        left = (width - new_width) // 2

        image = image.crop((
            left,
            0,
            left + new_width,
            height
        ))

    else:
        new_height = int(width / target_ratio)
        top = (height - new_height) // 2

        image = image.crop((
            0,
            top,
            width,
            top + new_height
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
# IMAGE CROP
# ==========================================

def crop_image(image_bytes, ratio):
    image = open_image(image_bytes)

    if ratio is None:
        return save_jpeg(image)

    width, height = image.size
    current_ratio = width / height

    if current_ratio > ratio:
        new_width = int(height * ratio)
        left = (width - new_width) // 2

        image = image.crop((
            left,
            0,
            left + new_width,
            height
        ))

    else:
        new_height = int(width / ratio)
        top = (height - new_height) // 2

        image = image.crop((
            0,
            top,
            width,
            top + new_height
        ))

    return save_jpeg(image, 96)


# ==========================================
# PRINT STUDIO
# ==========================================

def make_print(image_bytes, size):
    image = open_image(image_bytes).convert("RGB")

    sizes = {
        "4x6": (1200, 1800),
        "5x7": (1500, 2100),
        "a4": (2480, 3508)
    }

    if size not in sizes:
        raise ValueError("প্রিন্ট সাইজ পাওয়া যায়নি।")

    target = sizes[size]

    image.thumbnail(
        target,
        Image.Resampling.LANCZOS
    )

    canvas = Image.new(
        "RGB",
        target,
        (255, 255, 255)
    )

    x = (target[0] - image.width) // 2
    y = (target[1] - image.height) // 2

    canvas.paste(image, (x, y))

    return save_jpeg(canvas, 96, 300)


# ==========================================
# DOWNLOAD TELEGRAM IMAGE
# ==========================================

async def get_image_bytes(update, context):
    message = update.effective_message

    if message.photo:
        photo = message.photo[-1]

        file_id = photo.file_id
        file_size = photo.file_size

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
        raise ValueError("ছবির সাইজ ১৫ MB-এর বেশি।")

    telegram_file = await context.bot.get_file(file_id)

    data = bytes(
        await telegram_file.download_as_bytearray()
    )

    open_image(data)

    return data


# ==========================================
# SEND IMAGE
# ==========================================

async def send_result(message, result, filename, caption):
    result.seek(0)

    await message.reply_document(
        document=result,
        filename=filename,
        caption=caption
    )


# ==========================================
# ERROR TRANSLATION
# ==========================================

def translate_error(error):
    errors = {
        "API_KEY_MISSING":
            "Background API Key সেট করা নেই। Render Environment Variables দেখুন।",

        "API_KEY_INVALID":
            "Background API Key ভুল অথবা নিষ্ক্রিয়।",

        "API_QUOTA":
            "Background API-এর ফ্রি কোটা শেষ হয়েছে।",

        "API_LIMIT":
            "API ব্যবহারের সীমা শেষ হয়েছে। পরে চেষ্টা করুন।",

        "INVALID_API_IMAGE":
            "API থেকে সঠিক ছবি পাওয়া যায়নি।"
    }

    return errors.get(
        error,
        "ছবি প্রসেস করা যায়নি। অন্য ছবি দিয়ে চেষ্টা করুন।"
    )


# ==========================================
# PHOTO PROCESSOR
# ==========================================

async def process_photo(update, context):
    message = update.effective_message
    mode = context.user_data.get("mode")

    if not mode:
        await message.reply_text(
            "আগে একটি সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD
        )
        return

    status = await message.reply_text(
        "⏳ আপনার ছবি প্রসেস হচ্ছে...\n"
        "অনুগ্রহ করে অপেক্ষা করুন।"
    )

    try:
        image_bytes = await get_image_bytes(
            update,
            context
        )

        if mode == "enhance":

            result = await asyncio.to_thread(
                enhance_photo,
                image_bytes
            )

            filename = "enhanced_photo.jpg"
            caption = "✨ ছবি উন্নত করা সম্পন্ন হয়েছে।"

        elif mode == "background":

            result_bytes = await asyncio.to_thread(
                remove_background,
                image_bytes
            )

            result = io.BytesIO(result_bytes)

            filename = "background_removed.png"
            caption = "🪄 ব্যাকগ্রাউন্ড সরানো সম্পন্ন হয়েছে।"

        elif mode.startswith("bg_"):

            result_bytes = await asyncio.to_thread(
                remove_background,
                image_bytes
            )

            if mode == "bg_transparent":

                result = io.BytesIO(result_bytes)
                filename = "transparent_background.png"

            else:

                colors = {
                    "bg_white": (255, 255, 255, 255),
                    "bg_blue": (40, 105, 190, 255),
                    "bg_green": (0, 150, 80, 255),
                    "bg_black": (0, 0, 0, 255)
                }

                result = await asyncio.to_thread(
                    change_background,
                    result_bytes,
                    colors[mode]
                )

                filename = "new_background.jpg"

            caption = "🪄 নতুন ব্যাকগ্রাউন্ড তৈরি হয়েছে।"

        elif mode.startswith("passport_"):

            result_bytes = await asyncio.to_thread(
                remove_background,
                image_bytes
            )

            color = (
                (255, 255, 255, 255)
                if mode == "passport_white"
                else (40, 105, 190, 255)
            )

            result = await asyncio.to_thread(
                make_passport,
                result_bytes,
                color
            )

            filename = "passport_photo.jpg"

            caption = (
                "🪪 পোর্ট্রেট ছবি প্রস্তুত হয়েছে।\n"
                "সাইজ: 413 × 531 px"
            )

        elif mode.startswith("crop_"):

            ratios = {
                "crop_square": 1,
                "crop_45": 4 / 5,
                "crop_34": 3 / 4,
                "crop_169": 16 / 9,
                "crop_original": None
            }

            result = await asyncio.to_thread(
                crop_image,
                image_bytes,
                ratios[mode]
            )

            filename = "cropped_photo.jpg"
            caption = "✂️ ছবি ক্রপ সম্পন্ন হয়েছে।"

        elif mode.startswith("print_"):

            size = mode.replace("print_", "")

            result = await asyncio.to_thread(
                make_print,
                image_bytes,
                size
            )

            filename = "print_ready_photo.jpg"

            caption = (
                "🖨 প্রিন্টের জন্য ছবি প্রস্তুত।\n"
                "রেজোলিউশন: 300 DPI"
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
            "✅ কাজ সম্পন্ন হয়েছে!\n\n"
            "অন্য ছবি প্রসেস করতে মেনু থেকে সার্ভিস নির্বাচন করুন।",
            reply_markup=MAIN_KEYBOARD
        )

    except Exception as exc:

        logger.exception("Image processing failed")

        user_error = translate_error(str(exc))

        try:
            await status.edit_text(
                "❌ " + user_error
            )
        except Exception:
            pass


# ==========================================
# START COMMAND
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
# HELP COMMAND
# ==========================================

async def help_command(update, context):
    if not await require_membership(update, context):
        return

    await update.effective_message.reply_text(
        "ℹ️ SHADOW PHOTO STUDIO\n\n"

        "✨ ছবি উন্নত করুন\n"
        "ছবির রং, কনট্রাস্ট ও শার্পনেস উন্নত করুন।\n\n"

        "🪄 ব্যাকগ্রাউন্ড পরিবর্তন\n"
        "ছবির ব্যাকগ্রাউন্ড সরিয়ে নতুন রং দিন।\n\n"

        "🪪 পাসপোর্ট ছবি\n"
        "সাদা অথবা নীল ব্যাকগ্রাউন্ড।\n\n"

        "🖨 ছবি প্রিন্ট\n"
        "A4, 4×6 ও 5×7 সাইজ।\n\n"

        "✂️ ছবি ক্রপ\n"
        "বিভিন্ন অনুপাতে ছবি ক্রপ করুন।\n\n"

        "প্রথমে সার্ভিস নির্বাচন করুন, তারপর ছবি পাঠান।",

        reply_markup=MAIN_KEYBOARD
    )


# ==========================================
# CANCEL
# ==========================================

async def cancel(update, context):
    context.user_data.clear()

    await update.effective_message.reply_text(
        "❌ বর্তমান কাজ বাতিল করা হয়েছে।",
        reply_markup=MAIN_KEYBOARD
    )


# ==========================================
# VERIFY CALLBACK
# ==========================================

async def verify_callback(update, context):
    query = update.callback_query

    await query.answer()

    if await is_joined(
        context.bot,
        query.from_user.id
    ):

        await query.edit_message_text(
            "✅ চ্যানেল যাচাই সফল হয়েছে!"
        )

        await context.bot.send_message(
            chat_id=query.from_user.id,
            text=welcome_text(query.from_user),
            reply_markup=MAIN_KEYBOARD
        )

    else:

        await query.edit_message_text(
            "❌ আপনি এখনো চ্যানেলে যোগ দেননি।",
            reply_markup=VERIFY_KEYBOARD
        )


# ==========================================
# SERVICE CALLBACK
# ==========================================

async def service_callback(update, context):
    query = update.callback_query

    await query.answer()

    data = query.data

    allowed = (
        data.startswith("pass_")
        or data.startswith("crop_")
        or data.startswith("print_")
        or data.startswith("bg_")
    )

    if not allowed:
        return

    context.user_data["mode"] = data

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
            "✨ ছবি উন্নত করার জন্য ছবিটি পাঠান।"
        )

    elif text == "🪄 ব্যাকগ্রাউন্ড পরিবর্তন":

        await update.effective_message.reply_text(
            "🪄 ব্যাকগ্রাউন্ডের রং নির্বাচন করুন:",
            reply_markup=BACKGROUND_KEYBOARD
        )

    elif text == "🪪 পাসপোর্ট ছবি":

        await update.effective_message.reply_text(
            "🪪 ব্যাকগ্রাউন্ড নির্বাচন করুন:",
            reply_markup=PASSPORT_KEYBOARD
        )

    elif text == "🖨 ছবি প্রিন্ট":

        await update.effective_message.reply_text(
            "🖨 প্রিন্ট সাইজ নির্বাচন করুন:",
            reply_markup=PRINT_KEYBOARD
        )

    elif text == "✂️ ছবি ক্রপ":

        await update.effective_message.reply_text(
            "✂️ ছবির অনুপাত নির্বাচন করুন:",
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

    commands = [
        ("start", "বট চালু করুন"),
        ("help", "সাহায্য"),
        ("cancel", "কাজ বাতিল করুন")
    ]

    await application.bot.set_my_commands(
        commands
    )

    logger.info("Bot initialized successfully")


# ==========================================
# PYTHON 3.14 SAFE MAIN
# ==========================================

async def run_bot():

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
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
            pattern="^(pass_white|pass_blue|bg_white|bg_blue|bg_green|bg_black|bg_transparent|crop_square|crop_45|crop_34|crop_169|crop_original|print_4x6|print_5x7|print_a4)$"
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

    application.add_error_handler(
        error_handler
    )

    async with application:

        # Initialize commands
        await post_init(application)

        await application.start()

        if application.updater:
            await application.updater.start_polling(
                drop_pending_updates=True
            )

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
            "BOT_TOKEN Render Environment Variables-এ সেট করুন।"
        )

    threading.Thread(
        target=run_web,
        daemon=True,
        name="Flask-Web"
    ).start()

    asyncio.run(run_bot())


if __name__ == "__main__":
    main()
