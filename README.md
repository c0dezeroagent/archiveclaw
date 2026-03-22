# ArchiveClaw

Automates reading Instagram DMs, downloading shared reels/posts, and archiving them with deep AI analysis to organized local folders.

## How it works

```
Instagram DMs
      |
      v
  [1] Read DMs & extract shared post/reel URLs
      |
      v
  [2] Download media (yt-dlp for video, direct CDN for photos/carousels)
      |
      v
  [3] Extract frames + audio (ffmpeg)
      |
      v
  [4] Transcribe audio (OpenAI Whisper — runs locally)
      |
      v
  [5] Visual analysis (OpenClaw agent with vision capabilities)
      |
      v
  [6] Classify content (OpenClaw agent synthesizes all signals)
      |
      v
  [7] Archive to categorized folders with rich metadata.json
```

ArchiveClaw monitors your Instagram DMs for shared reels/posts from a specific sender. For each shared item, it downloads the media, extracts frames and audio, transcribes speech with Whisper, analyzes the visual content and transcript through an OpenClaw AI agent, and archives everything into categorized folders with a detailed `metadata.json`.

Each archived item gets a `metadata.json` containing: title, category, tags, summary, full transcript, visual analysis, extracted tips/prompts, engagement stats, and more.

## Simple OpenClaw flow

In practice, the workflow is very simple:

1. You send a reel or post to your agent's Instagram account.
2. On a schedule (for example every few hours), ArchiveClaw runs automatically.
3. It reads the DM thread, finds new shared media, downloads it, and extracts frames/audio/text.
4. The extracted signals are sent to an OpenClaw agent.
5. The agent decides what the content is about, how it should be categorized, and what information is actually worth keeping.
6. ArchiveClaw saves the result into the archive with structured metadata.
7. Later, you can ask the agent for specific information from the archive in natural language.

Example:
- You send cooking reels over time.
- ArchiveClaw processes them and the OpenClaw agent extracts recipes, ingredients, techniques, and tags.
- Later you can ask something like: **"I want a crunchy recipe"** and the agent can tell you which archived reels match that idea.

So the real flow is:

**Instagram DM → ArchiveClaw processing → OpenClaw reasoning → searchable personal knowledge base**

## Categories

Categories are **dynamic** — ArchiveClaw discovers existing folders in your archive and can create new ones as needed. Some example categories:

| Folder | Content |
|--------|---------|
| `anime-to-watch/` | Anime recommendations |
| `movies-to-watch/` | Movie clips and recommendations |
| `series-to-watch/` | TV series recommendations |
| `programming/prompts/` | AI prompts, ChatGPT tips |
| `programming/tools/` | Dev tools, libraries, techniques |
| `marketing/inspiration/` | Marketing ideas and case studies |
| `marketing/ads/` | Ad examples and breakdowns |
| `tools/` | Useful tools and apps |
| `inspiration/` | General creative inspiration |

## Setup

### Prerequisites

