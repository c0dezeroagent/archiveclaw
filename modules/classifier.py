"""Classify content by synthesizing all analysis signals via OpenClaw agent."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path

from loguru import logger

import config
from modules.agent_client import AgentClient

CLASSIFIER_PROMPT = """You are a personal content archiver assistant. You receive signals from multiple sources about an Instagram reel or post. Synthesize them and return ONLY valid JSON (no markdown fences, no explanation) with:
- title: string (best inferred title in Portuguese if possible)
- category: string (see CATEGORY RULES below)
- subcategory: string or null
- tags: array of max 8 strings
- summary: string (2-3 sentences in Portuguese describing what this is)
- extracted_tips: array of strings (ONLY if content contains tips, prompts, commands, code, or instructions — extract each one verbatim or summarized)
- identified_work: object or null — if a movie/anime/series was identified: {{title, type, confidence, reason}}
- language_detected: string
- has_spoken_content: boolean
- content_signals: object with {{from_caption: boolean, from_audio: boolean, from_visual: boolean}} indicating which sources contributed
- is_new_category: boolean (true ONLY if you created a new category that didn't exist before)

=== CATEGORY RULES ===
{categories_block}

IMPORTANT RULES:
1. ALWAYS prefer an existing category if the content fits reasonably well
2. Only create a new category if NONE of the existing ones make sense
3. New categories must be GENERIC enough to receive multiple future items (e.g. "fitness" not "chest-workout-with-dumbbells-at-home")
4. Use lowercase with hyphens, max 2 levels deep (e.g. "design/ui" is ok, "design/ui/mobile" is too deep)
5. Category names should be in English
6. Use "other" as absolute last resort — prefer creating a well-named new category over dumping into "other"

Return ONLY the JSON object."""


class Classifier:
    """Synthesize all analysis signals into a final content classification."""

    def __init__(self) -> None:
        self.agent = AgentClient(agent_id="main", timeout=120)

    def classify(
        self,
        instagram_metadata: dict,
        transcript_data: dict,
        vision_analysis: dict,
    ) -> dict:
        """
        Send all signals to the OpenClaw agent for final classification.

        Returns:
            dict with classification fields, or raw signals on failure.
        """
        logger.info("Classifying content for {}", instagram_metadata.get("url", "unknown"))

        # Discover existing categories from the archive filesystem
        existing = self._scan_existing_categories()
        logger.info("Existing archive categories: {}", existing)

        # Build the prompt with dynamic categories
        categories_block = self._build_categories_block(existing)
        system_prompt = CLASSIFIER_PROMPT.format(categories_block=categories_block)
        user_prompt = self._build_prompt(instagram_metadata, transcript_data, vision_analysis)
        full_message = f"{system_prompt}\n\n{user_prompt}"

        result = self.agent.ask(full_message, retries=2)

        if not result or "raw_reply" in result:
            logger.warning("Classification returned non-structured response")
            return self._fallback_classification(
                instagram_metadata, transcript_data, vision_analysis,
                result.get("raw_reply", "empty response"),
            )

        # Sanitize the category
        category = result.get("category", "other")
        category = self._sanitize_category(category)
        result["category"] = category

        if result.get("is_new_category"):
            logger.info("New category created: {}", category)

        logger.info(
            "Classification complete: category={}, title={}",
            result.get("category"),
            result.get("title"),
        )
        return result

    @staticmethod
    def _scan_existing_categories() -> list[str]:
        """Scan ARCHIVE_ROOT for existing category folders (up to 2 levels deep)."""
        root = config.ARCHIVE_ROOT
        categories: list[str] = []

        if not root.exists():
            return categories

        for entry in sorted(root.iterdir()):
            if not entry.is_dir() or entry.name.startswith("."):
                continue

            # Check if it has date-prefixed subfolders (= it's a leaf category)
            has_items = any(
                d.is_dir() and re.match(r"\d{4}-\d{2}-\d{2}", d.name)
                for d in entry.iterdir()
                if d.is_dir()
            )

            # Check for nested categories (e.g. programming/prompts)
            has_subcategories = any(
                d.is_dir() and not re.match(r"\d{4}-\d{2}-\d{2}", d.name) and not d.name.startswith(".")
                for d in entry.iterdir()
                if d.is_dir()
            )

            if has_subcategories:
                for sub in sorted(entry.iterdir()):
                    if sub.is_dir() and not sub.name.startswith(".") and not re.match(r"\d{4}-\d{2}-\d{2}", sub.name):
                        categories.append(f"{entry.name}/{sub.name}")
                # Also add the parent if it has direct items
                if has_items:
                    categories.append(entry.name)
            else:
                categories.append(entry.name)

        return categories

    @staticmethod
    def _build_categories_block(existing: list[str]) -> str:
        """Build the categories instruction block for the prompt."""
        if not existing:
            return (
                "No categories exist yet in the archive.\n"
                "Create an appropriate category for this content.\n"
                "Examples of good categories: anime-to-watch, programming/prompts, "
                "marketing, tools, inspiration, fitness, music, finance, design/ui"
            )

        cat_list = "\n".join(f"  - {c}" for c in existing)
        item_counts = {}
        for cat in existing:
            cat_path = config.ARCHIVE_ROOT / cat
            if cat_path.exists():
                count = sum(1 for d in cat_path.iterdir() if d.is_dir())
                item_counts[cat] = count

        counts_info = ""
        if item_counts:
            counts_info = "\n\nItems per category:\n" + "\n".join(
                f"  - {c}: {n} items" for c, n in item_counts.items() if n > 0
            )

        return (
            f"Existing categories in the archive:\n{cat_list}{counts_info}\n\n"
            "Use one of these if the content fits. "
            "If NONE of them are appropriate, you may create a new category — "
            "but it must be generic and reusable (not specific to one video)."
        )

    @staticmethod
    def _sanitize_category(category: str) -> str:
        """Ensure category is filesystem-safe and well-formatted."""
        # Lowercase, strip whitespace
        category = category.lower().strip().strip("/")
        # Replace spaces with hyphens
        category = re.sub(r"\s+", "-", category)
        # Remove anything that isn't alphanumeric, hyphen, or slash
        category = re.sub(r"[^a-z0-9\-/]", "", category)
        # Collapse multiple hyphens/slashes
        category = re.sub(r"-+", "-", category)
        category = re.sub(r"/+", "/", category)
        # Max 2 levels deep
        parts = category.split("/")
        if len(parts) > 2:
            category = "/".join(parts[:2])
        # Fallback
        if not category:
            category = "other"
        return category

    def _build_prompt(
        self,
        instagram_metadata: dict,
        transcript_data: dict,
        vision_analysis: dict,
    ) -> str:
        """Build the classification prompt from all signal sources."""
        parts: list[str] = []

        parts.append("=== INSTAGRAM METADATA ===")
        parts.append(f"URL: {instagram_metadata.get('url', 'N/A')}")
        parts.append(f"Original author: {instagram_metadata.get('original_author', 'N/A')}")
        parts.append(f"Shared by: {instagram_metadata.get('username', 'N/A')}")
        parts.append(f"Date posted: {instagram_metadata.get('date_posted', 'N/A')}")
        caption = instagram_metadata.get("caption") or "(no caption)"
        parts.append(f"Caption: {caption}")
        hashtags = instagram_metadata.get("hashtags", [])
        parts.append(f"Hashtags: {', '.join(hashtags) if hashtags else '(none)'}")

        # Engagement
        likes = instagram_metadata.get("like_count")
        comments = instagram_metadata.get("comment_count")
        duration = instagram_metadata.get("video_duration")
        if likes is not None or comments is not None:
            parts.append(f"Engagement: {likes or 0} likes, {comments or 0} comments")
        if duration is not None:
            parts.append(f"Duration: {duration:.1f}s")

        parts.append("")
        parts.append("=== AUDIO TRANSCRIPT (Whisper) ===")
        transcript = transcript_data.get("transcript", "")
        if transcript:
            parts.append(f"Language detected: {transcript_data.get('language', 'unknown')}")
            parts.append(f"Transcript:\n{transcript}")
        else:
            parts.append("(no speech detected or transcription failed)")

        parts.append("")
        parts.append("=== VISUAL ANALYSIS ===")
        if vision_analysis and not vision_analysis.get("parse_error") and not vision_analysis.get("raw_reply"):
            parts.append(json.dumps(vision_analysis, indent=2, ensure_ascii=False))
        else:
            parts.append("(visual analysis not available)")

        parts.append("")
        parts.append(
            "Based on ALL the signals above, classify this content. "
            "Return the JSON classification."
        )

        return "\n".join(parts)

    @staticmethod
    def _fallback_classification(
        instagram_metadata: dict,
        transcript_data: dict,
        vision_analysis: dict,
        error_reason: str,
    ) -> dict:
        """Return a fallback classification preserving raw signals."""
        logger.warning("Using fallback classification: {}", error_reason)
        return {
            "title": (instagram_metadata.get("caption") or "Unknown")[:100],
            "category": "other",
            "subcategory": None,
            "tags": instagram_metadata.get("hashtags", [])[:8],
            "summary": "Classificação automática falhou. Sinais brutos preservados.",
            "extracted_tips": [],
            "identified_work": None,
            "language_detected": transcript_data.get("language", "unknown"),
            "has_spoken_content": transcript_data.get("has_spoken_content", False),
            "content_signals": {
                "from_caption": bool(instagram_metadata.get("caption")),
                "from_audio": bool(transcript_data.get("transcript")),
                "from_visual": bool(vision_analysis),
            },
            "status": "classification_failed",
            "error_reason": error_reason,
            "raw_vision": vision_analysis,
            "raw_transcript": transcript_data.get("transcript", ""),
        }
