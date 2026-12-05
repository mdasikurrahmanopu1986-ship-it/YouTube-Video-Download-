import asyncio
import ipaddress
import json
import logging
import os
import re
import shutil
import socket
import tempfile
import time
from pathlib import Path
from urllib.parse import urlparse

import yt_dlp
from telegram import (
    Update, InlineKeyboardButton, InlineKeyboardMarkup
)
from telegram.constants import ChatAction
from telegram.ext import (
    Application, CallbackQueryHandler, CommandHandler,
    ContextTypes, MessageHandler, filters
)

# ---------------- CONFIG ----------------
TOKEN = os.getenv("BOT_TOKEN", "8852814121:AAHWGLiIhvB59U-Lp0DArUxMKZdt9oN5_wc").strip()
ADMIN_IDS = {int(x) for x in os.getenv("ADMIN_IDS", "7286533997").split(",") if x.strip().isdigit()}
FORCE_JOIN_CHANNELS = [x.strip() for x in os.getenv("FORCE_JOIN_CHANNELS", "@video_downloader_bot_official").split(",") if x.strip()]
# Fixed for Render: use relative path (writable). Override with DATA_DIR env if needed.
DATA_DIR = Path(os.getenv("DATA_DIR", "data"))
MAX_FILE_MB = int(os.getenv("MAX_FILE_MB", "500"))
MAX_DURATION_MINUTES = int(os.getenv("MAX_DURATION_MINUTES", "180"))
DOWNLOAD_TIMEOUT = int(os.getenv("DOWNLOAD_TIMEOUT", "900"))
MAX_CONCURRENT_DOWNLOADS = int(os.getenv("MAX_CONCURRENT_DOWNLOADS", "5"))  # lowered from 2000
DESTINATION_GROUP = os.getenv(
    "DESTINATION_GROUP", "@video_downloader_group_official"
).strip()
PRIVATE_DELETE_SECONDS = max(60, int(os.getenv("PRIVATE_DELETE_SECONDS", "300")))
APP_VERSION = "2.1.1"

DATA_DIR.mkdir(parents=True, exist_ok=True)
STATS_PATH = DATA_DIR / "user_stats.json"
VERSION_PATH = DATA_DIR / "last_notified_version.txt"
LOG_PATH = DATA_DIR / "bot.log"

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(message)s",
    handlers=[logging.FileHandler(LOG_PATH), logging.StreamHandler()]
)
log = logging.getLogger("premium-video-bot")
download_semaphore = asyncio.Semaphore(MAX_CONCURRENT_DOWNLOADS)
pending = {}

def load_stats():
    try:
        return json.loads(STATS_PATH.read_text("utf-8"))
    except Exception:
        return {"users": {}, "downloads": 0, "referrals": {}}

stats = load_stats()

def save_stats():
    tmp = STATS_PATH.with_suffix(".tmp")
    tmp.write_text(json.dumps(stats, ensure_ascii=False, indent=2), "utf-8")
    tmp.replace(STATS_PATH)

def safe_public_url(raw: str) -> bool:
    """Allow public HTTP(S) hosts only; reject localhost/private/reserved IP targets."""
    try:
        p = urlparse(raw.strip())
        if p.scheme not in ("http", "https") or not p.hostname or p.username or p.password:
            return False
        host = p.hostname.lower().rstrip(".")
        if host == "localhost" or host.endswith((".localhost", ".local", ".internal")):
            return False
        infos = socket.getaddrinfo(host, None, type=socket.SOCK_STREAM)
        for info in infos:
            ip = ipaddress.ip_address(info[4][0])
            if not ip.is_global:
                return False
        return True
    except Exception:
        return False