- Python 3.10+
- ffmpeg and ffprobe
- [OpenClaw](https://github.com/openclaw) CLI installed and configured
- An Instagram account with an active session

### 1. System dependencies

```bash
sudo apt update && sudo apt install ffmpeg python3-pip python3-venv
```

Verify ffmpeg:
```bash
ffmpeg -version
ffprobe -version
```

### 2. Clone and install

```bash
git clone <repo-url> ArchiveClaw
cd ArchiveClaw
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
```

Edit `.env` with your settings:

```
INSTAGRAM_USERNAME=your_username
INSTAGRAM_PASSWORD=your_password
SENDER_USERNAME=friend_who_sends_you_reels
ARCHIVE_ROOT=./archive
WHISPER_MODEL=base
```

### 4. Import your Instagram session

Instagram blocks automated logins from server IPs. Instead, import your session cookies from your browser:

```bash
python inject_session.py
```

This will prompt you to paste three cookie values from your browser's DevTools (`sessionid`, `ds_user_id`, `csrftoken`). See the script's instructions for details.

Alternatively, you can use the interactive `manual_login.py` helper which uses the `instagrapi` library to validate the session:

```bash
python manual_login.py
```

### 5. Test the setup

```bash
python main.py --setup
```

This validates your saved session and confirms everything is working.

### 6. Run once

```bash
python main.py
```

Process all unread shared media once and exit.

### 7. Continuous mode

```bash
python main.py --loop
```

Runs every `CHECK_INTERVAL_MINUTES` (default: 10) continuously.

### 8. Cron setup (optional)

To run automatically every 10 minutes:

```bash
crontab -e
```

Add:
```
*/10 * * * * cd /path/to/ArchiveClaw && .venv/bin/python main.py >> logs/cron.log 2>&1
```

Or use the included shell wrapper:
```
*/10 * * * * /path/to/ArchiveClaw/run_archiver.sh >> /path/to/ArchiveClaw/logs/cron.log 2>&1
```

## Whisper models

The transcription model is configured via `WHISPER_MODEL` in `.env`.

| Model | Size | Speed | Accuracy | VRAM |
|-------|------|-------|----------|------|
| `tiny` | 39 MB | ~10x realtime | Low | ~1 GB |
| `base` | 74 MB | ~7x realtime | Good | ~1 GB |
| `small` | 244 MB | ~4x realtime | Better | ~2 GB |
| `medium` | 769 MB | ~2x realtime | Great | ~5 GB |
| `large` | 1550 MB | ~1x realtime | Best | ~10 GB |

**Recommendation:**
- **CPU only:** Use `base` (default). Good balance of speed and accuracy for short Instagram reels.
- **GPU available:** Use `small` or `medium` for better transcription, especially for non-English content.
- **First run:** Whisper will download the model automatically (~74 MB for base). This happens once.

### CPU vs CUDA

Whisper automatically uses CUDA if PyTorch detects a GPU. For CPU-only:
```bash
pip install torch --index-url https://download.pytorch.org/whl/cpu
```

For CUDA support (much faster):
```bash
pip install torch --index-url https://download.pytorch.org/whl/cu121
```

## Troubleshooting

### Instagram session expired

```
WARNING - Saved session invalid, doing fresh login
```

Re-run `python inject_session.py` with fresh browser cookies. If login fails repeatedly:

1. Check if Instagram is asking for 2FA -- you may need to approve the login on your phone
2. Try logging in from a browser first to clear any security challenges
3. Wait a few hours if you've been rate-limited

### ffmpeg not found

```
ERROR - ffmpeg not found in PATH
```

```bash
sudo apt install ffmpeg
```

If installed but not found, check your PATH:
```bash
which ffmpeg
echo $PATH
```

### Whisper out of memory

If you get CUDA out of memory errors:
```bash
# Use a smaller model in .env
WHISPER_MODEL=tiny

# Or force CPU
export CUDA_VISIBLE_DEVICES=""
python main.py
```

### yt-dlp download fails

Instagram sometimes blocks automated downloads. Possible fixes:

1. Update yt-dlp: `pip install -U yt-dlp`
2. The archiver will still save metadata even if the video download fails
3. Check logs at `logs/run.log` for the specific error

### OpenClaw agent errors

- **Rate limit:** The archiver has built-in exponential backoff (up to 3 retries)
- **Agent timeout:** Increase `OPENCLAW_TIMEOUT` in `.env` (default: 180s)
- **Classification fails:** Raw signals are preserved in `metadata.json` with `status: "classification_failed"`

## Project structure

```
ArchiveClaw/
├── main.py                    # Entry point and pipeline orchestration
├── config.py                  # Configuration from .env
├── inject_session.py          # Import Instagram session from browser cookies
├── manual_login.py            # Alternative session import via instagrapi
├── run_archiver.sh            # Shell wrapper for cron/systemd
├── modules/
│   ├── agent_client.py        # OpenClaw agent CLI wrapper
│   ├── instagram_client.py    # Session loading, DM reading, URL extraction
│   ├── downloader.py          # yt-dlp video + direct image download
│   ├── video_analyzer.py      # ffmpeg frame + audio extraction
│   ├── transcriber.py         # Whisper audio transcription
│   ├── vision_analyzer.py     # Visual frame analysis via OpenClaw
│   ├── classifier.py          # Content classification via OpenClaw
│   └── archiver.py            # File organization + metadata.json
├── data/                      # Runtime data (gitignored)
│   ├── session.json           # Instagram session cache
│   └── processed_urls.db      # SQLite dedup database
├── archive/                   # Organized output (configurable via ARCHIVE_ROOT)
├── temp/                      # Temporary processing files (auto-cleaned)
├── logs/
│   └── run.log                # Application logs
├── .env.example               # Example configuration
├── .gitignore
├── requirements.txt
└── README.md
```

## AI Backend

ArchiveClaw uses [OpenClaw](https://github.com/openclaw) as its AI backend for vision analysis and content classification. OpenClaw provides a local agent CLI that ArchiveClaw calls to:

- Analyze extracted video frames (visual style, detected text, characters, setting)
- Classify content into categories based on all available signals (caption, transcript, visual analysis)
- Generate rich metadata summaries

## License

MIT
