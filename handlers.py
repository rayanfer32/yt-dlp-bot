import os
import re
import time
import uuid
from pyrogram import Client, filters
from pyrogram.errors import FloodWait, MessageNotModified
from pyrogram.types import (
    InlineKeyboardMarkup,
    InlineKeyboardButton,
)
from config import is_user_allowed, MAX_PROXY_ATTEMPTS
from utils import clean_filename, format_size, make_progress_bar
from proxies import add_proxy, remove_proxy, list_proxies, redact_proxy
from state import (
    links_store,
    active_tasks,
    retry_downloads,
    pending_renames,
    submit_task,
    get_user_mode,
    set_user_mode,
)
from downloader import (
    process_link,
    update_format_selector,
    start_download_from_retry,
    run_download_task,
    send_local_file,
    TELEGRAM_MAX_UPLOAD,
)
from logger import setup_logger

logger = setup_logger("handlers")


def handle_start(client, message):
    user_id = message.from_user.id if message.from_user else message.chat.id
    logger.info(f"User {user_id} in chat {message.chat.id} sent /start")
    if not is_user_allowed(user_id):
        logger.warning(f"Unauthorized access attempt by user {user_id}")
        return message.reply_text("You are not allowed to use this bot.", quote=True)
    message.reply_text(
        "👋 Send me any video link or direct download URL to get started!\n\n"
        "💡 **Tip:** Use `/mode` to switch between **⚡ Stream Mode** (parallel download & upload) and **📥 Normal Mode**.\n\n"
        "📁 `/getfile <absolute path>` — upload a file that is already on the server.\n"
        "🌐 `/proxy` — manage the yt-dlp proxy list (`add`, `remove`, `list`).",
        quote=True
    )


def handle_caption(client, message):
    user_id = message.from_user.id if message.from_user else message.chat.id
    if not is_user_allowed(user_id):
        return

    reply = message.reply_to_message
    if not reply:
        info_msg = message.reply_text("⚠️ Please reply to a video message with `/caption <new caption>`.", quote=True)
        time.sleep(3)
        try:
            info_msg.delete()
            message.delete()
        except Exception:
            pass
        return

    if not (reply.video or reply.document or reply.audio or reply.animation or reply.photo):
        info_msg = message.reply_text("⚠️ The replied message does not contain a video or media file.", quote=True)
        time.sleep(3)
        try:
            info_msg.delete()
            message.delete()
        except Exception:
            pass
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        info_msg = message.reply_text("⚠️ Please provide the new caption. Usage: `/caption <new caption>`", quote=True)
        time.sleep(3)
        try:
            info_msg.delete()
            message.delete()
        except Exception:
            pass
        return

    new_caption = parts[1].strip()
    logger.info(f"User {user_id} updating caption on message {reply.id} to '{new_caption[:40]}...'")

    try:
        reply.edit_caption(new_caption)
        confirm_msg = message.reply_text("✅ Caption updated!", quote=True)
        time.sleep(3)
        try:
            confirm_msg.delete()
            message.delete()
        except Exception:
            pass
    except Exception as e:
        logger.error(f"Failed to update caption: {e}", exc_info=True)
        err_msg = message.reply_text(f"❌ Failed to update caption: {e}", quote=True)
        time.sleep(4)
        try:
            err_msg.delete()
            message.delete()
        except Exception:
            pass


