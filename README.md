# 🎬 Telegram Video Downloader Bot

A fast, feature-rich Telegram video downloader bot powered by [Pyrogram](https://github.com/pyrogram/pyrogram) and [yt-dlp](https://github.com/yt-dlp/yt-dlp), with modern project and dependency management using [uv](https://docs.astral.sh/uv/).

---

## ✨ Features

- 🌐 **Massive Site Support**: Supports 1,000+ video platforms supported by `yt-dlp` (YouTube, Instagram, Twitter/X, TikTok, Reddit, Facebook, Vimeo, Twitch, etc.) as well as **direct media links** (`.mp4`, `.mkv`, etc.).
- 📊 **Real-Time Progress Indicators**:
  - Visual graphical progress bar (`[■■■■■□□□□□]`) for both **downloading** and **uploading**.
  - Displays live percentage, downloaded/total file size, transfer speed, and remaining ETA.
  - Smart throttling (3.5s interval) and rate-limit handling to avoid Telegram `FloodWait`.
  - Self-cleaning status message that updates in-place and removes itself once the video is delivered.
- ⚡ **Stream Mode (Parallel Packet Upload)**:
  - Download and upload packets of the file at the same time using a concurrent pipelined stream.
  - Slashes total delivery time nearly in half compared to traditional sequential transfer.
  - Dual real-time progress bars showing both download and upload progress and speeds simultaneously.
  - Automatically delivers media as video when possible, with graceful fallback to document format if video stream headers are incomplete.
  - Switch anytime via `/mode stream`, `/mode normal`, `/mode`, or with the interactive toggle button on format messages.
- 🎛️ **Resolution & Format Selector**:
  - Parses video formats and presents interactive buttons for available resolutions (1080p, 720p, 480p, etc.) and protocols.
  - Graceful fallback for direct files and single-stream URLs.
- ✏️ **Filename Renaming & Length Protection**:
  - Automatically detects long titles (`> 60` characters) and shows a notice with a **✏️ Rename (Too Long)** button.
  - Interactive renaming via button or `/rename <new filename>` command before downloading.
  - Automatic filesystem-safe sanitization and length capping to prevent OS `File name too long` (Errno 36 / WinError 206) errors.
  - **🔄 Retry** & **✏️ Rename & Retry** callback buttons on any download errors.
- 🛑 **Interactive Cancel Button**:
  - Cancel ongoing downloads on demand with a single tap.
- 🌐 **Runtime Proxy List for yt-dlp**:
  - Manage proxies from Telegram with `/proxy add|remove|list`; the list is saved to `proxies.txt` and survives restarts.
  - Supports `http`, `https`, `socks4`, `socks4a`, `socks5` and `socks5h`, with optional `user:pass@` credentials.
  - Downloads pick proxies round-robin, retry the next one on failure (up to `MAX_PROXY_ATTEMPTS`), then fall back to a direct connection.
- 📁 **Upload Files Already on the Server**:
  - `/getfile /home/user/file.mp4` sends a local file straight to the chat.
  - The media type is detected from the extension (video / audio / photo) with a document fallback, and a live progress bar is shown.
  - The source file is never modified, moved or deleted.
- 🔒 **User Whitelist / Access Control**:
  - `ALLOWED_IDS` restricts bot access to the listed Telegram User IDs.
  - Fail closed: if `ALLOWED_IDS` is empty, nobody can use the bot.
- 🟢 **Startup Readiness Notification**:
  - Sends a `🟢 Bot started successfully` ping to authorized users when the bot goes online.
- 🧹 **Automatic Cleanup & Size Safety**:
  - Per-user download directories to avoid collisions.
  - Automatically deletes downloaded files from server disk after sending.
  - Prevents Telegram API errors by verifying file size before upload (2GB standard Telegram bot limit).
- ⚡ **Modern Python Tooling (`uv`)**:
  - Fast, reproducible dependency resolution with `uv.lock`.
  - Secure `.env` configuration for credentials and tokens.

---

## 📋 Prerequisites

- **Python 3.12+**
- **[uv](https://docs.astral.sh/uv/)** package manager:
  ```bash
  # Linux / macOS
  curl -LsSf https://astral.sh/uv/install.sh | sh

  # Windows (PowerShell)
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **Telegram API Credentials**:
  - `API_ID` & `API_HASH` from [my.telegram.org](https://my.telegram.org)
  - `BOT_TOKEN` from [@BotFather](https://t.me/BotFather)

---

## 🚀 Quick Start

### 1. Clone the repository
```bash
git clone git@github.com:rayanfer32/yt-dlp-bot.git
cd yt-dlp-bot
```

### 2. Configure Environment Variables
Copy `.env.example` to `.env`:
```bash
cp .env.example .env
```

Open `.env` in your text editor and fill in your values:
```env
# Telegram API Credentials (from https://my.telegram.org)
API_ID=1234567
API_HASH=0123456789abcdef0123456789abcdef

# Telegram Bot Token (from @BotFather)
BOT_TOKEN=1234567890:ABCdefGhIJKlmNoPQRsTUVwxyZ

# App / Session Name (optional, defaults to yt_dlp_bot)
APP_TITLE=yt_dlp_bot

# Allowed Telegram User IDs (optional, comma-separated)
# If empty, all users can use the bot
ALLOWED_IDS=628650705
```

### 3. Install Dependencies
```bash
uv sync
```

### 4. Run the Bot
```bash
uv run main.py
```

---

## ⚙️ Environment Variables

| Variable | Required | Description |
| :--- | :---: | :--- |
| `API_ID` | **Yes** | Telegram App API ID from [my.telegram.org](https://my.telegram.org). |
| `API_HASH` | **Yes** | Telegram App API Hash from [my.telegram.org](https://my.telegram.org). |
| `BOT_TOKEN` | **Yes** | Telegram Bot Token from [@BotFather](https://t.me/BotFather). |
| `APP_TITLE` | No | Pyrogram session file name (default: `yt_dlp_bot`). |
| `ALLOWED_IDS`| **Yes** | Comma-separated list of Telegram user IDs permitted to use the bot. **If empty, nobody can use the bot.** |
| `MAX_CONCURRENT_DOWNLOADS` | No | Number of downloads permitted to run in parallel (default: `5`). |
| `DEFAULT_MODE` | No | Default download/upload mode: `stream` (parallel) or `normal` (sequential) (default: `normal`). |
| `COOKIES_FILE` | No | Path to cookies file (default: `cookies.txt` in project root if present). |
| `PROXIES_FILE` | No | Path to the yt-dlp proxy list (default: `proxies.txt` in project root). Managed at runtime with `/proxy`. |
| `MAX_PROXY_ATTEMPTS` | No | How many proxies to try round-robin before falling back to a direct connection (default: `3`). |

---

## 📖 Bot Usage

1. Open a chat with your bot on Telegram and send `/start`.
2. Paste any supported video link or direct media URL.
3. Choose your preferred resolution / format from the reply keyboard.
4. **Mode Toggle**: Send `/mode stream` or `/mode normal` to set your preference, or tap the mode button on any video link message.
5. Watch real-time download and upload progress indicators (in Stream Mode, both indicators move simultaneously!).
6. Tap **Cancel Download** on any download progress message to cancel that specific task.
7. The bot uploads the video directly into the chat with the original video title as caption, then cleans up temporary files.
8. **Edit Caption**: Reply to any sent video with `/caption <new caption>` to instantly update its caption.
9. **Rename**: Tap **✏️ Rename** on any format selection message or send `/rename <new filename>` to customize the filename before downloading.
10. **Local files**: `/getfile /home/user/file.mp4` uploads a file that is already on the server. The media type comes from the extension (video / audio / photo), with a document fallback; the source file is left untouched.
11. **Proxies**: `/proxy list`, `/proxy add socks5://user:pass@1.2.3.4:1080`, `/proxy remove 1`. Downloads rotate through the list round-robin, try up to `MAX_PROXY_ATTEMPTS` proxies, then fall back to a direct connection.

---

## 🛠️ Production Deployment

### Running with PM2
To keep the bot running in the background and auto-restart across crashes or server reboots:

```bash
# Start bot under pm2
pm2 start "uv run main.py" --name tgdlbot

# View live logs
pm2 logs tgdlbot

# Restart bot after pulling updates
pm2 restart tgdlbot
```

### Useful One-Liner for Server Updates:
```bash
(cd ~/bots/yt-dlp-bot && git pull && uv sync && pm2 restart tgdlbot && pm2 logs)
```

### Uploading Files up to 4GB (Telegram Premium)
Standard Telegram bot accounts can upload files up to **2GB**. If using a bot associated with a Telegram Premium account or custom local Bot API server supporting 4GB:
Update in [`downloader.py`](file:///c:/CODE/yt-dlp-bot/downloader.py):
```python
if file_size > 4 * 1024 * 1024 * 1024:  # 4GB in bytes
```

---

## 🔗 Supported Platforms
See [yt-dlp Supported Sites](https://github.com/yt-dlp/yt-dlp/blob/master/supportedsites.md) for the full list of compatible websites.

---

## 📜 Credits & Libraries
- [yt-dlp](https://github.com/yt-dlp/yt-dlp) - Video extraction and downloading engine
- [Pyrogram](https://github.com/pyrogram/pyrogram) - Elegant Telegram MTProto API framework
- [uv](https://docs.astral.sh/uv/) - Fast Python package and environment manager
