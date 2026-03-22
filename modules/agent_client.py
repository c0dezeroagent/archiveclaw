"""OpenClaw agent client – calls the local OpenClaw agent via CLI."""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path

from loguru import logger

# Default agent and timeout
DEFAULT_AGENT = "main"
DEFAULT_TIMEOUT = 120


class AgentClient:
    """Wrapper around `openclaw agent` CLI to send prompts and get JSON back."""

    def __init__(self, agent_id: str = DEFAULT_AGENT, timeout: int = DEFAULT_TIMEOUT) -> None:
        self.agent_id = agent_id
        self.timeout = timeout

    def ask(self, message: str, retries: int = 2) -> dict:
        """
        Send a message to the OpenClaw agent and parse the JSON response.

        Args:
            message: The prompt/instruction to send.
            retries: Number of retries on failure.

        Returns:
            Parsed JSON dict from the agent's response.
        """
        for attempt in range(1, retries + 1):
            try:
                result = self._run_cli(message)
                return self._parse_response(result)
            except Exception as exc:
                logger.warning(
                    "OpenClaw call failed (attempt {}/{}): {}",
                    attempt, retries, exc,
                )
                if attempt < retries:
                    time.sleep(2 * attempt)

        logger.error("OpenClaw agent failed after {} attempts", retries)
        return {}

    def ask_with_images(self, message: str, image_paths: list[Path], retries: int = 2) -> dict:
        """
        Send a message with image context to the agent.

        Since the CLI doesn't support direct image upload, we encode
        image paths in the message and let the agent access them from
        the local filesystem.

        Args:
            message: The prompt/instruction.
            image_paths: List of local image file paths the agent should analyze.
            retries: Number of retries.

        Returns:
            Parsed JSON dict.
        """
        # Build a message that includes file paths for the agent to read
        if image_paths:
            paths_list = "\n".join(f"  - {p}" for p in image_paths)
            full_message = (
                f"{message}\n\n"
                f"Image files to analyze (local paths on this machine):\n{paths_list}\n\n"
                f"Read and analyze ALL of these image files."
            )
        else:
            full_message = message

        return self.ask(full_message, retries=retries)

    def _run_cli(self, message: str) -> str:
        """Execute openclaw agent CLI and return stdout."""
        cmd = [
            "openclaw", "agent",
            "--agent", self.agent_id,
            "--message", message,
            "--json",
            "--timeout", str(self.timeout),
        ]

        logger.debug("Running: openclaw agent --agent {} --json …", self.agent_id)
        logger.debug("Message length: {} chars", len(message))

        proc = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=self.timeout + 30,  # extra buffer beyond openclaw's own timeout
        )

        if proc.returncode != 0:
            stderr = proc.stderr.strip()
            raise RuntimeError(f"openclaw exited with code {proc.returncode}: {stderr}")

        output = proc.stdout.strip()
        if not output:
            raise RuntimeError("openclaw returned empty output")

        logger.debug("OpenClaw response: {} chars", len(output))
        return output

    @staticmethod
    def _parse_response(raw: str) -> dict:
        """
        Parse the agent response into a dict.

        OpenClaw --json returns a wrapper like:
        {
          "runId": "...",
          "status": "ok",
          "result": {
            "payloads": [{"text": "{...the actual JSON...}", "mediaUrl": null}]
          }
        }

        We unwrap this to get the agent's actual JSON reply.
        """
        try:
            data = json.loads(raw)
        except (json.JSONDecodeError, ValueError):
            # Not JSON at all — try to find a JSON object in the text
            return AgentClient._extract_json_from_text(raw)

        if not isinstance(data, dict):
            return {"raw_reply": raw}

        # ── OpenClaw wrapper format: result.payloads[0].text ─────────
        result = data.get("result", {})
        payloads = result.get("payloads", [])
        if payloads:
            payload_text = payloads[0].get("text", "")
            if payload_text:
                # The payload text is the agent's actual reply — parse it
                parsed = AgentClient._extract_json_from_text(payload_text)
                if parsed and "raw_reply" not in parsed:
                    logger.debug("Extracted structured JSON from OpenClaw payload")
                    return parsed
                # If payload text isn't JSON, return it as raw
                return {"raw_reply": payload_text}

        # ── Fallback: maybe it's a simpler wrapper ───────────────────
        for key in ("reply", "message", "output", "text"):
            reply = data.get(key)
            if reply and isinstance(reply, str):
                parsed = AgentClient._extract_json_from_text(reply)
                if parsed and "raw_reply" not in parsed:
                    return parsed

        # ── Maybe the dict itself has the fields we want ─────────────
        if any(k in data for k in ["category", "visual_style", "title", "content_type", "tags"]):
            return data

        logger.warning("Could not extract structured JSON from OpenClaw response")
        return {"raw_reply": raw}

    @staticmethod
    def _extract_json_from_text(text: str) -> dict:
        """Find and parse the first JSON object {...} in a text string."""
        # Try direct parse first
        text = text.strip()
        # Strip markdown fences if present
        if text.startswith("```"):
            text = text.split("\n", 1)[-1]
            if text.endswith("```"):
                text = text[:-3].strip()

        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                return obj
        except (json.JSONDecodeError, ValueError):
            pass

        # Find first { ... } block with balanced braces
        brace_start = text.find("{")
        if brace_start >= 0:
            depth = 0
            for i in range(brace_start, len(text)):
                if text[i] == "{":
                    depth += 1
                elif text[i] == "}":
                    depth -= 1
                    if depth == 0:
                        try:
                            return json.loads(text[brace_start:i + 1])
                        except (json.JSONDecodeError, ValueError):
                            break

        return {"raw_reply": text}