def handle_mode(client, message):
    user_id = message.from_user.id if message.from_user else message.chat.id
    if not is_user_allowed(user_id):
        return

    logger.info(f"User {user_id} called /mode with text: '{message.text}'")
    parts = message.text.split(maxsplit=1)
    if len(parts) > 1:
        arg = parts[1].strip().lower()
        if arg in ["stream", "pipe", "packet", "parallel"]:
            set_user_mode(user_id, "stream")
            logger.info(f"User {user_id} set mode to stream via command")
            return message.reply_text("✅ Mode set to ⚡ **Stream Mode** (Parallel download & upload).", quote=True)
        elif arg in ["normal", "standard", "sequential"]:
            set_user_mode(user_id, "normal")
            logger.info(f"User {user_id} set mode to normal via command")
            return message.reply_text("✅ Mode set to 📥 **Normal Mode** (Sequential download then upload).", quote=True)
        else:
            return message.reply_text("⚠️ Unknown mode. Usage: `/mode stream` or `/mode normal`.", quote=True)

    current_mode = get_user_mode(user_id)
    mode_desc = (
        "⚡ **Stream Mode (Parallel)**\n_Packets upload to Telegram in real-time as they download._"
        if current_mode == "stream"
        else "📥 **Normal Mode (Sequential)**\n_Downloads the complete file first, then uploads to Telegram._"
    )

    markup = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ Stream Mode" + (" (Active)" if current_mode == "stream" else ""), callback_data="set_mode:stream"),
            InlineKeyboardButton("📥 Normal Mode" + (" (Active)" if current_mode == "normal" else ""), callback_data="set_mode:normal")
        ],
        [InlineKeyboardButton("❌ Dismiss", callback_data="dismiss")]
    ])

    message.reply_text(
        f"⚙️ **Download & Upload Mode Settings**\n\n"
        f"Current: {mode_desc}\n\n"
        f"Tap an option below to switch, or use `/mode stream` / `/mode normal`:",
        reply_markup=markup,
        quote=True
    )


def handle_link(client, message):
    chat_id = message.chat.id
    user_id = message.from_user.id if message.from_user else chat_id

    # Never treat a command (e.g. /proxy add http://host:port) as a media link
    if (message.text or "").lstrip().startswith("/"):
        return

    if not is_user_allowed(user_id):
        logger.warning(f"Unauthorized link receipt from user {user_id}")
        return

    # Clear any pending rename if user sends a new link
    pending_renames.pop(user_id, None)

    link_match = re.search(r'https?://[^\s]+', message.text)
    link = link_match.group(0) if link_match else message.text.strip()
    logger.info(f"User {user_id} in chat {chat_id} submitted link: {link}")
    wait_msg = message.reply_text("🔍 Fetching video info...", quote=True)
    process_link(client, chat_id, link, wait_msg, user_id=user_id)


