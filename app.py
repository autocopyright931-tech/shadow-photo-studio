import os
import asyncio
import logging
import threading
from io import BytesIO
from pathlib import Path
from datetime import date

from flask import Flask
from PIL import Image, ImageOps, ImageEnhance, ImageDraw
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
BASE_DIR = Path(__file__).parent

@app.get("/")
def home():
    return "SHADOW PHOTO STUDIO RUNNING"

@app.get("/health")
def health():
    return "OK"

def run_web():
    app.run(host="0.0.0.0", port=PORT, use_reloader=False)

def main_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✨ ছবির মান উন্নত", callback_data="enhance"),
            InlineKeyboardButton("✂️ ছবি ক্রপ", callback_data="crop")
        ],
        [
            InlineKeyboardButton("📐 ছবি রিসাইজ", callback_data="resize"),
            InlineKeyboardButton("📦 সাইজ কমানো", callback_data="compress")
        ],
        [
            InlineKeyboardButton("🪪 পাসপোর্ট সাইজ", callback_data="passport"),
            InlineKeyboardButton("🖨️ 4R প্রিন্ট শিট", callback_data="sheet")
        ],
        [
            InlineKeyboardButton("⚫ সাদা-কালো ছবি", callback_data="gray")
        ],
        [
            InlineKeyboardButton("🇧🇩 দৈনিক পাসপোর্ট নমুনা", callback_data="samples")
        ],
        [
            InlineKeyboardButton("🤖 AI ব্যাকগ্রাউন্ড রিমুভ", callback_data="ai")
        ]
    ])

def sample_menu():
    return InlineKeyboardMarkup([
        [
            InlineKeyboardButton("👨 ছেলেদের নমুনা", callback_data="male"),
            InlineKeyboardButton("👩 মেয়েদের নমুনা", callback_data="female")
        ],
        [InlineKeyboardButton("🔙 মূল মেনু", callback_data="back")]
    ])

async def is_member(user_id, context):
    try:
        member = await context.bot.get_chat_member(CHANNEL, user_id)
        return member.status in ("member", "administrator", "creator")
    except Exception:
        logging.exception("Membership check failed")
        return False

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user

    if not await is_member(user.id, context):
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("📢 চ্যানেলে যোগ দিন", url=CHANNEL_URL)],
            [InlineKeyboardButton("✅ যাচাই করুন", callback_data="verify")]
        ])
        await update.message.reply_text(
            "স্বাগতম SHADOW PHOTO STUDIO-তে!\n\n"
            "প্রথমে আমাদের চ্যানেলে যোগ দিন। "
            "তারপর যাচাই করুন বাটনে চাপ দিন।",
            reply_markup=keyboard
        )
        return

    await update.message.reply_text(
        "📸 SHADOW PHOTO STUDIO\n\n"
        "আপনার ছবি পাঠান অথবা নিচের মেনু থেকে একটি সুবিধা বেছে নিন।",
        reply_markup=main_menu()
    )

async def verify_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query

    if await is_member(query.from_user.id, context):
        await query.answer("যাচাই সফল!")
        await query.edit_message_text(
            "✅ যাচাই সফল হয়েছে!\n\nএখন আপনার ছবি পাঠান।"
        )
    else:
        await query.answer("আগে চ্যানেলে যোগ দিন।", show_alert=True)

async def photo_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = update.effective_user.id

    if not await is_member(user_id, context):
        await start(update, context)
        return

    photo = update.message.photo[-1]
    telegram_file = await photo.get_file()
    data = await telegram_file.download_as_bytearray()

    user_photos[user_id] = bytes(data)

    await update.message.reply_text(
        "✅ ছবি পাওয়া গেছে!\n\n"
        "নিচের মেনু থেকে পছন্দের কাজটি নির্বাচন করুন:",
        reply_markup=main_menu()
    )

