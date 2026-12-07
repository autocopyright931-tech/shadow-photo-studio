import os
import io
import json
import asyncio
import tempfile
import threading
import requests
import fal_client

from PIL import Image
from flask import Flask
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.ext import (
    Application, CommandHandler, CallbackQueryHandler,
    MessageHandler, ContextTypes, filters
)

# ================= CONFIG =================

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
FAL_KEY = os.getenv("FAL_KEY", "")

CHANNEL = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"

PORT = int(os.getenv("PORT", "10000"))

if FAL_KEY:
    os.environ["FAL_KEY"] = FAL_KEY

app = Flask(__name__)

# ================= HEALTH CHECK =================

@app.route("/")
def home():
    return "SHADOW PHOTO STUDIO IS RUNNING!"

@app.route("/health")
def health():
    return {"status": "online"}

def run_server():
    app.run(host="0.0.0.0", port=PORT, use_reloader=False)

# ================= MEMBERSHIP =================

async def is_member(bot, user_id):
    try:
        member = await bot.get_chat_member(CHANNEL, user_id)

        if member.status in ("member", "administrator", "creator"):
            return True

        if member.status == "restricted" and member.is_member:
            return True

        return False

    except Exception as e:
        print("Membership error:", e)
        return False


def join_keyboard():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("JOIN CHANNEL", url=CHANNEL_URL)],
        [InlineKeyboardButton("VERIFY JOIN", callback_data="verify")]
    ])


# ================= MAIN MENU =================

def main_keyboard():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✨ Photo Enhancer", callback_data="enhance"),
            InlineKeyboardButton("🎨 Background Changer", callback_data="background")
        ],
        [
            InlineKeyboardButton("🪪 Passport Photo", callback_data="passport")
        ],
        [
            InlineKeyboardButton("🔄 Main Menu", callback_data="menu")
        ]
    ])


async def show_menu(message):
    await message.reply_text(
        "⚡ SHADOW PHOTO STUDIO\n\n"
        "Welcome! Choose your photo editing service.\n\n"
        "📸 Send a photo after selecting an option.",
        reply_markup=main_keyboard()
    )


# ================= START =================

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user

    if not await is_member(context.bot, user.id):
        await update.message.reply_text(
            "🔒 CHANNEL VERIFICATION REQUIRED\n\n"
            "Join our official channel first, "
            "then press VERIFY JOIN.",
            reply_markup=join_keyboard()
        )
        return

    await show_menu(update.message)


# ================= BUTTON HANDLER =================

async def buttons(update: Update, context: ContextTypes.DEFAULT_TYPE):

    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id
    action = query.data

    if action == "verify":

        if await is_member(context.bot, user_id):
            await query.edit_message_text(
                "✅ Verification Successful!\n\n"
                "Welcome to SHADOW PHOTO STUDIO."
            )
            await query.message.reply_text(
                "Choose your service:",
                reply_markup=main_keyboard()
            )
        else:
            await query.answer(
                "Please join the channel first!",
                show_alert=True
            )
        return

    if not await is_member(context.bot, user_id):
        await query.message.reply_text(
            "🔒 Please join our channel first.",
            reply_markup=join_keyboard()
        )
        return

    if action == "menu":
        context.user_data.pop("mode", None)
        await query.message.reply_text(
            "🏠 MAIN MENU",
            reply_markup=main_keyboard()
        )
        return

    if action == "enhance":
        context.user_data["mode"] = "enhance"
        await query.message.reply_text(
            "✨ PHOTO ENHANCER\n\n"
            "Send your photo to enhance its quality."
        )
        return

    if action == "background":
        context.user_data["mode"] = "background"

        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🔵 Blue", callback_data="bg_blue"),
                InlineKeyboardButton("⚪ White", callback_data="bg_white")
            ]
        ])

        await query.message.reply_text(
            "🎨 BACKGROUND CHANGER\n\n"
            "Choose your background:",
            reply_markup=keyboard
        )
        return

    if action == "passport":
        keyboard = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🔵 Blue", callback_data="pass_blue"),
                InlineKeyboardButton("⚪ White", callback_data="pass_white")
            ]
        ])

        await query.message.reply_text(
            "🪪 PASSPORT PHOTO\n\n"
            "Choose a background:",
            reply_markup=keyboard
        )
        return

    if action in ("bg_blue", "bg_white"):
        context.user_data["mode"] = action
        await query.message.reply_text(
            "📸 Send your portrait photo now."
        )
        return

    if action in ("pass_blue", "pass_white"):
        context.user_data["mode"] = action
        await query.message.reply_text(
            "📸 Send your portrait photo.\n\n"
            "Output size: 35 × 45 mm."
        )
        return


# ================= IMAGE PROCESSING =================

def upload_to_fal(path):

    settings = fal_client.StorageSettings(expires_in="1h")

    return fal_client.upload_file(
        path,
        lifecycle=settings
    )


def fal_process(model, arguments):

    return fal_client.subscribe(
        model,
        arguments=arguments,
        headers={
            "X-Fal-Store-IO": "0",
            "X-Fal-Object-Lifecycle-Preference": json.dumps({
                "expiration_duration_seconds": 3600
            })
        },
        client_timeout=240
    )