def handle_callback(client, callback_query):
    try:
        data = callback_query.data
        chat_id = callback_query.message.chat.id
        user_id = callback_query.from_user.id if callback_query.from_user else chat_id

        logger.debug(f"Received callback query '{data}' from user {user_id} in chat {chat_id}")

        if not is_user_allowed(user_id):
            logger.warning(f"Unauthorized callback from user {user_id}")
            callback_query.answer("You are not authorized to use this bot.", show_alert=True)
            return

        if data.startswith("dismiss"):
            try:
                callback_query.message.delete()
            except Exception:
                pass
            callback_query.answer("Dismissed.")
            return

        if data.startswith("set_mode:"):
            _, new_mode = data.split(":", 1)
            set_user_mode(user_id, new_mode)
            mode_label = "⚡ Stream Mode (Parallel)" if new_mode == "stream" else "📥 Normal Mode (Sequential)"
            logger.info(f"User {user_id} updated default mode to {new_mode}")
            callback_query.answer(f"Switched to {mode_label}!")
            try:
                callback_query.message.edit_text(
                    f"✅ **Mode updated to:** `{mode_label}`\n\nYour future downloads will use this mode."
                )
            except Exception:
                pass
            return

        if data.startswith("toggle_mode:"):
            _, link_id = data.split(":", 1)
            current = get_user_mode(user_id)
            next_mode = "normal" if current == "stream" else "stream"
            set_user_mode(user_id, next_mode)
            mode_label = "⚡ Stream Mode" if next_mode == "stream" else "📥 Normal Mode"
            logger.info(f"User {user_id} toggled per-link mode to {next_mode} for link_id {link_id}")
            callback_query.answer(f"Switched to {mode_label}!")
            update_format_selector(client, chat_id, callback_query.message.id, link_id, user_id=user_id)
            return

        if data.startswith("retry_link:"):
            _, link_id = data.split(":", 1)
            link_info = links_store.get(link_id)
            if not link_info or not link_info.get("link"):
                callback_query.answer("⚠️ Session expired. Please send the link again.", show_alert=True)
                return

            logger.info(f"User {user_id} retrying link fetch for link_id {link_id}")
            callback_query.answer("🔄 Retrying...")
            try:
                callback_query.message.edit_text("🔍 Retrying: Fetching video info...")
            except Exception:
                pass

            process_link(client, chat_id, link_info["link"], callback_query.message, link_id=link_id, user_id=user_id)
            return

        if data.startswith("rename:"):
            _, link_id = data.split(":", 1)
            link_info = links_store.get(link_id)
            if not link_info:
                callback_query.answer("⚠️ Session expired. Please send the link again.", show_alert=True)
                return

            callback_query.answer()
            current_title = link_info.get("title", "Video")
            prompt_msg = callback_query.message.reply_text(
                f"✏️ **Current name:** `{current_title}`\n\n"
                f"Send me the new title/filename for this download, or send `/cancel` to abort.",
                quote=True
            )
            pending_renames[user_id] = {
                "link_id": link_id,
                "retry_id": None,
                "prompt_msg_id": prompt_msg.id,
                "chat_id": chat_id,
                "message_id": callback_query.message.id
            }
            logger.info(f"User {user_id} requested rename for link_id {link_id}")
            return

        if data.startswith("rename_dl:"):
            _, retry_id = data.split(":", 1)
            retry_info = retry_downloads.get(retry_id)
            if not retry_info:
                callback_query.answer("⚠️ Session expired. Please send the link again.", show_alert=True)
                return

            callback_query.answer()
            current_title = retry_info.get("title", "Video")
            prompt_msg = callback_query.message.reply_text(
                f"✏️ **Current name:** `{current_title}`\n\n"
                f"Send me the new title/filename for this retry download, or send `/cancel` to abort.",
                quote=True
            )
            pending_renames[user_id] = {
                "link_id": None,
                "retry_id": retry_id,
                "prompt_msg_id": prompt_msg.id,
                "chat_id": chat_id,
                "message_id": callback_query.message.id
            }
            logger.info(f"User {user_id} requested rename for retry_id {retry_id}")
            return

        if data.startswith("retry_dl:"):
            _, retry_id = data.split(":", 1)
            retry_info = retry_downloads.get(retry_id)
            if not retry_info:
                callback_query.answer("⚠️ Session expired. Please send the link again.", show_alert=True)
                return

            logger.info(f"User {user_id} retrying download for retry_id {retry_id}")
            callback_query.answer("🔄 Retrying download...")
            start_download_from_retry(client, chat_id, retry_id, callback_query.message, user_id=user_id)
            return

        if data.startswith("cancel:"):
            _, task_id = data.split(":", 1)
            task = active_tasks.get(task_id)
            if task:
                task["cancelled"] = True
                logger.info(f"User {user_id} marked task {task_id} as cancelled")
                callback_query.answer("Download cancelled.")
                try:
                    callback_query.message.edit_text(f"🚫 **Download cancelled by user.**\n`{task.get('title', 'Video')}`")
                except Exception as e:
                    logger.debug(f"Cancel edit notice: {e}")
            else:
                callback_query.answer("Download not found or already finished.", show_alert=True)
            return

        if data.startswith("dl:"):
            try:
                _, link_id, idx_str = data.split(":", 2)
                idx = int(idx_str)
            except Exception:
                callback_query.answer("Invalid request.", show_alert=True)
                return

            link_info = links_store.get(link_id)
            if not link_info or idx >= len(link_info["formats"]):
                callback_query.answer("⚠️ Session expired. Please send the link again.", show_alert=True)
                return

            btn_text, format_id = link_info["formats"][idx]
            link = link_info["link"]
            title = link_info["title"]

            callback_query.answer(f"Starting {btn_text}...")

            # Create unique task for this download
            task_id = uuid.uuid4().hex[:8]
            task_folder = f"downloads/{chat_id}/{task_id}"
            os.makedirs(task_folder, exist_ok=True)

            active_tasks[task_id] = {
                "cancelled": False,
                "title": title,
                "chat_id": chat_id,
                "folder": task_folder
            }

            cancel_markup = InlineKeyboardMarkup([[
                InlineKeyboardButton("❌ Cancel Download", callback_data=f"cancel:{task_id}")
            ]])

            status_msg = callback_query.message.reply_text(
                f"⏳ **Starting download:** {title[:40]}...\n`[□□□□□□□□□□]` **0.0%**",
                reply_markup=cancel_markup,
                quote=True
            )

            mode = get_user_mode(user_id)
            logger.info(
                f"[{task_id}] Submitting download task for '{title}' (format={format_id}, "
                f"mode={mode.upper()}, user={user_id})"
            )

            # Submit task to thread pool with crash logging
            submit_task(
                run_download_task,
                client,
                chat_id,
                task_id,
                link,
                format_id,
                title,
                task_folder,
                status_msg,
                link_id,
                user_id
            )

    except Exception as e:
        logger.exception(f"Unhandled exception in handle_callback: {e}")