def process_image(data, action):
    image = Image.open(BytesIO(data))
    image = ImageOps.exif_transpose(image).convert("RGB")
    output = BytesIO()

    if action == "enhance":
        image = ImageEnhance.Sharpness(image).enhance(1.4)
        image = ImageEnhance.Contrast(image).enhance(1.08)
        image.thumbnail((2560, 2560), Image.Resampling.LANCZOS)
        filename = "enhanced_photo.jpg"

    elif action == "crop":
        side = min(image.size)
        left = (image.width - side) // 2
        top = (image.height - side) // 2
        image = image.crop((left, top, left + side, top + side))
        filename = "cropped_photo.jpg"

    elif action == "resize":
        image.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
        filename = "resized_photo.jpg"

    elif action == "compress":
        image.thumbnail((1600, 1600), Image.Resampling.LANCZOS)
        image.save(output, "JPEG", quality=55, optimize=True)
        output.seek(0)
        return output, "compressed_photo.jpg"

    elif action == "passport":
        image = ImageOps.fit(image, (413, 531), Image.Resampling.LANCZOS)
        filename = "passport_photo.jpg"

    elif action == "sheet":
        passport = ImageOps.fit(image, (413, 531), Image.Resampling.LANCZOS)
        sheet = Image.new("RGB", (1240, 1754), "white")
        for x in (0, 413, 826):
            for y in (0, 531, 1062):
                sheet.paste(passport, (x, y))
        sheet.save(output, "JPEG", quality=95)
        output.seek(0)
        return output, "4R_photo_sheet.jpg"

    elif action == "gray":
        image = ImageOps.grayscale(image).convert("RGB")
        filename = "black_white_photo.jpg"

    else:
        raise ValueError("Unknown image action")

    image.save(output, "JPEG", quality=94, optimize=True)
    output.seek(0)
    return output, filename

def daily_samples(gender):
    folder = BASE_DIR / "samples" / gender

    if not folder.exists():
        return []

    files = sorted([
        p for p in folder.iterdir()
        if p.suffix.lower() in (".jpg", ".jpeg", ".png", ".webp")
    ])

    if len(files) < 4:
        return []

    # প্রতিদিন তারিখ অনুযায়ী নমুনা সেট বদলাবে
    day_number = date.today().toordinal()
    start = (day_number * 4) % len(files)

    selected = [
        files[(start + i) % len(files)]
        for i in range(4)
    ]
    return selected

async def send_samples(query, gender):
    files = daily_samples(gender)

    if not files:
        await query.message.reply_text(
            "দুঃখিত! এই বিভাগের নমুনা ছবি এখনো যোগ করা হয়নি।"
        )
        return

    for path in files:
        try:
            image = Image.open(path).convert("RGB")
            image.thumbnail((1000, 1000))

            draw = ImageDraw.Draw(image)
            watermark = "SAMPLE - NOT FOR OFFICIAL USE"
            draw.rectangle(
                (0, image.height - 48, image.width, image.height),
                fill="white"
            )
            draw.text(
                (12, image.height - 34),
                watermark,
                fill="black"
            )

            output = BytesIO()
            image.save(output, "JPEG", quality=90)
            output.seek(0)

            await query.message.reply_photo(
                photo=output,
                caption="নমুনা ছবি — সরকারি পরিচয় বা আবেদনে ব্যবহারের জন্য নয়।"
            )
        except Exception:
            logging.exception("Could not send sample: %s", path)

async def process_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    action = query.data

    if action == "verify":
        await verify_callback(update, context)
        return

    await query.answer()

    user_id = query.from_user.id

    if not await is_member(user_id, context):
        await query.message.reply_text("আগে চ্যানেলে যোগ দিন।")
        return

    if action == "samples":
        await query.message.reply_text(
            "🇧🇩 দৈনিক নমুনা ছবি\n\nএকটি বিভাগ নির্বাচন করুন:",
            reply_markup=sample_menu()
        )
        return

    if action in ("male", "female"):
        await send_samples(query, action)
        return

    if action == "back":
        await query.message.reply_text(
            "মূল মেনু:",
            reply_markup=main_menu()
        )
        return

    if action == "ai":
        await query.message.reply_text(
            "🤖 AI ব্যাকগ্রাউন্ড রিমুভ সুবিধাটি এখনো চালু হয়নি।"
        )
        return

    if user_id not in user_photos:
        await query.message.reply_text("প্রথমে একটি ছবি পাঠান।")
        return

    status = await query.message.reply_text(
        "⏳ আপনার ছবি সম্পাদনা করা হচ্ছে..."
    )

    try:
        output, filename = process_image(user_photos[user_id], action)

        await query.message.reply_document(
            document=output,
            filename=filename,
            caption="✅ আপনার সম্পাদিত ছবি তৈরি হয়েছে!"
        )

        await status.edit_text("🎉 কাজ সম্পন্ন হয়েছে!")

    except Exception:
        logging.exception("Image processing error")
        await status.edit_text(
            "দুঃখিত! ছবি সম্পাদনা করা যায়নি। আবার চেষ্টা করুন।"
        )

async def main():
    if not BOT_TOKEN:
        raise RuntimeError("BOT_TOKEN পাওয়া যায়নি!")

    application = Application.builder().token(BOT_TOKEN).build()

    application.add_handler(CommandHandler("start", start))
    application.add_handler(
        CallbackQueryHandler(process_callback)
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
