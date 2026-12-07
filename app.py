import os
import io
import asyncio
import logging
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import fal_client
from PIL import Image, ImageOps, ImageDraw
from flask import Flask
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
FAL_KEY = os.getenv("FAL_KEY", "").strip()
ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()
ADMIN_USERNAME = os.getenv("ADMIN_USERNAME", "@YOUR_ADMIN_USERNAME").strip()

CHANNEL_USERNAME = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"
TIMEZONE = ZoneInfo("Asia/Dhaka")

logging.basicConfig(
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s",
    level=logging.INFO,
)
logger = logging.getLogger(__name__)

app = Flask(__name__)


@app.route("/")
def home():
    return "SHADOW PHOTO STUDIO is running."


@app.route("/health")
def health():
    return {"status": "ok", "service": "SHADOW PHOTO STUDIO"}


def run_web():
    port = int(os.getenv("PORT", "10000"))
    app.run(host="0.0.0.0", port=port, use_reloader=False)


# ==========================================
# KEYBOARDS
# ==========================================

MAIN_KEYBOARD = ReplyKeyboardMarkup(
    [
        [KeyboardButton("✨ Photo Enhancer"), KeyboardButton("🪄 Background Remover")],
        [KeyboardButton("🪪 Passport Photo"), KeyboardButton("🖨 AI Print Studio")],
        [KeyboardButton("📩 Report a Problem"), KeyboardButton("ℹ️ Help")],
    ],
    resize_keyboard=True,
    input_field_placeholder="Choose a photo service...",
)

VERIFY_KEYBOARD = InlineKeyboardMarkup(
    [
        [InlineKeyboardButton("📢 Join Channel", url=CHANNEL_URL)],
        [InlineKeyboardButton("✅ Verify Membership", callback_data="verify_join")],
    ]
)

PASSPORT_KEYBOARD = InlineKeyboardMarkup(
    [
        [
            InlineKeyboardButton("🔵 Blue Background", callback_data="passport_blue"),
            InlineKeyboardButton("⚪ White Background", callback_data="passport_white"),
        ],
        [InlineKeyboardButton("❌ Cancel", callback_data="cancel")],
    ]
)


# ==========================================
# HELPERS
# ==========================================

def current_time():
    return datetime.now(TIMEZONE).strftime("%d %B %Y | %I:%M:%S %p")


def display_name(user):
    return user.full_name or "User"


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
    except Exception as exc:
        logger.warning("Channel membership check failed: %s", exc)
        return False


async def send_welcome(update, context):
    user = update.effective_user
    message = (
        "✨ *WELCOME TO SHADOW PHOTO STUDIO* ✨\n\n"
        f"👤 *Name:* {display_name(user)}\n"
        f"🆔 *Chat ID:* `{user.id}`\n"
        f"🔗 *Username:* @{user.username if user.username else 'Not set'}\n"
        f"🕒 *Current Time:* {current_time()}\n\n"
        "Choose a service from the menu below."
    )
    await update.effective_message.reply_text(
        message,
        parse_mode="Markdown",
        reply_markup=MAIN_KEYBOARD,
    )


async def require_membership(update, context):
    user = update.effective_user
    if await is_joined(context.bot, user.id):
        return True

    await update.effective_message.reply_text(
        "🔒 *CHANNEL VERIFICATION REQUIRED*\n\n"
        "Please join our official channel, then press Verify Membership.",
        parse_mode="Markdown",
        reply_markup=VERIFY_KEYBOARD,
    )
    return False


def get_fal_image_url(result):
    if not isinstance(result, dict):
        raise ValueError("The image service returned an unexpected response.")

    image_data = result.get("image")
    if isinstance(image_data, dict) and image_data.get("url"):
        return image_data["url"]

    images = result.get("images")
    if isinstance(images, list) and images:
        if isinstance(images[0], dict) and images[0].get("url"):
            return images[0]["url"]

    raise ValueError("No output image was returned by the image service.")