def handle_rename(client, message):
    user_id = message.from_user.id if message.from_user else message.chat.id
    if not is_user_allowed(user_id):
        return

    parts = message.text.split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        message.reply_text(
            "ℹ️ **How to rename:**\n"
            "• Click the **✏️ Rename** button on any video message\n"
            "• Or reply to a video message with `/rename <new filename>`",
            quote=True
        )
        return

    new_name = clean_filename(parts[1].strip(), max_len=120)
    logger.info(f"User {user_id} invoked /rename with new_name='{new_name}'")

    if user_id in pending_renames:
        rename_info = pending_renames.pop(user_id)
        link_id = rename_info.get("link_id")
        retry_id = rename_info.get("retry_id")

        if link_id and link_id in links_store:
            links_store[link_id]["title"] = new_name
            chat_id = rename_info.get("chat_id")
            msg_id = rename_info.get("message_id")
            if chat_id and msg_id:
                update_format_selector(client, chat_id, msg_id, link_id, user_id=user_id)
            message.reply_text(f"✅ Filename updated to:\n`{new_name}`", quote=True)
            return

        if retry_id and retry_id in retry_downloads:
            retry_downloads[retry_id]["title"] = new_name
            message.reply_text(f"✅ Filename set to:\n`{new_name}`\n⏳ Retrying download...", quote=True)
            start_download_from_retry(client, message.chat.id, retry_id, user_id=user_id)
            return

    reply = message.reply_to_message
    if reply and reply.reply_markup and reply.reply_markup.inline_keyboard:
        for row in reply.reply_markup.inline_keyboard:
            for btn in row:
                if btn.callback_data:
                    if btn.callback_data.startswith("dl:") or btn.callback_data.startswith("rename:"):
                        link_id = btn.callback_data.split(":")[1]
                        if link_id in links_store:
                            links_store[link_id]["title"] = new_name
                            update_format_selector(client, reply.chat.id, reply.id, link_id, user_id=user_id)
                            message.reply_text(f"✅ Filename updated to:\n`{new_name}`", quote=True)
                            return
                    elif btn.callback_data.startswith("retry_dl:") or btn.callback_data.startswith("rename_dl:"):
                        retry_id = btn.callback_data.split(":")[1]
                        if retry_id in retry_downloads:
                            retry_downloads[retry_id]["title"] = new_name
                            message.reply_text(f"✅ Filename set to:\n`{new_name}`\n⏳ Retrying download...", quote=True)
                            start_download_from_retry(client, message.chat.id, retry_id, user_id=user_id)
                            return

    message.reply_text("⚠️ Could not find an active link to rename. Please click the **✏️ Rename** button on the video message.", quote=True)


def handle_text(client, message):
    user_id = message.from_user.id if message.from_user else message.chat.id
    if not is_user_allowed(user_id):
        return

    # Check for cancel
    if message.text.strip().lower() in ["/cancel", "cancel"]:
        if user_id in pending_renames:
            pending_renames.pop(user_id, None)
            message.reply_text("❌ Rename cancelled.", quote=True)
            logger.info(f"User {user_id} cancelled pending rename")
            return

    # If user is in pending renames, process the new filename
    if user_id in pending_renames:
        rename_info = pending_renames.pop(user_id)
        raw_text = message.text.strip()
        new_name = clean_filename(raw_text, max_len=120)
        logger.info(f"User {user_id} completed pending rename with '{new_name}'")

        link_id = rename_info.get("link_id")
        retry_id = rename_info.get("retry_id")

        if link_id and link_id in links_store:
            links_store[link_id]["title"] = new_name
            chat_id = rename_info.get("chat_id")
            msg_id = rename_info.get("message_id")
            if chat_id and msg_id:
                update_format_selector(client, chat_id, msg_id, link_id, user_id=user_id)
            message.reply_text(f"✅ Filename updated to:\n`{new_name}`", quote=True)
            return

        if retry_id and retry_id in retry_downloads:
            retry_downloads[retry_id]["title"] = new_name
            message.reply_text(f"✅ Filename set to:\n`{new_name}`\n⏳ Starting download...", quote=True)
            start_download_from_retry(client, message.chat.id, retry_id, user_id=user_id)
            return


