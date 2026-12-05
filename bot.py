import os
from pyrogram import Client, filters
from pyrogram.types import Message

# আপনার দেওয়া ক্রেডেনশিয়ালস
API_ID = 38135836
API_HASH = "74e3f8616bf58834e57f5f671bc7b263"
BOT_TOKEN = "8852814121:AAHWGLiIhvB59U-Lp0DArUxMKZdt9oN5_wc"  # এখানে আপনার বটের টোকেন দিন

app = Client(
    "video_downloader_bot",
    api_id=API_ID,
    api_hash=API_HASH,
    bot_token=BOT_TOKEN
)

@app.on_message(filters.command("start"))
async def start_command(client: Client, message: Message):
    await message.reply_text(
        "স্বাগতম! আমাকে যেকোনো ভিডিওর লিংক দিন অথবা ফাইল পাঠান। আমি এটি ডাউনলোড করে প্রসেস করতে পারব।"
    )

@app.on_message(filters.video | filters.document)
async def handle_video(client: Client, message: Message):
    # বড় ভিডিও ডাউনলোড এবং আপলোড হ্যান্ডেল করার জন্য
    status_msg = await message.reply_text("📥 ভিডিও ডাউনলোড শুরু হচ্ছে...")
    
    try:
        # ফাইল ডাউনলোড করা
        file_path = await message.download(
            progress=download_progress,
            progress_args=(status_msg, "ডাউনলোড হচ্ছে")
        )
        
        await status_msg.edit_text("📤 টেলিগ্রামে আপলোড করা হচ্ছে...")
        
        # ফাইল আবার আপলোড করা বা গ্রুপে পাঠানো
        await client.send_video(
            chat_id=message.chat.id,
            video=file_path,
            caption="আপনার কাঙ্ক্ষিত বড় ভিডিওটি সফলভাবে প্রসেস করা হয়েছে!",
            progress=download_progress,
            progress_args=(status_msg, "আপলোড হচ্ছে")
        )
        
        # লোকাল ফাইল মুছে ফেলা সার্ভার স্পেস বাঁচানোর জন্য
        if os.path=exists(file_path):
            os.remove(file_path)
            
        await status_msg.delete()
        
    except Exception as e:
        await status_msg.edit_text(shutil_error_message(e))

def download_progress(current, total, message, action):
    # প্রোগ্রেস বার আপডেট করার ফাংশন
    percentage = (current * 100) / total
    # স্প্যাম এড়াতে নির্দিষ্ট ইন্টারভালে আপডেট করা যেতে পারে
    try:
        # মেসেজ এডিট কোড
        pass
    except Exception:
        pass

def shutil_error_message(e):
    return f"ত্রুটি দেখা দিয়েছে: {str(e)}"

if __name__ == "__main__":
    print("বট চালু হচ্ছে...")
    app.run()