def download_result(url):

    response = requests.get(url, timeout=90)
    response.raise_for_status()

    return Image.open(io.BytesIO(response.content)).convert("RGBA")


def remove_background(path, color):

    image_url = upload_to_fal(path)

    result = fal_process(
        "fal-ai/bria/background/remove",
        {"image_url": image_url}
    )

    output_url = result["image"]["url"]

    subject = download_result(output_url)

    background = Image.new("RGBA", subject.size, color)
    background.alpha_composite(subject)

    return background.convert("RGB")


def upscale_image(path):

    image_url = upload_to_fal(path)

    result = fal_process(
        "fal-ai/esrgan",
        {
            "image_url": image_url,
            "scale": 2,
            "model": "RealESRGAN_x2plus",
            "output_format": "png"
        }
    )

    return download_result(result["image"]["url"])


def passport_crop(image):

    image = image.convert("RGB")

    # 35:45 portrait ratio
    target_ratio = 35 / 45

    width, height = image.size
    current_ratio = width / height

    if current_ratio > target_ratio:
        new_width = int(height * target_ratio)
        left = (width - new_width) // 2
        image = image.crop((left, 0, left + new_width, height))
    else:
        new_height = int(width / target_ratio)
        top = (height - new_height) // 2
        image = image.crop((0, top, width, top + new_height))

    return image.resize(
        (413, 531),
        Image.Resampling.LANCZOS
    )


# ================= PHOTO HANDLER =================

async def receive_photo(update: Update, context: ContextTypes.DEFAULT_TYPE):

    user = update.effective_user

    if not await is_member(context.bot, user.id):
        await update.message.reply_text(
            "🔒 Channel verification required.",
            reply_markup=join_keyboard()
        )
        return

    mode = context.user_data.get("mode")

    if not mode:
        await update.message.reply_text(
            "Please select a service first.",
            reply_markup=main_keyboard()
        )
        return

    if not FAL_KEY:
        await update.message.reply_text(
            "⚠️ Image API is not configured yet."
        )
        return

    status = await update.message.reply_text(
        "⏳ Processing your photo..."
    )

    try:
        photo = update.message.photo[-1]
        telegram_file = await photo.get_file()

        with tempfile.TemporaryDirectory() as folder:

            input_path = os.path.join(folder, "input.jpg")
            output_path = os.path.join(folder, "result.png")

            await telegram_file.download_to_drive(
                custom_path=input_path
            )

            if mode == "enhance":

                task = asyncio.create_task(
                    asyncio.to_thread(upscale_image, input_path)
                )

            elif mode in ("bg_blue", "pass_blue"):
                task = asyncio.create_task(
                    asyncio.to_thread(
                        remove_background,
                        input_path,
                        (0, 91, 187, 255)
                    )
                )

            elif mode in ("bg_white", "pass_white"):
                task = asyncio.create_task(
                    asyncio.to_thread(
                        remove_background,
                        input_path,
                        (255, 255, 255, 255)
                    )
                )

            else:
                await status.edit_text("Unknown service.")
                return

            messages = [
                "⏳ Processing your photo...",
                "✨ Improving image quality...",
                "🎨 Working on your image...",
                "⚡ Almost ready..."
            ]

            index = 0

            while not task.done():
                await asyncio.sleep(3)

                if not task.done():
                    try:
                        await status.edit_text(
                            messages[index % len(messages)]
                        )
                    except Exception:
                        pass

                    index += 1

            result = await task

            if mode.startswith("pass_"):
                result = passport_crop(result)

            result.save(output_path, format="PNG")

            await status.edit_text(
                "✅ PROCESSING COMPLETED!\n\n"
                "Your photo is ready."
            )

            with open(output_path, "rb") as photo_file:
                await update.message.reply_document(
                    document=photo_file,
                    filename="Shadow_Photo_Studio.png",
                    caption="✨ Your edited photo is ready!"
                )

            context.user_data.pop("mode", None)

    except Exception as e:
        print("Processing error:", repr(e))

        await status.edit_text(
            "❌ Unable to process this photo.\n\n"
            "Please try again with another image."
        )


# ================= TEXT HANDLER =================

async def text_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):

    await update.message.reply_text(
        "📸 Please select a photo editing service.",
        reply_markup=main_keyboard()
    )


# ================= MAIN =================

def main():

    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing!")

    if not FAL_KEY:
        print("WARNING: FAL_KEY is not configured.")

    threading.Thread(
        target=run_server,
        daemon=True
    ).start()

    application = (
        Application.builder()
        .token(BOT_TOKEN)
        .build()
    )

    application.add_handler(CommandHandler("start", start))

    application.add_handler(
        CallbackQueryHandler(buttons)
    )

    application.add_handler(
        MessageHandler(
            filters.PHOTO,
            receive_photo
        )
    )

    application.add_handler(
        MessageHandler(
            filters.TEXT & ~filters.COMMAND,
            text_handler
        )
    )

    print("SHADOW PHOTO STUDIO STARTED!")

    application.run_polling(
        drop_pending_updates=True
    )


if __name__ == "__main__":
    main()
