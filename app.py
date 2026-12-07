
import os
import logging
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

app = Flask(__name__)
logging.basicConfig(level=logging.INFO)

user_photos = {}

@app.get("/")
def home():
    return "Shadow Photo Studio is running!"

@app.get("/health")
def health():
    return "OK"

def menu():
    return InlineKeyboardMarkup([
        [InlineKeyboardButton("Enhance / Resize", callback_data="resize")],
        [InlineKeyboardButton("Blue Background", callback_data="blue"),
         InlineKeyboardButton("White Background", callback_data="white")],
        [InlineKeyboardButton("Compress Image", callback_data="compress")],
        [InlineKeyboardButton("Passport Photo Sheet", callback_data="sheet")]
    ])

async def is_member(user_id, context):
    try:
        member = await context.bot.get_chat_member(CHANNEL, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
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
            "Please join our channel and press Verify.",
            reply_markup=keyboard
        )
        return

    await update.message.reply_text(
        "SHADOW PHOTO STUDIO\n\n"
        "Send me a photo to get started."
    )

async def verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    if await is_member(query.from_user.id, context):
        await query.edit_message_text(
            "Verification successful!\n\nSend a photo to get started."
        )
    else:
        await query.answer("Please join the channel first.", show_alert=True)

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not await is_member(user_id, context):
        await start(update, context)
        return

    photo = update.message.photo[-1]
    file = await photo.get_file()
    data = BytesIO()
    await file.download_to_memory(out=data)
    data.seek(0)

    user_photos[user_id] = data.getvalue()

    await update.message.reply_text(
        "Photo received! Choose an option:",
        reply_markup=menu()
    )

async def process_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    user_id = query.from_user.id

    if not await is_member(user_id, context):
        await query.edit_message_text("Please join the channel first.")
        return

    if user_id not in user_photos:
        await query.edit_message_text("Please send a photo first.")
        return

    action = query.data
    status = await query.message.reply_text("Processing your photo...")

    try:
        image = Image.open(BytesIO(user_photos[user_id]))
        image = ImageOps.exif_transpose(image).convert("RGB")

        output = BytesIO()

        if action == "resize":
            image.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
            image.save(output, format="JPEG", quality=95)
            filename = "enhanced_resize.jpg"

        elif action == "blue" or action == "white":
            bg_color = (30, 90, 190) if action == "blue" else (255, 255, 255)
            canvas = Image.new("RGB", image.size, bg_color)
            canvas.paste(image)
            canvas.save(output, format="JPEG", quality=95)
            filename = "background_canvas.jpg"

        elif action == "compress":
            image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
            image.save(output, format="JPEG", quality=55, optimize=True)
            filename = "compressed.jpg"

        elif action == "sheet":
            image = ImageOps.fit(image, (413, 531), method=Image.Resampling.LANCZOS)
            sheet = Image.new("RGB", (1240, 1754), "white")
            for x in (0, 413, 826):
                for y in (0, 531, 1062):
                    sheet.paste(image, (x, y))
            sheet.save(output, format="JPEG", quality=95)
            filename = "photo_sheet.jpg"

        else:
            await status.edit_text("Unknown option.")
            return

        output.seek(0)
        await query.message.reply_document(
            document=output,
            filename=filename,
            caption="Your image is ready!"
        )
        await status.edit_text("Completed!")

    except Exception:
        logging.exception("Image processing failed")
        await status.edit_text("Sorry, image processing failed. Please try again.")

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is missing.")

    application = Application.builder().token(BOT_TOKEN).build()
    application.add_handler(CommandHandler("start", start))
    application.add_handler(CallbackQueryHandler(
        verify_callback, pattern="^verify$"
    ))
    application.add_handler(CallbackQueryHandler(
        process_callback, pattern="^(resize|blue|white|compress|sheet)$"
    ))
    application.add_handler(MessageHandler(filters.PHOTO, photo_handler))

    await application.initialize()
    await application.start()
    await application.updater.start_polling()
    import asyncio
    await asyncio.Event().wait()

if __name__ == "__main__":
    import asyncio
    asyncio.run(main())
