"""Instagram client – login via browser cookies, read DMs via Web API."""

from __future__ import annotations

import json
import random
import re
import time
from dataclasses import dataclass
from pathlib import Path

import requests
from loguru import logger

import config


@dataclass
class SharedMedia:
    """Represents a shared Instagram post/reel extracted from a DM."""

    url: str
    post_id: str
    sender_username: str
    caption: str | None
    hashtags: list[str]
    posted_at: str | None
    thread_id: str
    message_id: str
    # ── Enriched fields ──────────────────────────────────────────────
    original_author: str | None = None
    original_author_pic: str | None = None
    like_count: int | None = None
    comment_count: int | None = None
    video_duration: float | None = None
    has_audio: bool | None = None
    media_type: str | None = None  # "clips", "feed", "photo", "carousel"
    coauthors: list[str] | None = None
    resolution: str | None = None  # "1080x1920"
    is_video: bool = True
    slide_count: int = 1
    image_urls: list[str] | None = None  # direct image URLs for photo/carousel posts


def _best_image_url(media_obj: dict) -> str | None:
    """Extract the highest-resolution image URL from an Instagram media object."""
    image_versions = media_obj.get("image_versions2", {})
    candidates = image_versions.get("candidates", [])
    if not candidates:
        return None
    # Sort by resolution (width * height), pick largest
    candidates.sort(key=lambda c: c.get("width", 0) * c.get("height", 0), reverse=True)
    return candidates[0].get("url")


