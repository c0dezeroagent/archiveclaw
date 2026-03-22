"""Extract frames and audio from video using ffmpeg."""

from __future__ import annotations

import subprocess
from pathlib import Path

import ffmpeg
from loguru import logger

import config


class VideoAnalyzer:
    """Extract key frames and audio track from a downloaded video."""

    def __init__(self) -> None:
        self.max_frames = config.MAX_FRAMES
        self.frame_interval = config.FRAME_INTERVAL_SECONDS

    def analyze(self, video_path: Path, post_id: str) -> tuple[list[Path], Path | None]:
        """
        Extract frames + audio from a video file.

        Returns:
            (list of frame paths, audio path or None)
        """
        work_dir = config.TEMP_DIR / post_id
        frames_dir = work_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)
        audio_path = work_dir / "audio.mp3"

        frames = self._extract_frames(video_path, frames_dir)
        audio = self._extract_audio(video_path, audio_path)

        return frames, audio

    def _extract_frames(self, video_path: Path, frames_dir: Path) -> list[Path]:
        """Extract 1 frame every N seconds, capped at MAX_FRAMES."""
        logger.info("Extracting frames from {}", video_path)

        # Get video duration to calculate frame count
        duration = self._get_duration(video_path)
        if duration is None or duration <= 0:
            logger.warning("Could not determine video duration, extracting up to {} frames", self.max_frames)
            duration = self.max_frames * self.frame_interval  # fallback assumption

        # Calculate how many frames we'd get at the configured interval
        frames_at_interval = int(duration / self.frame_interval) + 1

        if frames_at_interval > self.max_frames:
            # Spread frames evenly across the video
            actual_interval = duration / self.max_frames
            logger.info(
                "Video is {:.1f}s – adjusting interval to {:.1f}s to cap at {} frames",
                duration, actual_interval, self.max_frames,
            )
        else:
            actual_interval = self.frame_interval
            logger.info(
                "Video is {:.1f}s – extracting ~{} frames every {}s",
                duration, frames_at_interval, self.frame_interval,
            )

        output_pattern = str(frames_dir / "frame_%04d.jpg")

        try:
            (
                ffmpeg
                .input(str(video_path))
                .filter("fps", fps=1 / actual_interval)
                .output(output_pattern, qscale=2)
                .overwrite_output()
                .run(quiet=True, capture_stderr=True)
            )
        except ffmpeg.Error as exc:
            stderr = exc.stderr.decode("utf-8", errors="replace") if exc.stderr else "unknown"
            logger.error("ffmpeg frame extraction failed: {}", stderr)
            return []

        frames = sorted(frames_dir.glob("frame_*.jpg"))

        # Hard cap – keep only the first MAX_FRAMES
        if len(frames) > self.max_frames:
            for extra in frames[self.max_frames:]:
                extra.unlink()
            frames = frames[:self.max_frames]

        logger.info("Extracted {} frames to {}", len(frames), frames_dir)
        return frames

    def _extract_audio(self, video_path: Path, audio_path: Path) -> Path | None:
        """Extract the audio track as MP3."""
        logger.info("Extracting audio from {}", video_path)

        try:
            (
                ffmpeg
                .input(str(video_path))
                .output(str(audio_path), acodec="libmp3lame", ac=1, ar="16000", q=4)
                .overwrite_output()
                .run(quiet=True, capture_stderr=True)
            )
        except ffmpeg.Error as exc:
            stderr = exc.stderr.decode("utf-8", errors="replace") if exc.stderr else "unknown"
            # Check if the video simply has no audio stream
            if "does not contain any stream" in stderr or "no audio" in stderr.lower():
                logger.info("Video has no audio track")
                return None
            logger.error("ffmpeg audio extraction failed: {}", stderr)
            return None

        if not audio_path.exists() or audio_path.stat().st_size < 1024:
            logger.info("Audio file too small or missing – likely silent video")
            if audio_path.exists():
                audio_path.unlink()
            return None

        logger.info("Audio extracted: {} ({:.1f} KB)", audio_path, audio_path.stat().st_size / 1024)
        return audio_path

    @staticmethod
    def _get_duration(video_path: Path) -> float | None:
        """Get video duration in seconds using ffprobe."""
        try:
            probe = ffmpeg.probe(str(video_path))
            duration = float(probe["format"]["duration"])
            return duration
        except Exception as exc:
            logger.warning("Could not probe video duration: {}", exc)
            return None