def fmt_bytes(n):
    if not n:
        return "Unknown"
    value = float(n)
    for unit in ("B", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"

def fmt_time(seconds):
    if seconds is None:
        return "Calculating..."
    seconds = max(0, int(seconds))
    h, rem = divmod(seconds, 3600)
    m, s = divmod(rem, 60)
    return f"{h:02d}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"

def bar(percent, width=12):
    p = max(0, min(100, percent))
    filled = int(width * p / 100)
    return "▰" * filled + "▱" * (width - filled)

def quality_keyboard(user_id):
    rows = [
        [InlineKeyboardButton("🎬 Best available", callback_data=f"q:{user_id}:best")],
        [
            InlineKeyboardButton("1080p", callback_data=f"q:{user_id}:1080"),
            InlineKeyboardButton("720p", callback_data=f"q:{user_id}:720"),
        ],
        [
            InlineKeyboardButton("480p", callback_data=f"q:{user_id}:480"),
            InlineKeyboardButton("360p", callback_data=f"q:{user_id}:360"),
        ],
        [InlineKeyboardButton("🎵 Audio only", callback_data=f"q:{user_id}:audio")],
        [InlineKeyboardButton("✖ Cancel", callback_data=f"q:{user_id}:cancel")],
    ]
    return InlineKeyboardMarkup(rows)

async def joined(context, user_id):
    for channel in FORCE_JOIN_CHANNELS:
        try:
            member = await context.bot.get_chat_member(channel, user_id)
            if member.status in ("left", "kicked"):
                return False
        except Exception:
            return False
    return True

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    stats.setdefault("users", {}).setdefault(str(user.id), {
        "name": user.full_name, "downloads": 0, "joined": int(time.time())
    })
    args = context.args
    if args and args[0].startswith("ref_"):
        ref_id = args[0][4:]
        if ref_id.isdigit() and int(ref_id) != user.id:
            stats.setdefault("referrals", {}).setdefault(str(user.id), ref_id)
    save_stats()
    if not await joined(context, user.id):
        await update.message.reply_text(
            "🔒 বট ব্যবহার করতে আগে এই চ্যানেলগুলোতে Join করুন:\n" +
            "\n".join(FORCE_JOIN_CHANNELS) + "\nতারপর /start দিন।"
        )
        return
    me = await context.bot.get_me()
    referral = f"https://t.me/{me.username}?start=ref_{user.id}"
    await update.message.reply_text(
        "✨ PREMIUM VIDEO DOWNLOADER\n\n"
        "একটি public video URL পাঠান। এরপর quality বেছে নিতে পারবেন।\n\n"
        "🎞 Quality: Best / 1080p / 720p / 480p / 360p\n"
        "⚡ Live speed, progress ও ETA\n"
        "🎵 Audio-only option\n"
        "🧹 Auto cleanup\n\n"
        f"🔗 Your referral link:\n{referral}\n\n"
        "Commands: /help /stats"
    )

async def help_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.message.reply_text(
        "📘 HOW TO USE\n"
        "1. /start দিন\n2. Public video URL পাঠান\n3. Quality নির্বাচন করুন\n"
        "4. Download শেষ হলে Telegram-এ ফাইল পাবেন\n\n"
        "Commands: /start /help /stats /cancel\n\n"
        "নোট: 1080p বা অন্য quality তখনই পাওয়া যাবে যখন source সেটি সরবরাহ করে। "
        "Private, paywalled, DRM-protected বা access-control এড়ানো হয় না। "
        "শুধু নিজের বা অনুমতিপ্রাপ্ত media ডাউনলোড করুন।"
    )

async def stats_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    item = stats.get("users", {}).get(str(update.effective_user.id), {})
    referrals = sum(1 for v in stats.get("referrals", {}).values() if v == str(update.effective_user.id))
    await update.message.reply_text(
        f"📊 YOUR STATS\nDownloads: {item.get('downloads', 0)}\nReferrals: {referrals}"
    )

async def cancel_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    pending.pop(update.effective_user.id, None)
    await update.message.reply_text("চলমান quality selection বাতিল করা হয়েছে। চলমান download হলে সেটি শেষ হতে পারে।")

async def admin_cmd(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    await update.message.reply_text(
        "🛠 ADMIN PANEL\n"
        "/admin_stats — Bot statistics\n"
        "/broadcast <message> — Broadcast to registered users"
    )

async def admin_stats(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    await update.message.reply_text(
        f"Users: {len(stats.get('users', {}))}\n"
        f"Downloads: {stats.get('downloads', 0)}\n"
        f"Referrals: {len(stats.get('referrals', {}))}\n"
        f"Version: {APP_VERSION}"
    )

async def broadcast(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if update.effective_user.id not in ADMIN_IDS:
        return
    message = " ".join(context.args).strip()
    if not message:
        await update.message.reply_text("Usage: /broadcast message")
        return
    sent = failed = 0
    for uid in list(stats.get("users", {})):
        try:
            await context.bot.send_message(int(uid), message)
            sent += 1
            await asyncio.sleep(0.04)
        except Exception:
            failed += 1
    await update.message.reply_text(f"Broadcast finished. Sent: {sent}; failed: {failed}")

def extract_info(url):
    opts = {
        "quiet": True, "no_warnings": True, "noplaylist": True,
        "skip_download": True, "socket_timeout": 20, "retries": 2,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        return ydl.extract_info(url, download=False)

def quality_format(quality):
    if quality == "audio":
        return "bestaudio/best"
    if quality == "best":
        return "bestvideo*+bestaudio/best"
    height = int(quality)
    return (
        f"bestvideo[height<={height}]+bestaudio/"
        f"best[height<={height}]/best"
    )

def download_video(url, quality, folder, loop, status_message):
    last_update = [0.0]
    frame_index = [0]
    frames = ("◐", "◓", "◑", "◒")

    def hook(d):
        now = time.time()
        if now - last_update[0] < 0.9 and d.get("status") == "downloading":
            return
        last_update[0] = now
        frame = frames[frame_index[0] % len(frames)]
        frame_index[0] += 1

        if d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes", 0)
            pct = (done / total * 100) if total else 0
            speed = d.get("speed")
            eta = d.get("eta")
            line = (
                f"{frame} PREMIUM DOWNLOAD IN PROGRESS {frame}\n"
                f"{bar(pct, width=18)} {pct:.1f}%\n"
                f"⚡ Speed: {fmt_bytes(speed)}/s\n"
                f"⏳ ETA: {fmt_time(eta)}\n"
                f"📦 {fmt_bytes(done)} / {fmt_bytes(total)}\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "🚀 Media is being fetched..."
            )
        elif d.get("status") == "finished":
            line = (
                "🧩 PROCESSING MEDIA\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "🔧 Merging/remuxing with FFmpeg..."
            )
        else:
            return
        asyncio.run_coroutine_threadsafe(edit_status(status_message, line), loop)

    opts = {
        "outtmpl": str(folder / "%(title).90s [%(id)s].%(ext)s"),
        "format": quality_format(quality),
        "merge_output_format": "mp4",
        "noplaylist": True,
        "max_filesize": MAX_FILE_MB * 1024 * 1024,
        "socket_timeout": 25,
        "retries": 3,
        "fragment_retries": 3,
        "continuedl": True,
        "quiet": True,
        "no_warnings": True,
        "progress_hooks": [hook],
        "restrictfilenames": True,
        "writethumbnail": False,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        info = ydl.extract_info(url, download=True)
        # Fixed: result was undefined. Filename is not strictly needed here
        # because later code scans the folder for the downloaded file.
    return True

async def edit_status(message, text):
    try:
        await message.edit_text(text)
    except Exception:
        pass

async def receive_url(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user = update.effective_user
    if not await joined(context, user.id):
        await update.message.reply_text("🔒 আগে Force Join channel-এ Join করুন, তারপর /start দিন।")
        return
    text = update.message.text or ""
    match = re.search(r"https?://\S+", text)
    if not match:
        return
    url = match.group(0).rstrip(").,!?]")
    if not safe_public_url(url):
        await update.message.reply_text("❌ নিরাপদ public HTTP/HTTPS URL দিন।")
        return
    wait = await update.message.reply_text("🔎 Link check করছি... একটু অপেক্ষা করুন।")
    try:
        info = await asyncio.wait_for(asyncio.to_thread(extract_info, url), timeout=60)
        if not info:
            raise RuntimeError("No media information")
        duration = info.get("duration")
        if duration and duration > MAX_DURATION_MINUTES * 60:
            await edit_status(wait, f"⛔ Video duration limit {MAX_DURATION_MINUTES} minutes।")
            return
        formats = info.get("formats") or []
        heights = sorted({f.get("height") for f in formats if f.get("height")}, reverse=True)
        title = (info.get("title") or "Media")[:80]
        duration_text = fmt_time(duration) if duration else "Unknown"
        max_height = f"{max(heights)}p" if heights else "Not reported"
        pending[user.id] = {"url": url, "title": title, "chat_id": update.effective_chat.id}
        await edit_status(
            wait,
            f"🎬 {title}\n⏱ Duration: {duration_text}\n📺 Highest source quality: {max_height}\n\nআপনার পছন্দের quality নির্বাচন করুন:"
        )
        await update.message.reply_text(
            "⚙️ SELECT VIDEO QUALITY",
            reply_markup=quality_keyboard(user.id)
        )
    except Exception as e:
        log.info("Metadata failed: %s", e)
        await edit_status(wait, "⚠️ এই লিংকের তথ্য পড়া যায়নি। Source unsupported, private, অথবা সাময়িকভাবে unavailable হতে পারে।")

async def quality_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    try:
        _, owner, quality = query.data.split(":", 2)
        owner_id = int(owner)
    except Exception:
        return
    if query.from_user.id != owner_id:
        await query.answer("এটি অন্য user-এর request।", show_alert=True)
        return
    if quality == "cancel":
        pending.pop(owner_id, None)
        await query.edit_message_text("❎ Cancelled.")
        return
    job = pending.pop(owner_id, None)
    if not job:
        await query.edit_message_text("⌛ Request expired. URL আবার পাঠান।")
        return
    await query.edit_message_text(f"🚀 Starting {quality.upper()} download...")
    status = await context.bot.send_message(job["chat_id"], "⏳ Queue-তে রাখা হয়েছে...")
    asyncio.create_task(run_download(context, owner_id, job, quality, status))

async def delete_private_copy_later(context, chat_id, message_id, status_message):
    """Delete only the private-chat copy and status after the configured delay."""
    await asyncio.sleep(PRIVATE_DELETE_SECONDS)
    try:
        await context.bot.delete_message(chat_id=chat_id, message_id=message_id)
    except Exception as exc:
        log.info("Private media auto-delete skipped: %s", exc)
    try:
        await context.bot.delete_message(
            chat_id=status_message.chat_id,
            message_id=status_message.message_id
        )
    except Exception as exc:
        log.info("Status auto-delete skipped: %s", exc)


async def delete_status_later(status_message):
    await asyncio.sleep(PRIVATE_DELETE_SECONDS)
    try:
        await status_message.delete()
    except Exception:
        pass


async def run_download(context, user_id, job, quality, status):
    async with download_semaphore:
        folder = Path(tempfile.mkdtemp(prefix="premium_tg_"))
        try:
            await edit_status(status, "🔗 Connecting to source...")
            loop = asyncio.get_running_loop()
            await asyncio.wait_for(
                asyncio.to_thread(download_video, job["url"], quality, folder, loop, status),
                timeout=DOWNLOAD_TIMEOUT
            )
            candidates = [
                p for p in folder.rglob("*")
                if p.is_file() and p.suffix.lower() in {
                    ".mp4", ".mkv", ".webm", ".mov", ".m4v", ".mp3", ".m4a", ".opus"
                }
            ]
            if not candidates:
                # yt-dlp may produce a filename with a different extension.
                candidates = [p for p in folder.rglob("*") if p.is_file()]
            if not candidates:
                raise RuntimeError("Downloaded file not found")
            media = max(candidates, key=lambda p: p.stat().st_size)
            size = media.stat().st_size
            if size > MAX_FILE_MB * 1024 * 1024:
                raise RuntimeError(f"File is {fmt_bytes(size)}; configured limit is {MAX_FILE_MB} MB")
            await edit_status(
                status,
                "📤 SENDING TO GROUP ARCHIVE\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                f"🎞 {job['title'][:70]}\n"
                f"📦 Size: {fmt_bytes(size)}\n"
                "⏳ Uploading to the group first..."
            )
            await context.bot.send_chat_action(DESTINATION_GROUP, ChatAction.UPLOAD_VIDEO)

            # First upload to the group. This message is intentionally retained there.
            with media.open("rb") as f:
                if quality == "audio" or media.suffix.lower() in {".mp3", ".m4a", ".opus"}:
                    group_message = await context.bot.send_audio(
                        chat_id=DESTINATION_GROUP,
                        audio=f,
                        title=job["title"][:64],
                        caption=f"✨ {job['title']}"[:900],
                        read_timeout=180,
                        write_timeout=180
                    )
                elif media.suffix.lower() in {".mp4", ".mov", ".m4v", ".webm"}:
                    group_message = await context.bot.send_video(
                        chat_id=DESTINATION_GROUP,
                        video=f,
                        caption=f"✨ {job['title']}"[:900],
                        supports_streaming=True,
                        read_timeout=180,
                        write_timeout=180
                    )
                else:
                    group_message = await context.bot.send_document(
                        chat_id=DESTINATION_GROUP,
                        document=f,
                        caption=job["title"][:900],
                        read_timeout=180,
                        write_timeout=180
                    )

            await edit_status(
                status,
                "✅ GROUP ARCHIVE COMPLETE\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "📨 Sending a private copy to your inbox..."
            )

            # Copy the already archived group post into the user's private chat.
            # Deleting this copy later does not affect the original group post.
            private_copy = await context.bot.copy_message(
                chat_id=job["chat_id"],
                from_chat_id=DESTINATION_GROUP,
                message_id=group_message.message_id
            )

            stats["downloads"] = stats.get("downloads", 0) + 1
            user = stats.setdefault("users", {}).setdefault(
                str(user_id), {"name": "User", "downloads": 0}
            )
            user["downloads"] = user.get("downloads", 0) + 1
            save_stats()

            await edit_status(
                status,
                "🎉 DOWNLOAD COMPLETE!\n"
                "━━━━━━━━━━━━━━━━━━━━\n"
                "✅ Video saved in the group archive.\n"
                f"🧹 Your private copy will be deleted in {PRIVATE_DELETE_SECONDS // 60} minutes.\n"
                "📌 The group copy is not auto-deleted by this bot."
            )
            asyncio.create_task(
                delete_private_copy_later(
                    context, job["chat_id"], private_copy.message_id, status
                )
            )
        except asyncio.TimeoutError:
            await edit_status(status, "⏱️ Timeout: source slow বা download limit অতিক্রম করেছে। পরে আবার চেষ্টা করুন।")
            asyncio.create_task(delete_status_later(status))
        except Exception as e:
            log.exception("Download/upload failed")
            msg = str(e)
            await edit_status(
                status,
                f"❌ কাজটি সম্পন্ন হয়নি।\n{msg[:250]}\n\n"
                "গ্রুপে upload সফল হয়ে থাকলে সেখানে ভিডিওটি থাকবে।"
            )
            asyncio.create_task(delete_status_later(status))
        finally:
            shutil.rmtree(folder, ignore_errors=True)

async def post_init(app: Application):
    old = VERSION_PATH.read_text("utf-8").strip() if VERSION_PATH.exists() else ""
    if old != APP_VERSION:
        VERSION_PATH.write_text(APP_VERSION, "utf-8")
        log.info("Version update: %s -> %s", old or "first run", APP_VERSION)
    me = await app.bot.get_me()
    log.info("Premium downloader started: @%s | archive=%s", me.username, DESTINATION_GROUP)

def main():
    if not TOKEN:
        raise RuntimeError("BOT_TOKEN environment variable is missing.")
    app = Application.builder().token(TOKEN).post_init(post_init).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(CommandHandler("help", help_cmd))
    app.add_handler(CommandHandler("stats", stats_cmd))
    app.add_handler(CommandHandler("cancel", cancel_cmd))
    app.add_handler(CommandHandler("admin", admin_cmd))
    app.add_handler(CommandHandler("admin_stats", admin_stats))
    app.add_handler(CommandHandler("broadcast", broadcast))
    app.add_handler(CallbackQueryHandler(quality_callback, pattern=r"^q:"))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, receive_url))
    log.info("Starting long polling...")

    # Python 3.14 no longer implicitly creates a current event loop.
    # Explicitly create and install one before PTB 21.x calls get_event_loop().
    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        app.run_polling(
            drop_pending_updates=True,
            close_loop=False,
        )
    finally:
        try:
            if not loop.is_closed():
                loop.close()
        finally:
            asyncio.set_event_loop(None)

if __name__ == "__main__":
    main()
