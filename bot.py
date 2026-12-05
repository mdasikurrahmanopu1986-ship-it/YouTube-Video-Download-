import os
import asyncio
import threading
from flask import Flask
from pyrogram import Client, filters
from pyrogram.types import Message, InlineKeyboardMarkup, InlineKeyboardButton
import yt_dlp

# এনভায়রনমেন্ট ভ্যারিয়েবল (Render Dashboard-এ এগুলো সেট করবেন)
API_ID = int(os.environ.get("API_ID", 38135836))
API_HASH = os.environ.get("API_HASH", "74e3f8616bf58834e57f5f671bc7b263")
BOT_TOKEN = os.environ.get("BOT_TOKEN", "8852814121:AAHWGLiIhvB59U-Lp0DArUxMKZdt9oN5_wc")
FORCE_JOIN_CHANNEL = os.environ.get("FORCE_JOIN_CHANNELS", "@video_downloader_bot_official")
DESTINATION_GROUP = os.environ.get("DESTINATION_GROUP", "@video_downloader_group_official")

# Render-এর জন্য ডামি ওয়েব সার্ভার
web_app = Flask(__name__)

@web_app.route('/')
def home():
    return "Bot is running 24/7!"

def run_web():
    port = int(os.environ.get("PORT", 8080))
    web_app.run(host="0.0.0.0", port=port)

# Pyrogram Client
app = Client(
    "video_downloader_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN
)

# ফোর্স জয়েন চেক
async def check_force_join(client, user_id):
    try:
        member = await client.get_chat_member(FORCE_JOIN_CHANNEL, user_id)
        if member.status.name in ["OWNER", "ADMINISTRATOR", "MEMBER"]:
            return True
    except Exception:
        pass
    return False

# ৫ মিনিট পর মেসেজ ডিলিট করার ফাংশন
async def auto_delete_messages(messages, delay=300):
    await asyncio.sleep(delay)
    for msg in messages:
        try:
            await msg.delete()
        except Exception:
            pass

@app.on_message(filters.command("start"))
async def start_command(client: Client, message: Message):
    user_id = message.from_user.id
    if not await check_force_join(client, user_id):
        keyboard = InlineKeyboardMarkup([
            [InlineKeyboardButton("📢 Join Channel", url=f"https://t.me/{FORCE_JOIN_CHANNEL.replace('@', '')}")],
            [InlineKeyboardButton("🔄 Check Again", callback_data="check_join")]
        ])
        await message.reply_text(
            "⚠️ বটটি ব্যবহার করতে হলে আমাদের অফিশিয়াল চ্যানেলে জয়েন করুন এবং আবার `/start` দিন।",
            reply_markup=keyboard
        )
        return

    await message.reply_text(
        "👋 স্বাগতম! আমাকে যেকোনো ভিডিওর লিংক দিন (YouTube, Facebook, Instagram ইত্যাদি)। আমি ২ জিবি পর্যন্ত ভিডিও ডাউনলোড করে দেব।"
    )

@app.on_callback_query(filters.regex("check_join"))
async def check_join_callback(client, callback_query):
    if await check_force_join(client, callback_query.from_user.id):
        await callback_query.message.edit_text("✅ ধন্যবাদ! এখন আপনার ভিডিওর লিংক পাঠান।")
    else:
        await callback_query.answer("❌ আপনি এখনো চ্যানেলে জয়েন করেননি!", show_alert=True)

@app.on_message(filters.text & ~filters.command(["start", "help", "stats", "cancel", "admin"]))
async def process_video(client: Client, message: Message):
    if not await check_force_join(client, message.from_user.id):
        await message.reply_text("⚠️ দয়া করে আগে `/start` দিয়ে চ্যানেলে জয়েন করুন।")
        return

    url = message.text.strip()
    if not url.startswith("http"):
        await message.reply_text("❌ সঠিক ভিডিও লিংক দিন।")
        return

    status_msg = await message.reply_text("🔍 লিংক অ্যানালাইসিস করা হচ্ছে...")

    ydl_opts = {
        'format': 'bestvideo[ext=mp4]+bestaudio[ext=m4a]/best[ext=mp4]/best',
        'outtmpl': 'downloads/%(id)s.%(ext)s',
        'max_filesize': 2147483648,  # 2GB Limit
        'merge_output_format': 'mp4',
    }

    os.makedirs("downloads", exist_ok=True)

    try:
        await status_msg.edit_text("📥 ভিডিও ডাউনলোড এবং FFmpeg প্রসেসিং চলছে...")
        
        loop = asyncio.get_event_loop()
        def download():
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                info = ydl.extract_info(url, download=True)
                return ydl.prepare_filename(info), info.get('title', 'Video')

        file_path, title = await loop.run_in_executor(None, download)

        await status_msg.edit_text("📤 গ্রুপে এবং ইনবক্সে আপলোড করা হচ্ছে...")

        caption = f"🎬 **{title}**\n🔗 [Source Link]({url})"

        # ১. Destination Group-এ স্থায়ীভাবে আপলোড
        await client.send_video(
            chat_id=DESTINATION_GROUP,
            video=file_path,
            caption=caption
        )

        # ২. User-এর ইনবক্সে আপলোড
        user_video = await client.send_video(
            chat_id=message.chat.id,
            video=file_path,
            caption=f"✅ **{title}**\n\n⏳ *নিরাপত্তার স্বার্থে এই ভিডিওটি ৫ মিনিট পর ইনবক্স থেকে অটো ডিলিট হয়ে যাবে।*"
        )

        # ৩. ৫ মিনিট (৩০০ সেকেন্ড) পর ইনবক্সের ভিডিও ও স্ট্যাটাস মেসেজ ডিলিট
        asyncio.create_task(auto_delete_messages([user_video, status_msg], delay=300))

        # সার্ভার থেকে ফাইল ডিলিট
        if os.path.exists(file_path):
            os.remove(file_path)

    except Exception as e:
        await status_msg.edit_text(f"❌ সমস্যা হয়েছে:\n`{str(e)}`")

if __name__ == "__main__":
    threading.Thread(target=run_web, daemon=True).start()
    print("Bot is starting...")
    app.run()