def upload_and_process(file_path, model, arguments):
    if not FAL_KEY:
        raise RuntimeError("FAL_KEY is missing in Render Environment Variables.")

    os.environ["FAL_KEY"] = FAL_KEY
    image_url = fal_client.upload_file(file_path)
    payload = {"image_url": image_url}
    payload.update(arguments or {})
    result = fal_client.subscribe(model, arguments=payload)
    output_url = get_fal_image_url(result)

    response = requests.get(output_url, timeout=90)
    response.raise_for_status()
    return response.content


def make_passport_photo(image_bytes, background):
    source = Image.open(io.BytesIO(image_bytes)).convert("RGBA")

    # Fit the subject into a passport-photo canvas without stretching.
    source.thumbnail((413, 531), Image.Resampling.LANCZOS)

    canvas = Image.new("RGBA", (413, 531), background)
    x = (413 - source.width) // 2
    y = max(0, 531 - source.height)
    canvas.alpha_composite(source, (x, y))

    output = io.BytesIO()
    canvas.convert("RGB").save(output, format="JPEG", quality=95)
    output.seek(0)
    return output


def make_print_effect(image_bytes):
    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    image.thumbnail((1400, 1400), Image.Resampling.LANCZOS)

    border = 28
    canvas = Image.new(
        "RGB",
        (image.width + border * 2, image.height + border * 2),
        (248, 248, 248),
    )
    canvas.paste(image, (border, border))

    draw = ImageDraw.Draw(canvas)
    draw.rectangle(
        (border, border, border + image.width - 1, border + image.height - 1),
        outline=(220, 220, 220),
        width=3,
    )

    output = io.BytesIO()
    canvas.save(output, format="JPEG", quality=94)
    output.seek(0)
    return output


async def process_photo(update, context, mode):
    message = update.effective_message
    user = update.effective_user

    if not FAL_KEY:
        await message.reply_text(
            "⚠️ Image processing is not configured yet. Please contact the admin."
        )
        return

    if not message.photo:
        await message.reply_text("Please send a photo as an image.")
        return

    photo = message.photo[-1]

    if photo.file_size and photo.file_size > 10 * 1024 * 1024:
        await message.reply_text("Please send an image smaller than 10 MB.")
        return

    status = await message.reply_text(
        "⏳ Processing your photo...\nPlease wait."
    )

    try:
        telegram_file = await context.bot.get_file(photo.file_id)
        image_bytes = await telegram_file.download_as_bytearray()

        import tempfile

        with tempfile.NamedTemporaryFile(suffix=".jpg") as temp:
            temp.write(image_bytes)
            temp.flush()

            if mode == "enhance":
                result_bytes = await asyncio.to_thread(
                    upload_and_process,
                    temp.name,
                    "fal-ai/esrgan",
                    {"scale": 2, "output_format": "png"},
                )

            elif mode in ("background", "passport_blue", "passport_white"):
                result_bytes = await asyncio.to_thread(
                    upload_and_process,
                    temp.name,
                    "fal-ai/bria/background/remove",
                    {},
                )

            elif mode == "print":
                result_bytes = await asyncio.to_thread(
                    upload_and_process,
                    temp.name,
                    "fal-ai/esrgan",
                    {"scale": 2, "output_format": "png"},
                )

            else:
                raise ValueError("Unknown photo service.")

        if mode == "passport_blue":
            result_file = await asyncio.to_thread(
                make_passport_photo, result_bytes, (40, 105, 190, 255)
            )
            caption = "🪪 *Passport Photo Ready*\nSize: 413 × 531 px\nBackground: Blue"

        elif mode == "passport_white":
            result_file = await asyncio.to_thread(
                make_passport_photo, result_bytes, (255, 255, 255, 255)
            )
            caption = "🪪 *Passport Photo Ready*\nSize: 413 × 531 px\nBackground: White"

        elif mode == "print":
            result_file = await asyncio.to_thread(make_print_effect, result_bytes)
            caption = "🖨 *AI Print Studio*\nYour enhanced print-style image is ready."

        else:
            result_file = io.BytesIO(result_bytes)
            result_file.seek(0)
            if mode == "enhance":
                caption = "✨ *Photo Enhancement Complete*"
            else:
                caption = "🪄 *Background Removed Successfully*"

        await message.reply_document(
            document=result_file,
            filename="shadow_photo_studio.jpg",
            caption=caption,
            parse_mode="Markdown",
        )

        await status.delete()

    except Exception as exc:
        logger.exception("Photo processing failed")
        try:
            await status.edit_text(
                "❌ Photo processing failed.\n\n"
                "Please try another clear photo. If the problem continues, contact the admin."
            )
        except Exception:
            pass


