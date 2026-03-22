"""Transcribe audio using OpenAI Whisper."""

from __future__ import annotations

from pathlib import Path

from loguru import logger

import config


class Transcriber:
    """Transcribe audio files to text using Whisper."""

    def __init__(self) -> None:
        self.model_name = config.WHISPER_MODEL
        self._model = None

    def _load_model(self):
        """Lazy-load the Whisper model on CPU (heavy on first call)."""
        if self._model is None:
            import whisper

            logger.info("Loading Whisper model '{}' on CPU …", self.model_name)
            self._model = whisper.load_model(self.model_name, device="cpu")
            logger.info("Whisper model loaded (CPU)")
        return self._model

    def transcribe(self, audio_path: Path, post_id: str) -> dict:
        """
        Transcribe an audio file and return results.

        Returns:
            dict with keys: transcript, language, has_spoken_content
        """
        if audio_path is None or not audio_path.exists():
            logger.info("No audio file to transcribe for {}", post_id)
            return {
                "transcript": "",
                "language": "unknown",
                "has_spoken_content": False,
            }

        logger.info("Transcribing audio: {}", audio_path)

        try:
            model = self._load_model()
            result = model.transcribe(
                str(audio_path),
                fp16=False,  # CPU-safe; GPU will auto-use fp16 anyway
                verbose=False,
            )
        except Exception as exc:
            logger.warning("Whisper transcription failed for {}: {}", post_id, exc)
            return {
                "transcript": "",
                "language": "unknown",
                "has_spoken_content": False,
            }

        transcript_text = result.get("text", "").strip()
        detected_language = result.get("language", "unknown")

        # Whisper sometimes hallucinates on silent audio – detect near-empty results
        has_spoken = bool(transcript_text) and len(transcript_text) > 10

        if not has_spoken:
            logger.info("No meaningful speech detected in {}", post_id)
            transcript_text = ""

        # Save transcript to file
        transcript_file = config.TEMP_DIR / post_id / "transcript.txt"
        transcript_file.parent.mkdir(parents=True, exist_ok=True)
        transcript_file.write_text(transcript_text, encoding="utf-8")

        logger.info(
            "Transcription complete: {} chars, language={}, has_speech={}",
            len(transcript_text),
            detected_language,
            has_spoken,
        )

        return {
            "transcript": transcript_text,
            "language": detected_language,
            "has_spoken_content": has_spoken,
        }
