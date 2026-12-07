import os
import io
import asyncio
import logging
import tempfile
import threading
from datetime import datetime
from zoneinfo import ZoneInfo

import requests
import fal_client
from PIL import Image, ImageOps, ImageEnhance, ImageDraw
from flask import Flask

from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup,
    ReplyKeyboardMarkup, KeyboardButton, BotCommand
)
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

# ================= CONFIG =================

BOT_TOKEN = os.getenv("BOT_TOKEN", "").strip()
FAL_KEY = os.getenv("FAL_KEY", "").strip()
CHANNEL = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"

ADMIN_USERNAME = os.getenv(
    "ADMIN_USERNAME", "YOUR_TANXIM_BHAI"
).lstrip("@")

ADMIN_CHAT_ID = os.getenv("ADMIN_CHAT_ID", "").strip()

TZ = ZoneInfo("Asia/Dhaka")
MAX_IMAGE_BYTES = 15 * 1024 * 1024

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s"
)

log = logging.getLogger(__name__)

web = Flask(__name__)


@web.route("/")
@web.route("/health")
def health():
    return "SHADOW PHOTO STUDIO RUNNING", 200


def run_web():
    web.run(
        host="0.0.0.0",
        port=int(os.getenv("PORT", "10000")),
        use_reloader=False
    )


# ================= MENU =================

def main_keyboard():
    return ReplyKeyboardMarkup(
        [
            [
                KeyboardButton("✨ Photo Enhancer"),
                KeyboardButton("✂️ Background Remove")
            ],
            [
                KeyboardButton("🪪 Passport Photo"),
                KeyboardButton("🖨️ AI Print Studio")
            ],
            [
                KeyboardButton("📩 Report a Problem")
            ]
        ],
        resize_keyboard=True,
        is_persistent=True
    )


async def post_init(app):
    await app.bot.set_my_commands([
        BotCommand("start", "Open Studio"),
        BotCommand("enhance", "Photo Enhancer"),
        BotCommand("bgremove", "Background Remover"),
        BotCommand("passport", "Passport Photo"),
        BotCommand("print", "AI Print Studio"),
        BotCommand("complain", "Report a Problem"),
    ])


# ================= VERIFICATION =================

async def is_joined(update, context):
    try:
        member = await context.bot.get_chat_member(
            CHANNEL,
            update.effective_user.id
        )

        return member.status in (
            "member", "administrator", "creator"
        )

    except Exception:
        log.exception("Verification failed")
        return False


async def start(update, context):

    if await is_joined(update, context):
        await send_welcome(update, context)
        return

    keyboard = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(
                "📢 JOIN CHANNEL",
                url=CHANNEL_URL
            )
        ],
        [
            InlineKeyboardButton(
                "✅ VERIFY MEMBERSHIP",
                callback_data="verify"
            )
        ]
    ])

    await update.message.reply_text(
        "✨ SHADOW PHOTO STUDIO\n\n"
        "Join our official channel and verify your membership.",
        reply_markup=keyboard
    )


async def send_welcome(update, context):

    user = update.effective_user
    now = datetime.now(TZ)

    text = (
        "✨ <b>WELCOME TO SHADOW PHOTO STUDIO</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 Name: {user.full_name}\n"
        f"🆔 Chat ID: <code>{user.id}</code>\n"
        f"📅 Bangladesh Date: {now:%d %B %Y}\n"
        f"🕒 Current Time: {now:%I:%M:%S %p}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        "Select your preferred studio service."
    )

    await update.effective_message.reply_text(
        text,
        parse_mode="HTML",
        reply_markup=main_keyboard()
    )


async def verify_callback(update, context):

    query = update.callback_query
    await query.answer()

    if await is_joined(update, context):

        await query.edit_message_text(
            "✅ Channel verification successful!"
        )

        await send_welcome(update, context)

    else:

        await query.answer(
            "Please join the channel first.",
            show_alert=True
        )


async def require_joined(update, context):

    if await is_joined(update, context):
        return True

    await update.effective_message.reply_text(
        "Please join our channel first. Use /start."
    )

    return False


# ================= PHOTO DOWNLOAD =================

def get_photo_id(message):

    if message.photo:
        return message.photo[-1].file_id

    if (
        message.document
        and message.document.mime_type
        and message.document.mime_type.startswith("image/")
    ):
        return message.document.file_id

    return None


async def download_image(update, context):

    message = update.effective_message
    file_id = get_photo_id(message)

    if not file_id:
        return None

    tg_file = await context.bot.get_file(file_id)

    if (
        tg_file.file_size
        and tg_file.file_size > MAX_IMAGE_BYTES
    ):
        raise ValueError("Image must be under 15 MB.")

    path = os.path.join(
        tempfile.gettempdir(),
        f"shadow_{update.effective_user.id}_{file_id[-10:]}.jpg"
    )

    await tg_file.download_to_drive(path)

    return path