# ==========================================
# COMMANDS
# ==========================================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()

    if not await require_membership(update, context):
        return

    await send_welcome(update, context)


async def help_command(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_membership(update, context):
        return

    await update.effective_message.reply_text(
        "ℹ️ *SHADOW PHOTO STUDIO HELP*\n\n"
        "✨ Photo Enhancer — Improve image resolution\n"
        "🪄 Background Remover — Remove image background\n"
        "🪪 Passport Photo — Blue or white background\n"
        "🖨 AI Print Studio — Enhanced print-style image\n"
        "📩 Report a Problem — Send a message to admin\n\n"
        "Send one photo after selecting a service.",
        parse_mode="Markdown",
        reply_markup=MAIN_KEYBOARD,
    )


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.clear()
    await update.effective_message.reply_text(
        "Cancelled. Choose another service.",
        reply_markup=MAIN_KEYBOARD,
    )


# ==========================================
# BUTTON HANDLERS
# ==========================================

async def verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if await is_joined(context.bot, query.from_user.id):
        await query.edit_message_text(
            "✅ Membership verified successfully!\n\nOpen the bot menu and choose a service."
        )
        await context.bot.send_message(
            chat_id=query.from_user.id,
            text=(
                "✨ *WELCOME TO SHADOW PHOTO STUDIO* ✨\n\n"
                f"👤 *Name:* {display_name(query.from_user)}\n"
                f"🆔 *Chat ID:* `{query.from_user.id}`\n"
                f"🕒 *Current Time:* {current_time()}\n\n"
                "Choose a service from the menu below."
            ),
            parse_mode="Markdown",
            reply_markup=MAIN_KEYBOARD,
        )
    else:
        await query.message.reply_text(
            "❌ Membership not detected yet. Join the channel first, then verify again.",
            reply_markup=VERIFY_KEYBOARD,
        )


async def passport_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data == "cancel":
        context.user_data.clear()
        await query.edit_message_text("Passport photo service cancelled.")
        return

    if query.data == "passport_blue":
        context.user_data["photo_mode"] = "passport_blue"
        await query.edit_message_text(
            "🔵 Blue background selected.\n\nNow send your photo."
        )

    elif query.data == "passport_white":
        context.user_data["photo_mode"] = "passport_white"
        await query.edit_message_text(
            "⚪ White background selected.\n\nNow send your photo."
        )


async def menu_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    text = update.effective_message.text.strip()

    if not await require_membership(update, context):
        return

    context.user_data.pop("photo_mode", None)

    if text == "✨ Photo Enhancer":
        context.user_data["photo_mode"] = "enhance"
        await update.effective_message.reply_text(
            "✨ *PHOTO ENHANCER*\n\nSend the photo you want to enhance.",
            parse_mode="Markdown",
        )

    elif text == "🪄 Background Remover":
        context.user_data["photo_mode"] = "background"
        await update.effective_message.reply_text(
            "🪄 *BACKGROUND REMOVER*\n\nSend the photo whose background you want removed.",
            parse_mode="Markdown",
        )

    elif text == "🪪 Passport Photo":
        await update.effective_message.reply_text(
            "🪪 *PASSPORT PHOTO STUDIO*\n\nChoose a background:",
            parse_mode="Markdown",
            reply_markup=PASSPORT_KEYBOARD,
        )

    elif text == "🖨 AI Print Studio":
        context.user_data["photo_mode"] = "print"
        await update.effective_message.reply_text(
            "🖨 *AI PRINT STUDIO*\n\nSend your photo to create an enhanced print-style image.",
            parse_mode="Markdown",
        )

    elif text == "📩 Report a Problem":
        context.user_data["report_mode"] = True
        await update.effective_message.reply_text(
            "📩 *REPORT A PROBLEM*\n\nPlease type your problem in one message.",
            parse_mode="Markdown",
        )

    elif text == "ℹ️ Help":
        await help_command(update, context)

    else:
        await update.effective_message.reply_text(
            "Please choose a service using the menu below.",
            reply_markup=MAIN_KEYBOARD,
        )


# ==========================================
# PHOTO AND REPORT HANDLERS
# ==========================================

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await require_membership(update, context):
        return

    mode = context.user_data.get("photo_mode")

    if not mode:
        await update.effective_message.reply_text(
            "Choose a service first from the menu."
        )
        return

    context.user_data.pop("photo_mode", None)
    await process_photo(update, context, mode)


async def report_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not context.user_data.get("report_mode"):
        return

    context.user_data["report_mode"] = False
    user = update.effective_user
    report_text = update.effective_message.text.strip()

    if not ADMIN_CHAT_ID:
        await update.effective_message.reply_text(
            "⚠️ Admin report system is not configured. Please contact the admin."
        )
        return

    admin_message = (
        "📩 NEW SUPPORT REPORT\n\n"
        f"Name: {display_name(user)}\n"
        f"Username: @{user.username if user.username else 'Not set'}\n"
        f"User ID: {user.id}\n\n"
        f"Message:\n{report_text}"
    )

    try:
        await context.bot.send_message(
            chat_id=int(ADMIN_CHAT_ID),
            text=admin_message,
        )
        await update.effective_message.reply_text(
            "✅ Your report has been sent to the admin.",
            reply_markup=MAIN_KEYBOARD,
        )
    except Exception:
        logger.exception("Could not send admin report")
        await update.effective_message.reply_text(
            "❌ Report could not be delivered. Please try again later.",
            reply_markup=MAIN_KEYBOARD,
        )


async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if context.user_data.get("report_mode"):
        await report_handler(update, context)
        return

    await menu_handler(update, context)


# ==========================================
# ERROR HANDLER
# ==========================================

async def error_handler(update: object, context: ContextTypes.DEFAULT_TYPE):
    logger.exception("Telegram bot error", exc_info=context.error)


# ==========================================
# START BOT
# ==========================================

async def post_init(application: Application):
    commands = [
        ("start", "Open the photo studio"),
        ("help", "Show help and services"),
        ("cancel", "Cancel current operation"),
    ]
    await application.bot.set_my_commands(commands)


def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing in Render Environment Variables.")

    if not FAL_KEY:
        logger.warning("FAL_KEY is missing. Photo processing will not work.")

    threading.Thread(target=run_web, daemon=True).start()

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    application.add_handler(CommandHandler("start", start))
    application.add_handler(CommandHandler("help", help_command))
    application.add_handler(CommandHandler("cancel", cancel))

    application.add_handler(
        CallbackQueryHandler(verify_callback, pattern="^verify_join$")
    )
    application.add_handler(
        CallbackQueryHandler(passport_callback, pattern="^(passport_blue|passport_white|cancel)$")
    )

    application.add_handler(
        MessageHandler(filters.PHOTO, photo_handler)
    )
    application.add_handler(
        MessageHandler(filters.TEXT & ~filters.COMMAND, text_handler)
    )

    application.add_error_handler(error_handler)

    logger.info("SHADOW PHOTO STUDIO is starting...")
    application.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
