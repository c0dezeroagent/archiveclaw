"""Analyze video frames using the local OpenClaw agent."""

from __future__ import annotations

from pathlib import Path

from loguru import logger

from modules.agent_client import AgentClient

VISION_PROMPT = """You are a visual content analyst. I'm sending you frames extracted from an Instagram reel/video.

Analyze ALL the image files listed below and return ONLY valid JSON (no markdown fences, no explanation) with these fields:
- visual_style: string (e.g. 'Japanese animation', 'screen recording', 'talking head', 'tutorial', 'cinematic')
- detected_text: array of strings (ALL text visible in any frame: subtitles, code, titles, UI elements, terminal output)
- characters_or_people: array of strings (describe each person/character visible)
- setting: string (where it takes place)
- color_palette: string (dominant colors/mood)
- animation_style: string or null (if animated: describe style, e.g. 'Kyoto Animation style', 'shonen manga aesthetic')
- possible_title: string or null (if you can identify the movie/series/anime from visual style and context)
- confidence_title: string (low/medium/high) — only if possible_title is not null
- content_type: string (one of: anime, movie-clip, series-clip, tutorial, coding, marketing, talking-head, other)

Return ONLY the JSON object."""


class VisionAnalyzer:
    """Send extracted frames to the OpenClaw agent for visual analysis."""

    def __init__(self) -> None:
        self.agent = AgentClient(agent_id="main", timeout=180)

    def analyze(self, frames: list[Path], post_id: str) -> dict:
        """
        Analyze all frames via the OpenClaw agent.

        Returns:
            dict with vision analysis fields, or {} on failure.
        """
        if not frames:
            logger.info("No frames to analyze for {}", post_id)
            return {}

        logger.info("Analyzing {} frames via OpenClaw agent for {}", len(frames), post_id)

        prompt = f"{VISION_PROMPT}\n\nPost ID: {post_id}\nTotal frames: {len(frames)}"

        result = self.agent.ask_with_images(
            message=prompt,
            image_paths=frames,
            retries=2,
        )

        if not result or "raw_reply" in result:
            logger.warning("Vision analysis returned non-structured response for {}", post_id)
            return result if result else {}

        logger.info("Vision analysis complete for {}", post_id)
        return result