# ================= AI ENGINE =================

def fal_image(model, path, extra=None):

    if not FAL_KEY:
        raise RuntimeError("FAL_KEY is missing.")

    os.environ["FAL_KEY"] = FAL_KEY

    image_url = fal_client.upload_file(path)

    args = {"image_url": image_url}

    if extra:
        args.update(extra)

    result = fal_client.subscribe(
        model,
        arguments=args,
        client_timeout=240
    )

    url = result.get("image", {}).get("url")

    if not url:
        raise RuntimeError("AI did not return an image.")

    return url


def fetch_image(url):

    response = requests.get(url, timeout=90)
    response.raise_for_status()

    return Image.open(
        io.BytesIO(response.content)
    ).convert("RGBA")


def remove_background(path):

    url = fal_image(
        "fal-ai/bria/background/remove",
        path
    )

    return fetch_image(url)


# ================= PASSPORT =================

def passport_image(image, background):

    if background == "blue":
        color = (35, 105, 190, 255)
    else:
        color = (255, 255, 255, 255)

    bg = Image.new("RGBA", image.size, color)
    bg.alpha_composite(image)

    result = bg.convert("RGB")

    result = ImageOps.fit(
        result,
        (413, 531),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.38)
    )

    return result


# ================= PRINT STUDIO =================

def print_finish(image):

    image = image.convert("RGB")

    image = ImageOps.expand(
        image,
        border=18,
        fill=(245, 245, 245)
    )

    image = ImageOps.expand(
        image,
        border=5,
        fill=(35, 35, 35)
    )

    image = ImageEnhance.Contrast(image).enhance(1.06)

    overlay = Image.new(
        "RGBA",
        image.size,
        (0, 0, 0, 0)
    )

    draw = ImageDraw.Draw(overlay)

    w, h = image.size

    draw.polygon(
        [
            (0, 0),
            (w, 0),
            (int(w * .55), int(h * .22)),
            (int(w * .25), int(h * .22))
        ],
        fill=(255, 255, 255, 28)
    )

    return Image.alpha_composite(
        image.convert("RGBA"),
        overlay
    ).convert("RGB")


# ================= PROCESSING =================

async def send_result(update, image, caption):

    output = io.BytesIO()

    image.save(output, format="PNG")
    output.seek(0)

    await update.effective_message.reply_document(
        document=output,
        filename="SHADOW_STUDIO.png",
        caption=caption
    )


async def process_photo(update, path, action, option):

    status = await update.effective_message.reply_text(
        "⏳ Processing your photo...\nPlease wait."
    )

    try:

        if action == "enhance":

            url = await asyncio.to_thread(
                fal_image,
                "fal-ai/esrgan",
                path,
                {"scale": 2}
            )

            result = await asyncio.to_thread(
                fetch_image, url
            )

            caption = "✨ Photo enhancement complete."

        elif action == "bg":

            result = await asyncio.to_thread(
                remove_background, path
            )

            color = (
                (35, 105, 190, 255)
                if option == "blue"
                else (255, 255, 255, 255)
            )

            background = Image.new(
                "RGBA", result.size, color
            )

            background.alpha_composite(result)

            result = background.convert("RGB")

            caption = "✂️ Background removal complete."

        elif action == "passport":

            cutout = await asyncio.to_thread(
                remove_background, path
            )

            result = passport_image(cutout, option)

            caption = (
                "🪪 Passport photo complete.\n"
                "Size: 35 × 45 mm"
            )

        elif action == "print":

            url = await asyncio.to_thread(
                fal_image,
                "fal-ai/esrgan",
                path,
                {"scale": 2}
            )

            enhanced = await asyncio.to_thread(
                fetch_image, url
            )

            result = print_finish(enhanced)

            caption = "🖨️ Premium Print Effect Complete."

        else:
            raise ValueError("Unknown action.")

        await status.delete()

        await send_result(
            update,
            result,
            caption
        )

    except Exception as error:

        log.exception("Processing error")

        await status.edit_text(
            "❌ Processing failed.\n"
            "Please try another clear image.\n"
            "Use /complain if the problem continues."
        )

    finally:

        try:
            os.remove(path)
        except OSError:
            pass


# ================= ACTION SELECTION =================

async def choose_action(update, context, action):

    context.user_data["pending_action"] = action

    if action == "bg":

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "🔵 Blue",
                    callback_data="bg:blue"
                ),
                InlineKeyboardButton(
                    "⚪ White",
                    callback_data="bg:white"
                )
            ]
        ])

        await update.effective_message.reply_text(
            "Choose background:",
            reply_markup=keyboard
        )

    elif action == "passport":

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton(
                    "🔵 Blue Background",
                    callback_data="passport:blue"
                )
            ],
            [
                InlineKeyboardButton(
                    "⚪ White Background",
                    callback_data="passport:white"
                )
            ]
        ])

        await update.effective_message.reply_text(
            "Choose passport background:",
            reply_markup=keyboard
        )

    else:

        await update.effective_message.reply_text(
            "📸 Send your photo now."
        )


