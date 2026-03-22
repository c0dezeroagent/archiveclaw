"""Archive processed content to organized folder structure with metadata."""

from __future__ import annotations

import json
import re
import shutil
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from loguru import logger

import config


class Archiver:
    """Move processed files to the archive and write metadata.json."""

    def __init__(self) -> None:
        self.archive_root = config.ARCHIVE_ROOT
        self._init_db()

    # ── SQLite dedup database ────────────────────────────────────────────
    def _init_db(self) -> None:
        """Initialize the SQLite database for tracking processed URLs."""
        self.db_path = config.DB_FILE
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS processed_urls (
                url TEXT PRIMARY KEY,
                post_id TEXT,
                category TEXT,
                archived_at TEXT,
                archive_path TEXT
            )
            """
        )
        conn.commit()
        conn.close()

    def is_processed(self, url: str) -> bool:
        """Check if a URL has already been processed."""
        conn = sqlite3.connect(str(self.db_path))
        cursor = conn.execute("SELECT 1 FROM processed_urls WHERE url = ?", (url,))
        result = cursor.fetchone() is not None
        conn.close()
        return result

    def mark_processed(self, url: str, post_id: str, category: str, archive_path: str) -> None:
        """Mark a URL as processed in the database."""
        conn = sqlite3.connect(str(self.db_path))
        conn.execute(
            """
            INSERT OR REPLACE INTO processed_urls (url, post_id, category, archived_at, archive_path)
            VALUES (?, ?, ?, ?, ?)
            """,
            (url, post_id, category, datetime.now(timezone.utc).isoformat(), archive_path),
        )
        conn.commit()
        conn.close()

    # ── Archiving ────────────────────────────────────────────────────────
    def archive(
        self,
        post_id: str,
        url: str,
        classification: dict,
        transcript_data: dict,
        vision_analysis: dict,
        instagram_metadata: dict,
        video_path: Path | None,
        thumbnail_path: Path | None,
        slide_paths: list[Path] | None = None,
    ) -> Path:
        """
        Move files to archive/{category}/{YYYY-MM-DD}_{slug}/ and write metadata.json.

        Returns:
            Path to the archive folder.
        """
        category = classification.get("category", "other")
        title = classification.get("title", post_id)
        slug = self._slugify(title)
        date_str = datetime.now().strftime("%Y-%m-%d")
        folder_name = f"{date_str}_{slug}"

        archive_dir = self.archive_root / category / folder_name
        archive_dir.mkdir(parents=True, exist_ok=True)

        logger.info("Archiving {} to {}", post_id, archive_dir)

        # Move video (if reel/video)
        archived_video = None
        if video_path and video_path.exists():
            dest = archive_dir / "video.mp4"
            shutil.copy2(str(video_path), str(dest))
            archived_video = "video.mp4"
            logger.debug("Video archived: {}", dest)

        # Move thumbnail
        archived_thumbnail = None
        if thumbnail_path and thumbnail_path.exists():
            dest = archive_dir / "thumbnail.jpg"
            shutil.copy2(str(thumbnail_path), str(dest))
            archived_thumbnail = "thumbnail.jpg"
            logger.debug("Thumbnail archived: {}", dest)

        # Move slide images (if photo/carousel)
        archived_slides: list[str] = []
        if slide_paths:
            slides_dir = archive_dir / "slides"
            slides_dir.mkdir(exist_ok=True)
            for slide_path in slide_paths:
                if slide_path.exists():
                    dest = slides_dir / slide_path.name
                    shutil.copy2(str(slide_path), str(dest))
                    archived_slides.append(f"slides/{slide_path.name}")
            logger.debug("Archived {} slides", len(archived_slides))

        # Build metadata
        files_dict: dict = {"metadata": "metadata.json"}
        if archived_video:
            files_dict["video"] = archived_video
        if archived_thumbnail:
            files_dict["thumbnail"] = archived_thumbnail
        if archived_slides:
            files_dict["slides"] = archived_slides

        metadata = {
            "url": url,
            "instagram_username": instagram_metadata.get("username", ""),
            "original_author": instagram_metadata.get("original_author", ""),
            "date_archived": datetime.now(timezone.utc).isoformat(),
            "date_posted": instagram_metadata.get("date_posted", ""),
            "title": classification.get("title", ""),
            "category": category,
            "subcategory": classification.get("subcategory"),
            "tags": classification.get("tags", []),
            "summary": classification.get("summary", ""),
            "extracted_tips": classification.get("extracted_tips", []),
            "identified_work": classification.get("identified_work"),
            "language_detected": classification.get(
                "language_detected",
                transcript_data.get("language", "unknown"),
            ),
            "transcript": transcript_data.get("transcript", ""),
            "vision_analysis": vision_analysis,
            "instagram_caption": instagram_metadata.get("caption", ""),
            "instagram_hashtags": instagram_metadata.get("hashtags", []),
            "engagement": {
                "like_count": instagram_metadata.get("like_count"),
                "comment_count": instagram_metadata.get("comment_count"),
            },
            "media_info": {
                "type": instagram_metadata.get("media_type", "unknown"),
                "duration_seconds": instagram_metadata.get("video_duration"),
                "resolution": instagram_metadata.get("resolution"),
                "has_audio": instagram_metadata.get("has_audio"),
                "slide_count": len(archived_slides) if archived_slides else (1 if archived_video else 0),
            },
            "coauthors": instagram_metadata.get("coauthors"),
            "files": files_dict,
        }

        # Add error fields if classification failed
        if classification.get("status") == "classification_failed":
            metadata["status"] = "classification_failed"
            metadata["error_reason"] = classification.get("error_reason", "")

        if classification.get("content_signals"):
            metadata["content_signals"] = classification["content_signals"]

        # Write metadata.json
        metadata_path = archive_dir / "metadata.json"
        metadata_path.write_text(
            json.dumps(metadata, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        logger.info("Metadata written: {}", metadata_path)

        # Mark as processed in DB
        self.mark_processed(url, post_id, category, str(archive_dir))

        return archive_dir

    # ── Temp cleanup ─────────────────────────────────────────────────────
    @staticmethod
    def cleanup_temp(post_id: str) -> None:
        """Remove the temp/{post_id}/ directory."""
        temp_dir = config.TEMP_DIR / post_id
        if temp_dir.exists():
            shutil.rmtree(temp_dir, ignore_errors=True)
            logger.debug("Cleaned up temp dir: {}", temp_dir)

    # ── Helpers ──────────────────────────────────────────────────────────
    @staticmethod
    def _slugify(text: str, max_length: int = 60) -> str:
        """Convert text to a filesystem-safe slug."""
        text = text.lower().strip()
        text = re.sub(r"[àáâãäå]", "a", text)
        text = re.sub(r"[èéêë]", "e", text)
        text = re.sub(r"[ìíîï]", "i", text)
        text = re.sub(r"[òóôõö]", "o", text)
        text = re.sub(r"[ùúûü]", "u", text)
        text = re.sub(r"[ç]", "c", text)
        text = re.sub(r"[ñ]", "n", text)
        text = re.sub(r"[^a-z0-9]+", "-", text)
        text = text.strip("-")
        return text[:max_length]