class InstagramClient:
    """Read Instagram DMs using the Web API with browser session cookies."""

    BASE = "https://www.instagram.com"

    def __init__(self) -> None:
        self.session = requests.Session()
        self._user_id: str | None = None
        self._username: str | None = None
        # Cache user_id → username to avoid repeated lookups
        self._username_cache: dict[str, str] = {}

    # ── Headers ──────────────────────────────────────────────────────────
    def _default_headers(self) -> dict[str, str]:
        csrf = self.session.cookies.get("csrftoken", "")
        return {
            "X-CSRFToken": csrf,
            "X-Requested-With": "XMLHttpRequest",
            "X-IG-App-ID": "936619743392459",
            "Referer": "https://www.instagram.com/direct/inbox/",
            "Accept": "*/*",
        }

    # ── Authentication ───────────────────────────────────────────────────
    def login(self) -> None:
        """Load session from saved cookies (created by inject_session.py or manual_login.py)."""
        if not config.SESSION_FILE.exists():
            raise RuntimeError(
                "No session file found. Run: python inject_session.py\n"
                "or python manual_login.py"
            )

        logger.info("Loading session from {}", config.SESSION_FILE)
        data = json.loads(config.SESSION_FILE.read_text())

        # Extract cookies from instagrapi-format session or raw cookie dict
        cookies = data.get("cookies", {})
        if not cookies:
            auth = data.get("authorization_data", {})
            cookies = {
                "sessionid": auth.get("sessionid", ""),
                "ds_user_id": auth.get("ds_user_id", ""),
            }

        session_id = cookies.get("sessionid", "")
        ds_user_id = cookies.get("ds_user_id", "")
        csrf_token = cookies.get("csrftoken", "")

        if not session_id or not ds_user_id:
            raise RuntimeError("Session file is missing sessionid or ds_user_id")

        # Set cookies on the requests session
        self.session.cookies.set("sessionid", session_id, domain=".instagram.com")
        self.session.cookies.set("ds_user_id", ds_user_id, domain=".instagram.com")
        if csrf_token:
            self.session.cookies.set("csrftoken", csrf_token, domain=".instagram.com")

        self._user_id = ds_user_id

        # Validate session
        logger.info("Validating session…")
        r = self.session.get(
            f"{self.BASE}/",
            headers={"Referer": "https://www.instagram.com/"},
            timeout=15,
            allow_redirects=False,
        )

        if r.status_code == 302 or "/accounts/login" in r.text:
            raise RuntimeError("Session expired. Re-run inject_session.py with fresh cookies.")

        if ds_user_id in r.text:
            logger.info("Session valid (user_id={})", ds_user_id)
        else:
            logger.warning("Session might be expired — proceeding anyway")

    # ── DM reading ───────────────────────────────────────────────────────
    def get_shared_media_from_dms(self) -> list[SharedMedia]:
        """Scan DM inbox for shared posts/reels from SENDER_USERNAME."""
        if not config.SENDER_USERNAME:
            logger.warning("SENDER_USERNAME not configured – scanning all DMs")

        logger.info("Fetching DM inbox…")
        threads = self._get_inbox_threads()

        if not threads:
            logger.info("No DM threads found")
            return []

        logger.info("Found {} DM threads, scanning for shared media…", len(threads))
        shared: list[SharedMedia] = []

        for thread in threads:
            self._random_delay_short()
            thread_id = thread.get("thread_id", "")

            # Check if this thread involves the sender we care about
            if config.SENDER_USERNAME:
                thread_users = [u.get("username", "") for u in thread.get("users", [])]
                if config.SENDER_USERNAME not in thread_users:
                    continue

            # Fetch ALL messages from this thread (paginated)
            items = self._get_all_thread_items(thread_id, thread)

            for item in items:
                media = self._extract_shared_media(item, thread)
                if media:
                    shared.append(media)

        logger.info("Found {} shared media items in DMs", len(shared))
        return shared

    def _get_inbox_threads(self) -> list[dict]:
        """Fetch DM inbox threads via Web API."""
        all_threads: list[dict] = []
        cursor: str | None = None

        for page in range(3):  # max 3 pages (~60 threads)
            params: dict[str, str] = {"limit": "20", "fetch_reason": "manual_refresh"}
            if cursor:
                params["cursor"] = cursor

            try:
                r = self.session.get(
                    f"{self.BASE}/api/v1/direct_v2/inbox/",
                    headers=self._default_headers(),
                    params=params,
                    timeout=20,
                )
            except requests.RequestException as exc:
                logger.error("Failed to fetch inbox: {}", exc)
                break

            if r.status_code != 200:
                logger.error("Inbox request failed ({}): {}", r.status_code, r.text[:200])
                break

            try:
                data = r.json()
            except ValueError:
                logger.error("Inbox response is not JSON: {}", r.text[:200])
                break

            inbox = data.get("inbox", {})
            threads = inbox.get("threads", [])
            all_threads.extend(threads)

            if not inbox.get("has_older"):
                break
            cursor = inbox.get("oldest_cursor")
            if not cursor:
                break

            self._random_delay_short()

        return all_threads

    def _get_all_thread_items(self, thread_id: str, thread_data: dict) -> list[dict]:
        """Fetch ALL messages from a DM thread, paginating through older messages."""
        # Start with items already in the thread data from inbox
        all_items: list[dict] = list(thread_data.get("items", []))
        cursor: str | None = None
        seen_ids: set[str] = {str(i.get("item_id", "")) for i in all_items}

        # Paginate to get older messages
        for page in range(20):  # safety limit: max ~400 messages
            try:
                params: dict[str, str] = {"limit": "20"}
                if cursor:
                    params["cursor"] = cursor

                r = self.session.get(
                    f"{self.BASE}/api/v1/direct_v2/threads/{thread_id}/",
                    headers=self._default_headers(),
                    params=params,
                    timeout=20,
                )

                if r.status_code != 200:
                    logger.warning("Thread fetch failed ({})", r.status_code)
                    break

                data = r.json()
                thread_obj = data.get("thread", {})
                items = thread_obj.get("items", [])

                # Add only new items (avoid duplicates)
                new_count = 0
                for item in items:
                    item_id = str(item.get("item_id", ""))
                    if item_id not in seen_ids:
                        all_items.append(item)
                        seen_ids.add(item_id)
                        new_count += 1

                if new_count == 0:
                    break

                # Check if there are older messages
                if not thread_obj.get("has_older"):
                    break

                cursor = thread_obj.get("oldest_cursor")
                if not cursor:
                    break

                self._random_delay_short()

            except Exception as exc:
                logger.warning("Failed to fetch thread {} page {}: {}", thread_id, page, exc)
                break

        logger.info("Thread {}: loaded {} total messages", thread_id[:12], len(all_items))
        return all_items

    def _extract_shared_media(
        self, item: dict, thread: dict
    ) -> SharedMedia | None:
        """Extract a shared post/reel URL from a DM item."""
        # Get sender username
        sender_id = str(item.get("user_id", ""))
        sender_username = self._resolve_username(sender_id, thread)

        # Filter by sender if configured
        if config.SENDER_USERNAME and sender_username != config.SENDER_USERNAME:
            return None

        thread_id = str(thread.get("thread_id", ""))
        item_id = str(item.get("item_id", ""))
        item_type = item.get("item_type", "")

        url: str | None = None
        caption: str | None = None
        hashtags: list[str] = []
        posted_at: str | None = None
        post_id: str | None = None
        media: dict | None = None

        # Case 1: media_share (forwarded post/reel)
        # Instagram uses two different keys depending on how the media was shared:
        #   - "media_share" for directly shared posts
        #   - "direct_media_share" → "media" for posts shared via DM share button
        if item_type == "media_share":
            media = item.get("media_share")
            if not media:
                dms = item.get("direct_media_share", {})
                media = dms.get("media", {})
            if not media:
                media = {}
            post_id = str(media.get("pk", media.get("id", "")))
            code = media.get("code", "")
            if code:
                media_type_int = media.get("media_type", 0)
                product = media.get("product_type", "")
                # media_type 2 = video/reel, 1 = photo, 8 = carousel
                if media_type_int == 2 and product == "clips":
                    url = f"https://www.instagram.com/reel/{code}/"
                else:
                    url = f"https://www.instagram.com/p/{code}/"
            caption_data = media.get("caption")
            if isinstance(caption_data, dict):
                caption = caption_data.get("text", "")
            elif isinstance(caption_data, str):
                caption = caption_data
            if caption:
                hashtags = re.findall(r"#(\w+)", caption)
            posted_at = str(media.get("taken_at", ""))

        # Case 2: clip (reel share)
        elif item_type == "clip":
            clip = item.get("clip", {})
            media = clip.get("clip", clip)
            post_id = str(media.get("pk", media.get("id", "")))
            code = media.get("code", "")
            if code:
                url = f"https://www.instagram.com/reel/{code}/"
            caption_data = media.get("caption")
            if isinstance(caption_data, dict):
                caption = caption_data.get("text", "")
            elif isinstance(caption_data, str):
                caption = caption_data
            if caption:
                hashtags = re.findall(r"#(\w+)", caption)
            posted_at = str(media.get("taken_at", ""))

        # Case 3: felix_share (another reel share format)
        elif item_type == "felix_share":
            felix = item.get("felix_share", {})
            media = felix.get("video", {})
            post_id = str(media.get("pk", media.get("id", "")))
            code = media.get("code", "")
            if code:
                url = f"https://www.instagram.com/reel/{code}/"
            caption_data = media.get("caption")
            if isinstance(caption_data, dict):
                caption = caption_data.get("text", "")
            if caption:
                hashtags = re.findall(r"#(\w+)", caption)
            posted_at = str(media.get("taken_at", ""))

        # Case 4: text message containing an Instagram URL
        elif item_type == "text":
            text = item.get("text", "")
            ig_url = re.search(
                r"https?://(?:www\.)?instagram\.com/(?:reel|p)/([A-Za-z0-9_-]+)",
                text,
            )
            if ig_url:
                url = ig_url.group(0)
                post_id = ig_url.group(1)

        # Case 5: link message
        elif item_type == "link":
            link_data = item.get("link", {})
            link_text = link_data.get("text", "")
            link_url = link_data.get("link_url", "") or link_text
            ig_url = re.search(
                r"https?://(?:www\.)?instagram\.com/(?:reel|p)/([A-Za-z0-9_-]+)",
                link_url,
            )
            if ig_url:
                url = ig_url.group(0)
                post_id = ig_url.group(1)

        if not url or not post_id:
            return None

        # ── Extract enriched metadata from the media object ──────────
        enriched = self._extract_enriched(media) if media else {}

        return SharedMedia(
            url=url,
            post_id=str(post_id),
            sender_username=sender_username,
            caption=caption,
            hashtags=hashtags,
            posted_at=posted_at,
            thread_id=thread_id,
            message_id=item_id,
            original_author=enriched.get("original_author"),
            original_author_pic=enriched.get("original_author_pic"),
            like_count=enriched.get("like_count"),
            comment_count=enriched.get("comment_count"),
            video_duration=enriched.get("video_duration"),
            has_audio=enriched.get("has_audio"),
            media_type=enriched.get("media_type"),
            coauthors=enriched.get("coauthors"),
            resolution=enriched.get("resolution"),
            is_video=enriched.get("is_video", True),
            slide_count=enriched.get("slide_count", 1),
            image_urls=enriched.get("image_urls"),
        )

    @staticmethod
    def _extract_enriched(media: dict) -> dict:
        """Extract enriched metadata fields from an Instagram media object."""
        enriched: dict = {}

        # Original author (the creator, not the person who shared it)
        user = media.get("user")
        if isinstance(user, dict):
            enriched["original_author"] = user.get("username")
            enriched["original_author_pic"] = user.get("profile_pic_url")

        # Engagement stats
        like_count = media.get("like_count")
        if like_count is not None:
            enriched["like_count"] = int(like_count)
        comment_count = media.get("comment_count")
        if comment_count is not None:
            enriched["comment_count"] = int(comment_count)

        # Video metadata
        duration = media.get("video_duration")
        if duration is not None:
            enriched["video_duration"] = float(duration)
        enriched["has_audio"] = media.get("has_audio")

        # Media type / product type
        product_type = media.get("product_type")  # "clips", "feed", "igtv"
        media_type_int = media.get("media_type")  # 1=photo, 2=video, 8=carousel
        type_map = {1: "photo", 2: "video", 8: "carousel"}
        if product_type:
            enriched["media_type"] = product_type
        elif media_type_int:
            enriched["media_type"] = type_map.get(media_type_int, str(media_type_int))

        # Resolution
        width = media.get("original_width")
        height = media.get("original_height")
        if width and height:
            enriched["resolution"] = f"{width}x{height}"

        # Co-authors / collaborators
        coauthors_data = media.get("coauthor_producers")
        if coauthors_data and isinstance(coauthors_data, list):
            enriched["coauthors"] = [
                c.get("username", "") for c in coauthors_data
                if isinstance(c, dict) and c.get("username")
            ]

        # ── Determine if video or photo/carousel ────────────────────
        # media_type: 1=photo, 2=video, 8=carousel
        is_video = media_type_int == 2
        enriched["is_video"] = is_video

        # ── Extract image URLs for photos and carousels ─────────────
        image_urls: list[str] = []

        if media_type_int == 8:
            # Carousel: extract best image from each slide
            carousel_media = media.get("carousel_media", [])
            enriched["slide_count"] = len(carousel_media)
            enriched["media_type"] = "carousel"
            for slide in carousel_media:
                slide_url = _best_image_url(slide)
                if slide_url:
                    image_urls.append(slide_url)
                # Check if any slide is a video
                if slide.get("media_type") == 2:
                    # At least one slide is video — keep is_video for that slide
                    # but overall it's still a carousel
                    video_versions = slide.get("video_versions", [])
                    if video_versions:
                        image_urls.append(video_versions[0].get("url", ""))

        elif media_type_int == 1:
            # Single photo
            enriched["slide_count"] = 1
            photo_url = _best_image_url(media)
            if photo_url:
                image_urls.append(photo_url)

        if image_urls:
            enriched["image_urls"] = image_urls

        return enriched

    def _resolve_username(self, user_id: str, thread: dict) -> str:
        """Resolve a user_id to a username using thread data or cache."""
        if user_id in self._username_cache:
            return self._username_cache[user_id]

        # Try to find in thread users list
        users = thread.get("users", [])
        for user in users:
            uid = str(user.get("pk", ""))
            uname = user.get("username", "")
            if uname:
                self._username_cache[uid] = uname
            if uid == user_id and uname:
                return uname

        # Also check inviter
        inviter = thread.get("inviter", {})
        if str(inviter.get("pk", "")) == user_id:
            uname = inviter.get("username", user_id)
            self._username_cache[user_id] = uname
            return uname

        return user_id

    def mark_dm_seen(self, thread_id: str) -> None:
        """Mark a DM thread as seen/read."""
        try:
            self.session.post(
                f"{self.BASE}/api/v1/direct_v2/threads/{thread_id}/mark_visual_item_seen/",
                headers=self._default_headers(),
                data={"use_unified_inbox": "true"},
                timeout=15,
            )
            logger.debug("Marked thread {} as seen", thread_id)
        except Exception as exc:
            logger.warning("Failed to mark thread {} as seen: {}", thread_id, exc)

    def _random_delay_short(self) -> None:
        """Short delay between web API calls (no need for 30-90s like mobile API)."""
        delay = random.uniform(2, 5)
        logger.debug("API delay: {:.1f}s", delay)
        time.sleep(delay)