async def action_callback(update, context):

    query = update.callback_query
    await query.answer()

    action, option = query.data.split(":", 1)

    context.user_data["pending_action"] = action
    context.user_data["pending_option"] = option

    await query.edit_message_text(
        f"Selected: {option.title()} background.\n"
        "Now send your photo."
    )


# ================= COMPLAINT SYSTEM =================

async def complaint_start(update, context):

    context.user_data["awaiting_complaint"] = True

    await update.effective_message.reply_text(
        "📩 Describe your problem in one message."
    )


async def handle_complaint(update, context):

    user = update.effective_user
    message = update.effective_message.text

    report = (
        "🚨 <b>SHADOW PHOTO STUDIO REPORT</b>\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"👤 User: {user.full_name}\n"
        f"🆔 ID: <code>{user.id}</code>\n"
        f"Username: @{user.username or 'Not available'}\n"
        "━━━━━━━━━━━━━━━━━━\n"
        f"📝 Problem:\n{message[:3000]}"
    )

    if not ADMIN_CHAT_ID:

        await update.effective_message.reply_text(
            f"Please contact @{ADMIN_USERNAME}.\n"
            "Admin chat ID is not configured."
        )

        return

    try:

        await context.bot.send_message(
            chat_id=int(ADMIN_CHAT_ID),
            text=report,
            parse_mode="HTML"
        )

        await update.effective_message.reply_text(
            "✅ Your report has been sent to the admin."
        )

    except Exception:

        log.exception("Complaint delivery failed")

        await update.effective_message.reply_text(
            "❌ Could not send report. Please try later."
        )


# ================= TEXT HANDLER =================

async def handle_text(update, context):

    text = update.effective_message.text.strip()

    if context.user_data.get("awaiting_complaint"):

        context.user_data["awaiting_complaint"] = False

        await handle_complaint(update, context)

        return

    menu = {
        "✨ Photo Enhancer": "enhance",
        "✂️ Background Remove": "bg",
        "🪪 Passport Photo": "passport",
        "🖨️ AI Print Studio": "print"
    }

    if text == "📩 Report a Problem":

        await complaint_start(update, context)
        return

    if text in menu:

        if await require_joined(update, context):

            await choose_action(
                update,
                context,
                menu[text]
            )

        return

    await update.effective_message.reply_text(
        "Please choose a service from the menu."
    )


# ================= PHOTO HANDLER =================

async def handle_photo(update, context):

    if not await require_joined(update, context):
        return

    action = context.user_data.get("pending_action")

    if not action:

        await update.effective_message.reply_text(
            "First select a studio service."
        )

        return

    option = context.user_data.get(
        "pending_option", "white"
    )

    try:

        path = await download_image(update, context)

        if not path:
            return

        context.user_data.pop("pending_action", None)
        context.user_data.pop("pending_option", None)

        await process_photo(
            update,
            path,
            action,
            option
        )

    except Exception:

        log.exception("Photo handler error")

        await update.effective_message.reply_text(
            "Could not process this image."
        )


# ================= COMMANDS =================

async def cmd_enhance(update, context):

    if await require_joined(update, context):
        await choose_action(update, context, "enhance")


async def cmd_bg(update, context):

    if await require_joined(update, context):
        await choose_action(update, context, "bg")


async def cmd_passport(update, context):

    if await require_joined(update, context):
        await choose_action(update, context, "passport")


async def cmd_print(update, context):

    if await require_joined(update, context):
        await choose_action(update, context, "print")


# ================= ERROR HANDLER =================

async def error_handler(update, context):

    log.error(
        "Telegram error: %s",
        context.error
    )


# ================= MAIN =================

def main():

    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing.")

    app = (
        Application.builder()
        .token(BOT_TOKEN)
        .post_init(post_init)
        .build()
    )

    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("enhance", cmd_enhance))
    app.add_handler(CommandHandler("bgremove", cmd_bg))
    app.add_handler(CommandHandler("passport", cmd_passport))
    app.add_handler(CommandHandler("print", cmd_print))
    app.add_handler(CommandHandler("complain", complaint_start))

    app.add_handler(
        CallbackQueryHandler(
            verify_callback,
            pattern="^verify$"
        )
    )

    app.add_handler(
        CallbackQueryHandler(
            action_callback,
            pattern="^(bg|passport):"
        )
    )

    app.add_handler(
        MessageHandler(
            filters.PHOTO | filters.Document.IMAGE,
            handle_photo
        )
    )

    app.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            handle_text
        )
    )

    app.add_error_handler(error_handler)

    threading.Thread(
        target=run_web,
        daemon=True
    ).start()

    log.info("SHADOW PHOTO STUDIO STARTING")

    app.run_polling(drop_pending_updates=True)


if __name__ == "__main__":
    main()
