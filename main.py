#!/usr/bin/env python3
"""
Instagram Inbox Archiver
========================
Reads Instagram DMs, downloads shared reels/posts, and archives them
with deep AI analysis (Whisper + Claude Vision + Claude classifier).
"""

from __future__ import annotations

import argparse
import shutil
import sys
import time
from pathlib import Path

from loguru import logger

import config
from modules.archiver import Archiver
from modules.classifier import Classifier
from modules.downloader import Downloader
from modules.instagram_client import InstagramClient, SharedMedia
from modules.transcriber import Transcriber
from modules.video_analyzer import VideoAnalyzer
from modules.vision_analyzer import VisionAnalyzer


# ── Logging setup ────────────────────────────────────────────────────────────
def setup_logging() -> None:
    """Configure loguru for console + file output."""
    logger.remove()  # remove default handler
    log_format = (
        "<green>{time:YYYY-MM-DD HH:mm:ss}</green> | "
        "<level>{level: <8}</level> | "
        "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
        "<level>{message}</level>"
    )
    logger.add(sys.stderr, format=log_format, level="INFO")
    logger.add(
        config.LOGS_DIR / "run.log",
        format=log_format,
        level="DEBUG",
        rotation="10 MB",
        retention="30 days",
        compression="zip",
    )


# ── Preflight checks ────────────────────────────────────────────────────────
def preflight_checks() -> bool:
    """Verify all required config and dependencies are available."""
    ok = True

    if not config.SESSION_FILE.exists():
        logger.error("No Instagram session found. Run: python inject_session.py")
        ok = False

    # Check openclaw CLI
    if not shutil.which("openclaw"):
        logger.error("openclaw CLI not found in PATH")
        ok = False

    # Check ffmpeg
    if not shutil.which("ffmpeg"):
        logger.error("ffmpeg not found in PATH. Install: sudo apt install ffmpeg")
        ok = False

    if not shutil.which("ffprobe"):
        logger.error("ffprobe not found in PATH. Install: sudo apt install ffmpeg")
        ok = False

    return ok


# ── Process a single shared media item ───────────────────────────────────────
def process_media(
    media: SharedMedia,
    downloader: Downloader,
    video_analyzer: VideoAnalyzer,
    transcriber: Transcriber,
    vision_analyzer: VisionAnalyzer,
    classifier: Classifier,
    archiver: Archiver,
) -> bool:
    """
    Full pipeline for a single Instagram post/reel.

    Returns True if successfully archived, False otherwise.
    """
    post_id = media.post_id
    url = media.url

    logger.info("=" * 60)
    logger.info("Processing: {} ({})", url, post_id)
    logger.info("=" * 60)

    try:
        is_video = media.is_video
        content_type = "video/reel" if is_video else f"photo/carousel ({media.slide_count} slides)"
        logger.info("Content type: {}", content_type)

        # Step 1: Download
        logger.info("[1/6] Downloading {}…", "video" if is_video else "images")
        download_result = downloader.download(
            url=url,
            post_id=post_id,
            is_video=is_video,
            image_urls=media.image_urls,
        )

        video_path = download_result.video_path
        thumbnail_path = download_result.thumbnail_path
        slide_paths = download_result.slide_paths

        # Check if download produced anything
        if not video_path and not slide_paths:
            logger.warning("Download failed – archiving metadata only")
            instagram_metadata = _build_ig_metadata(media)
            classification = {
                "title": media.caption[:100] if media.caption else post_id,
                "category": "other",
                "subcategory": None,
                "tags": media.hashtags[:8],
                "summary": "Download falhou. Apenas metadados arquivados.",
                "extracted_tips": [],
                "identified_work": None,
                "language_detected": "unknown",
                "has_spoken_content": False,
                "content_signals": {"from_caption": bool(media.caption), "from_audio": False, "from_visual": False},
                "status": "download_failed",
                "error_reason": "download failed",
            }
            archiver.archive(
                post_id=post_id,
                url=url,
                classification=classification,
                transcript_data={"transcript": "", "language": "unknown", "has_spoken_content": False},
                vision_analysis={},
                instagram_metadata=instagram_metadata,
                video_path=None,
                thumbnail_path=thumbnail_path,
                slide_paths=[],
            )
            return True

        # Step 2 & 3: Extract frames/audio (video) or use slides directly (photo/carousel)
        frames: list[Path] = []
        audio_path = None
        transcript_data = {"transcript": "", "language": "unknown", "has_spoken_content": False}

        if is_video and video_path:
            logger.info("[2/6] Extracting frames and audio…")
            frames, audio_path = video_analyzer.analyze(video_path, post_id)

            logger.info("[3/6] Transcribing audio with Whisper…")
            transcript_data = transcriber.transcribe(audio_path, post_id)
        else:
            # For photos/carousels: the slides ARE the frames to analyze
            logger.info("[2/6] Using {} slide images as frames…", len(slide_paths))
            frames = slide_paths
            logger.info("[3/6] Skipping transcription (no audio in photo/carousel)")

        # Step 4: Analyze frames with vision
        logger.info("[4/6] Analyzing {} frames with vision…", len(frames))
        vision_analysis = vision_analyzer.analyze(frames, post_id)

        # Step 5: Classify content
        logger.info("[5/6] Classifying content…")
        instagram_metadata = _build_ig_metadata(media)
        classification = classifier.classify(
            instagram_metadata=instagram_metadata,
            transcript_data=transcript_data,
            vision_analysis=vision_analysis,
        )

        # Step 6: Archive
        logger.info("[6/6] Archiving to {}/…", classification.get("category", "other"))
        archive_dir = archiver.archive(
            post_id=post_id,
            url=url,
            classification=classification,
            transcript_data=transcript_data,
            vision_analysis=vision_analysis,
            instagram_metadata=instagram_metadata,
            video_path=video_path,
            thumbnail_path=thumbnail_path,
            slide_paths=slide_paths,
        )

        logger.info("Archived successfully: {}", archive_dir)
        return True

    except Exception as exc:
        logger.exception("Pipeline failed for {}: {}", url, exc)
        return False

    finally:
        # Always clean up temp files
        archiver.cleanup_temp(post_id)