def handle_proxy(client, message):
    """Manage the runtime yt-dlp proxy list: /proxy [list|add|remove] [value]."""
    user_id = message.from_user.id if message.from_user else message.chat.id
    if not is_user_allowed(user_id):
        logger.warning(f"Unauthorized /proxy attempt by user {user_id}")
        return

    parts = (message.text or "").split(maxsplit=2)
    sub = parts[1].strip().lower() if len(parts) > 1 else ""
    arg = parts[2].strip() if len(parts) > 2 else ""

    usage = (
        "ℹ️ **Proxy commands**\n"
        "`/proxy list` — show the list\n"
        "`/proxy add <proxy>` — add one\n"
        "`/proxy remove <index|proxy>` — remove one\n\n"
        "Examples:\n"
        "`/proxy add socks5://user:pass@1.2.3.4:1080`\n"
        "`/proxy add http://1.2.3.4:8080`"
    )

    if sub in ("", "list"):
        proxies = list_proxies()
        if not proxies:
            return message.reply_text(
                "ℹ️ **Proxy list is empty** — downloads go direct.\n\n"
                "Add one with `/proxy add socks5://user:pass@host:port`.",
                quote=True
            )
        lines = [f"`{idx}.` `{redact_proxy(p)}`" for idx, p in enumerate(proxies, start=1)]
        return message.reply_text(
            f"🌐 **yt-dlp proxy list** ({len(proxies)}):\n" + "\n".join(lines) +
            f"\n\n_Round-robin, up to {MAX_PROXY_ATTEMPTS} attempt(s), then direct._\n"
            "Remove one with `/proxy remove <index>`.",
            quote=True
        )

    if sub == "add":
        if not arg:
            return message.reply_text(
                "⚠️ Usage: `/proxy add <proxy>`\nExample: `/proxy add socks5://user:pass@1.2.3.4:1080`",
                quote=True
            )
        try:
            count = add_proxy(arg)
        except ValueError as e:
            return message.reply_text(f"❌ {e}", quote=True)
        except OSError as e:
            return message.reply_text(f"❌ Added in memory but could not save the proxy file: {e}", quote=True)
        logger.info(f"User {user_id} added proxy {redact_proxy(arg)}")
        noun = "entry" if count == 1 else "entries"
        return message.reply_text(f"✅ Proxy added. List now has {count} {noun}.", quote=True)

    if sub == "remove":
        if not arg:
            return message.reply_text("⚠️ Usage: `/proxy remove <index|proxy>`", quote=True)
        try:
            removed = remove_proxy(arg)
        except ValueError as e:
            return message.reply_text(f"❌ {e}", quote=True)
        except OSError as e:
            return message.reply_text(f"❌ Removed in memory but could not save the proxy file: {e}", quote=True)
        logger.info(f"User {user_id} removed proxy {redact_proxy(removed)}")
        return message.reply_text(
            f"✅ Removed `{redact_proxy(removed)}`. {len(list_proxies())} left.",
            quote=True
        )

    return message.reply_text(usage, quote=True)


