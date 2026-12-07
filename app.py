
import os
import asyncio
import logging
import threading
from io import BytesIO

from flask import Flask
from PIL import Image, ImageOps
from telegram import Update, InlineKeyboardButton, InlineKeyboardMarkup
from telegram.ext import (
    Application, CommandHandler, MessageHandler,
    CallbackQueryHandler, ContextTypes, filters
)

BOT_TOKEN = os.getenv("BOT_TOKEN", "")
CHANNEL = "@team_shadow_striker"
CHANNEL_URL = "https://t.me/team_shadow_striker"

PORT = int(os.environ.get("PORT", 10000))

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)
user_photos = {}

@app.get("/")
def home():
    return "SHADOW PHOTO STUDIO IS RUNNING!"

@app.get("/health")
def health():
    return "OK"

def run_web():
    app.run(host="0.0.0.0", port=PORT, use_reloader=False)

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Resize Photo", callback_data="resize")],
        [
            InlineKeyboardButton("Blue Canvas", callback_data="blue"),
            InlineKeyboardButton("White Canvas", callback_data="white")
        ],
        [InlineKeyboardButton("Compress Photo", callback_data="compress")],
        [InlineKeyboardButton("4R Photo Sheet", callback_data="sheet")]
    ])

async def is_member(user_id, context):
    try:
        member = await context.bot.get_chat_member(CHANNEL, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        logging.exception("Channel membership check failed")
        return False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not await is_member(user.id, context):
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("Join Channel", url=CHANNEL_URL)],
            [InlineKeyboardButton("Verify", callback_data="verify")]
        ])
        await update.message.reply_text(
            "Welcome to SHADOW PHOTO STUDIO!\n\n"
            "Join our channel and press Verify.",
            reply_markup=keyboard
        )
        return

    await update.message.reply_text(
        "SHADOW PHOTO STUDIO\n\nSend me a photo to get started."
    )

async def verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if await is_member(query.from_user.id, context):
        await query.edit_message_text(
            "Verification successful!\n\nSend a photo to get started."
        )
    else:
        await query.answer(
            "Please join the channel first.",
            show_alert=True
        )

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not await is_member(user_id, context):
        await start(update, context)
        return

    photo = update.message.photo[-1]
    telegram_file = await photo.get_file()
    photo_bytes = await telegram_file.download_as_bytearray()

    user_photos[user_id] = bytes(photo_bytes)

    await update.message.reply_text(
        "Photo received! Choose an option:",
        reply_markup=menu()
    )

async def process_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    user_id = query.from_user.id

    if not await is_member(user_id, context):
        await query.message.reply_text("Please join the channel first.")
        return

    if user_id not in user_photos:
        await query.message.reply_text("Please send a photo first.")
        return

    action = query.data
    status = await query.message.reply_text("Processing your photo...")

    try:
        image = Image.open(BytesIO(user_photos[user_id]))
        image = ImageOps.exif_transpose(image).convert("RGB")
        output = BytesIO()

        if action == "resize":
            image.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
            image.save(output, "JPEG", quality=95)
            filename = "resized_photo.jpg"

        elif action in ("blue", "white"):
            color = (30, 90, 190) if action == "blue" else (255, 255, 255)

            canvas = Image.new("RGB", (1240, 1754), color)
            photo = ImageOps.contain(
                image, (1100, 1500), Image.Resampling.LANCZOS
            )
            x = (canvas.width - photo.width) // 2
            y = (canvas.height - photo.height) // 2
            canvas.paste(photo, (x, y))

            canvas.save(output, "JPEG", quality=95)
            filename = "blue_canvas.jpg" if action == "blue" else "white_canvas.jpg"

        elif action == "compress":
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            image.save(output, "JPEG", quality=55, optimize=True)
            filename = "compressed_photo.jpg"

        elif action == "sheet":
            passport = ImageOps.fit(
                image, (413, 531), Image.Resampling.LANCZOS
            )
            sheet = Image.new("RGB", (1240, 1754), "white")

            for x in (0, 413, 826):
                for y in (0, 531, 1062):
                    sheet.paste(passport, (x, y))

            sheet.save(output, "JPEG", quality=95)
            filename = "photo_sheet.jpg"

        else:
            await status.edit_text("Unknown option.")
            return

        output.seek(0)

        await query.message.reply_document(
            document=output,
            filename=filename,
            caption="Your photo is ready!"
        )
        await status.edit_text("Completed!")

    except Exception:
        logging.exception("Photo processing failed")
        await status.edit_text(
            "Photo processing failed. Please try again."
        )

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN is missing.")

    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(
        CallbackQueryHandler(verify_callback, pattern="^verify$")
    )
    application.add_handler(
        CallbackQueryHandler(
            process_callback,
            pattern="^(resize|blue|white|compress|sheet)$"
        )
    )
    application.add_handler(
        MessageHandler(filters.PHOTO, photo_handler)
    )

    await application.initialize()
    await application.start()
    await application.updater.start_polling()

    await asyncio.Event().wait()

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    asyncio.run(main())