def _build_ig_metadata(media: SharedMedia) -> dict:
    """Build the Instagram metadata dict from a SharedMedia object."""
    meta = {
        "url": media.url,
        "username": media.sender_username,
        "caption": media.caption,
        "hashtags": media.hashtags,
        "date_posted": media.posted_at,
        "original_author": media.original_author,
        "original_author_pic": media.original_author_pic,
        "like_count": media.like_count,
        "comment_count": media.comment_count,
        "video_duration": media.video_duration,
        "has_audio": media.has_audio,
        "media_type": media.media_type,
        "coauthors": media.coauthors,
        "resolution": media.resolution,
    }
    # Remove None values to keep metadata clean
    return {k: v for k, v in meta.items() if v is not None}


# ── Setup mode ───────────────────────────────────────────────────────────────
def run_setup() -> None:
    """Test Instagram session (must be created first via inject_session.py)."""
    logger.info("Running setup mode – testing session…")

    if not config.SESSION_FILE.exists():
        logger.error("No session file found!")
        logger.info("Run first: python inject_session.py")
        logger.info("(You need to extract cookies from your browser – see README)")
        sys.exit(1)

    ig = InstagramClient()
    try:
        ig.login()
        logger.info("Session valid! You can now run: python main.py")
    except Exception as exc:
        logger.error("Session test failed: {}", exc)
        logger.info("Re-run: python inject_session.py  (with fresh browser cookies)")
        sys.exit(1)


# ── Main loop ────────────────────────────────────────────────────────────────
def run_once() -> int:
    """
    Run the full pipeline once: read DMs → download → analyze → archive.

    Returns the number of items successfully processed.
    """
    if not preflight_checks():
        logger.error("Preflight checks failed – fix the issues above and retry")
        sys.exit(1)

    # Initialize all modules
    ig = InstagramClient()
    downloader = Downloader()
    video_analyzer = VideoAnalyzer()
    transcriber = Transcriber()
    vision_analyzer = VisionAnalyzer()
    classifier = Classifier()
    archiver = Archiver()

    # Login
    logger.info("Logging in to Instagram…")
    ig.login()

    # Read DMs
    logger.info("Scanning DMs for shared media…")
    shared_media = ig.get_shared_media_from_dms()

    if not shared_media:
        logger.info("No new shared media found in DMs")
        return 0

    processed_count = 0
    skipped_count = 0

    for media in shared_media:
        # Check if already processed
        if archiver.is_processed(media.url):
            logger.info("Skipping already processed: {}", media.url)
            skipped_count += 1
            continue

        success = process_media(
            media=media,
            downloader=downloader,
            video_analyzer=video_analyzer,
            transcriber=transcriber,
            vision_analyzer=vision_analyzer,
            classifier=classifier,
            archiver=archiver,
        )

        if success:
            processed_count += 1
            # Mark DM as seen
            ig.mark_dm_seen(media.thread_id)

    logger.info(
        "Run complete: {} processed, {} skipped (already archived), {} total",
        processed_count, skipped_count, len(shared_media),
    )
    return processed_count


def main() -> None:
    """Entry point with CLI argument parsing."""
    setup_logging()

    parser = argparse.ArgumentParser(
        description="Instagram Inbox Archiver – Download, analyze, and archive Instagram DMs"
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Test Instagram login and save session",
    )
    parser.add_argument(
        "--loop",
        action="store_true",
        help=f"Run continuously every {config.CHECK_INTERVAL_MINUTES} minutes",
    )
    args = parser.parse_args()

    if args.setup:
        run_setup()
        return

    if args.loop:
        logger.info(
            "Running in loop mode – checking every {} minutes (Ctrl+C to stop)",
            config.CHECK_INTERVAL_MINUTES,
        )
        while True:
            try:
                run_once()
            except KeyboardInterrupt:
                logger.info("Interrupted by user – shutting down")
                break
            except Exception as exc:
                logger.exception("Unexpected error in main loop: {}", exc)

            logger.info("Sleeping {} minutes until next check…", config.CHECK_INTERVAL_MINUTES)
            try:
                time.sleep(config.CHECK_INTERVAL_MINUTES * 60)
            except KeyboardInterrupt:
                logger.info("Interrupted by user – shutting down")
                break
    else:
        run_once()


if __name__ == "__main__":
    main()