def _send_local_file_task(client, chat_id, path, file_size, status_msg, user_id):
    """Upload a local file with a live progress bar. Never deletes the source."""
    task_id = f"getfile-{uuid.uuid4().hex[:6]}"
    name = os.path.basename(path)
    progress_state = {"last_update": 0.0}
    logger.info(f"[{task_id}] User {user_id} uploading local file '{path}' ({format_size(file_size)})")

    def progress(current, total):
        percent = (current / total * 100) if total else 0.0
        now = time.time()
        if progress_state["last_update"] != 0 and now - progress_state["last_update"] < 3.5 and current != total:
            return
        progress_state["last_update"] = now
        try:
            status_msg.edit_text(
                f"📤 **Uploading:** `{name}`\n"
                f"`[{make_progress_bar(percent)}]` **{percent:.1f}%**\n"
                f"`{format_size(current)} / {format_size(total)}`"
            )
        except MessageNotModified:
            pass
        except FloodWait as e:
            logger.warning(f"[{task_id}] FloodWait {e.value}s while editing progress")
            time.sleep(e.value)
        except Exception as e:
            logger.debug(f"[{task_id}] Progress edit skipped: {e}")

    try:
        send_local_file(
            client,
            chat_id,
            path,
            caption=name,
            progress=progress,
            task_id=task_id
        )
    except Exception as e:
        logger.error(f"[{task_id}] Failed to send '{path}': {e}", exc_info=True)
        try:
            status_msg.edit_text(f"❌ Failed to send `{name}`:\n`{e}`")
        except Exception:
            pass
        return

    try:
        status_msg.delete()
    except Exception as e:
        logger.debug(f"[{task_id}] Could not delete status message: {e}")
    logger.info(f"[{task_id}] Delivered '{path}' to chat {chat_id}")


def handle_getfile(client, message):
    """Upload a file already present on disk: /getfile /home/user/file.mp4"""
    user_id = message.from_user.id if message.from_user else message.chat.id
    if not is_user_allowed(user_id):
        logger.warning(f"Unauthorized /getfile attempt by user {user_id}")
        return

    parts = (message.text or "").split(maxsplit=1)
    if len(parts) < 2 or not parts[1].strip():
        return message.reply_text(
            "⚠️ Usage: `/getfile <absolute path>`\nExample: `/getfile /home/user/file.mp4`",
            quote=True
        )

    raw_path = parts[1].strip()
    if len(raw_path) > 1 and raw_path[0] == raw_path[-1] and raw_path[0] in "\"'`":
        raw_path = raw_path[1:-1]
    path = os.path.expanduser(raw_path)

    if not os.path.isabs(path):
        return message.reply_text(
            "⚠️ Please give an absolute path, e.g. `/getfile /home/user/file.mp4`.",
            quote=True
        )

    logger.info(f"User {user_id} requested local file: '{path}'")

    if not os.path.exists(path):
        return message.reply_text(f"❌ Path not found:\n`{path}`", quote=True)
    if os.path.isdir(path):
        return message.reply_text(f"❌ That is a directory, not a file:\n`{path}`", quote=True)
    if not os.path.isfile(path):
        return message.reply_text(f"❌ Not a regular file:\n`{path}`", quote=True)
    if not os.access(path, os.R_OK):
        return message.reply_text(f"❌ Permission denied reading:\n`{path}`", quote=True)

    try:
        file_size = os.path.getsize(path)
    except OSError as e:
        return message.reply_text(f"❌ Could not read file size: {e}", quote=True)

    if file_size == 0:
        return message.reply_text(f"❌ File is empty:\n`{path}`", quote=True)
    if file_size > TELEGRAM_MAX_UPLOAD:
        return message.reply_text(
            f"❌ File is too large to send as a bot ({format_size(file_size)} > 2 GB).",
            quote=True
        )

    status_msg = message.reply_text(
        f"📤 **Uploading:** `{os.path.basename(path)}`\n`[□□□□□□□□□□]` **0.0%**",
        quote=True
    )
    submit_task(
        _send_local_file_task,
        client,
        message.chat.id,
        path,
        file_size,
        status_msg,
        user_id
    )


def register_handlers(app: Client):
    logger.info("Registering bot message and callback query handlers...")
    app.on_message(filters.command("start"))(handle_start)
    app.on_message(filters.command("caption"))(handle_caption)
    app.on_message(filters.command("rename"))(handle_rename)
    app.on_message(filters.command("mode"))(handle_mode)
    app.on_message(filters.command("getfile"))(handle_getfile)
    app.on_message(filters.command("proxy"))(handle_proxy)
    app.on_message(filters.regex(r'https?://[^\s]+'))(handle_link)
    app.on_message(
        filters.text & ~filters.command(["start", "caption", "rename", "mode", "getfile", "proxy"])
    )(handle_text)
    app.on_callback_query()(handle_callback)
    logger.info("All handlers registered successfully.")
