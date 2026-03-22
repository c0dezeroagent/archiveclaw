"""Download Instagram reels/posts (video, photo, carousel) using yt-dlp and requests."""

from __future__ import annotations

import shutil
from pathlib import Path

import requests
import yt_dlp
from loguru import logger

import config


class DownloadResult:
    """Holds paths to downloaded media files."""

    def __init__(
        self,
        video_path: Path | None = None,
        thumbnail_path: Path | None = None,
        slide_paths: list[Path] | None = None,
    ) -> None:
        self.video_path = video_path
        self.thumbnail_path = thumbnail_path
        self.slide_paths = slide_paths or []

    @property
    def is_carousel(self) -> bool:
        return len(self.slide_paths) > 1

    @property
    def is_photo(self) -> bool:
        return self.video_path is None and len(self.slide_paths) >= 1


class Downloader:
    """Download video/photo/carousel from Instagram."""

    def __init__(self) -> None:
        self.temp_dir = config.TEMP_DIR

    def download(
        self,
        url: str,
        post_id: str,
        is_video: bool = True,
        image_urls: list[str] | None = None,
    ) -> DownloadResult:
        """
        Download media to temp/{post_id}/.

        For videos: uses yt-dlp.
        For photos/carousels: downloads images directly from Instagram CDN URLs.
        """
        dest = self.temp_dir / post_id
        dest.mkdir(parents=True, exist_ok=True)

        if is_video:
            return self._download_video(url, post_id, dest)
        else:
            return self._download_images(url, post_id, dest, image_urls or [])

    def _download_video(self, url: str, post_id: str, dest: Path) -> DownloadResult:
        """Download video + thumbnail via yt-dlp."""
        video_path = dest / "video.mp4"
        thumbnail_path = dest / "thumbnail.jpg"

        ydl_opts = {
            "outtmpl": str(dest / "video.%(ext)s"),
            "format": "best[ext=mp4]/best",
            "merge_output_format": "mp4",
            "writethumbnail": True,
            "quiet": True,
            "no_warnings": True,
            "socket_timeout": 30,
            "retries": 3,
            "postprocessors": [
                {
                    "key": "FFmpegThumbnailsConvertor",
                    "format": "jpg",
                },
            ],
        }

        logger.info("Downloading video {} to {}", url, dest)
        try:
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                ydl.extract_info(url, download=True)
        except Exception as exc:
            logger.error("yt-dlp download failed for {}: {}", url, exc)
            return DownloadResult()

        # Find actual files (yt-dlp may use different extensions)
        actual_video = self._find_file(dest, [".mp4", ".webm", ".mkv"], "video")
        if actual_video and actual_video != video_path:
            shutil.move(str(actual_video), str(video_path))

        actual_thumb = self._find_file(dest, [".jpg", ".jpeg", ".png", ".webp"], "video")
        if actual_thumb and actual_thumb != thumbnail_path:
            shutil.move(str(actual_thumb), str(thumbnail_path))

        result_video = video_path if video_path.exists() else None
        result_thumb = thumbnail_path if thumbnail_path.exists() else None

        if result_video:
            logger.info("Video downloaded: {} ({:.1f} MB)", result_video, result_video.stat().st_size / 1024 / 1024)
        else:
            logger.warning("No video file found after download")

        return DownloadResult(video_path=result_video, thumbnail_path=result_thumb)

    def _download_images(
        self, url: str, post_id: str, dest: Path, image_urls: list[str]
    ) -> DownloadResult:
        """Download photo/carousel slides directly from Instagram CDN."""
        slides_dir = dest / "slides"
        slides_dir.mkdir(parents=True, exist_ok=True)

        slide_paths: list[Path] = []

        if not image_urls:
            # Fallback: try yt-dlp to at least grab the thumbnail
            logger.warning("No image URLs provided for photo post {}, trying yt-dlp fallback", post_id)
            return self._download_video(url, post_id, dest)

        logger.info("Downloading {} slides for {}", len(image_urls), post_id)

        for i, img_url in enumerate(image_urls, 1):
            slide_path = slides_dir / f"slide_{i:02d}.jpg"
            try:
                r = requests.get(img_url, timeout=30, stream=True)
                r.raise_for_status()

                with open(slide_path, "wb") as f:
                    for chunk in r.iter_content(chunk_size=8192):
                        f.write(chunk)

                if slide_path.exists() and slide_path.stat().st_size > 1024:
                    slide_paths.append(slide_path)
                    logger.debug("Slide {}/{} downloaded: {} ({:.0f} KB)",
                                 i, len(image_urls), slide_path,
                                 slide_path.stat().st_size / 1024)
                else:
                    logger.warning("Slide {} too small or empty, skipping", i)
                    slide_path.unlink(missing_ok=True)

            except Exception as exc:
                logger.warning("Failed to download slide {}/{}: {}", i, len(image_urls), exc)

        # Use first slide as thumbnail
        thumbnail_path = None
        if slide_paths:
            thumbnail_path = dest / "thumbnail.jpg"
            shutil.copy2(str(slide_paths[0]), str(thumbnail_path))

        logger.info("Downloaded {}/{} slides for {}", len(slide_paths), len(image_urls), post_id)

        return DownloadResult(
            video_path=None,
            thumbnail_path=thumbnail_path,
            slide_paths=slide_paths,
        )

    @staticmethod
    def _find_file(directory: Path, extensions: list[str], prefix: str) -> Path | None:
        """Find the first file matching prefix and any of the given extensions."""
        for ext in extensions:
            for f in directory.glob(f"*{ext}"):
                if f.stem.startswith(prefix) or f.stem == prefix:
                    return f
        for ext in extensions:
            files = list(directory.glob(f"*{ext}"))
            if files:
                return files[0]
        return None
