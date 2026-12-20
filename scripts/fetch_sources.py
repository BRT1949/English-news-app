"""Fetch latest podcast metadata and zero-token transcripts from RSS / official pages."""

from __future__ import annotations

import html
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import feedparser
import requests
from bs4 import BeautifulSoup

USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"
)

SHOWS = {
    "abc": {
        "id": "abc",
        "name": "ABC World News Tonight with David Muir",
        "short_name": "ABC World News",
        "rss_url": "https://feeds.megaphone.fm/ESP4140596756",
        "youtube_channel_rss": "https://www.youtube.com/feeds/videos.xml?channel_id=UCBi2mrWuNuyYy4gbM6fU18Q",
    },
    "npr": {
        "id": "npr",
        "name": "Up First from NPR",
        "short_name": "Up First",
        "rss_url": "https://feeds.npr.org/510318/podcast.xml",
    },
}


@dataclass
class EpisodeSource:
    show_id: str
    show_name: str
    short_name: str
    title: str
    published: str
    episode_url: str
    audio_url: str
    description: str
    transcript_text: str
    transcript_source: str  # "npr_page" | "youtube_captions" | "rss_summary" | "manual_file"
    extra_links: list[str] = field(default_factory=list)


def _strip_html(raw: str) -> str:
    if not raw:
        return ""
    soup = BeautifulSoup(raw, "html.parser")
    text = soup.get_text(" ", strip=True)
    return re.sub(r"\s+", " ", html.unescape(text)).strip()


def _extract_links(raw_html: str) -> list[str]:
    if not raw_html:
        return []
    soup = BeautifulSoup(raw_html, "html.parser")
    links: list[str] = []
    for a in soup.find_all("a", href=True):
        href = a["href"].strip()
        if href.startswith("http") and href not in links:
            links.append(href)
    return links


def _format_published(entry) -> str:
    parsed = getattr(entry, "published_parsed", None)
    if parsed:
        dt = datetime(*parsed[:6], tzinfo=timezone.utc)
        return dt.strftime("%Y-%m-%d")
    return datetime.now(timezone.utc).strftime("%Y-%m-%d")


def _extract_audio_url(entry) -> str:
    enclosures = getattr(entry, "enclosures", []) or []
    for enc in enclosures:
        href = enc.get("href") or enc.get("url")
        if href:
            return href
    links = getattr(entry, "links", []) or []
    for link in links:
        if str(link.get("type", "")).startswith("audio/"):
            return link.get("href", "")
    return ""


def _fetch_url_text(url: str, timeout: int = 20) -> str:
    resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    resp.raise_for_status()
    return resp.text


def _extract_npr_transcript(entry, description_html: str) -> tuple[str, str]:
    """Fetch full text from NPR episode/transcript page or linked stories."""
    candidate_urls: list[str] = []
    link = getattr(entry, "link", "")
    if link and "npr.org" in link:
        candidate_urls.append(link)
    for url in _extract_links(description_html):
        if "npr.org" in url and url not in candidate_urls:
            candidate_urls.append(url)

    collected_chunks: list[str] = []
    for url in candidate_urls[:4]:
        try:
            page_html = _fetch_url_text(url)
            soup = BeautifulSoup(page_html, "html.parser")
            # NPR transcript or story body containers
            containers = soup.select(
                "div.transcript, div#storytext, article.story, main"
            )
            paragraphs: list[str] = []
            for container in containers[:1]:
                for p in container.find_all("p"):
                    txt = p.get_text(" ", strip=True)
                    if len(txt) >= 40 and not txt.lower().startswith(
                        ("copyright", "npr transcripts are created", "visit our website")
                    ):
                        paragraphs.append(txt)
            if len(paragraphs) >= 3:
                collected_chunks.append("\n".join(paragraphs))
                # If the main episode page already has a lot of text, stop early
                if len(" ".join(collected_chunks)) > 2500:
                    break
        except Exception:
            continue

    combined = "\n".join(collected_chunks).strip()
    if len(combined) >= 400:
        return combined, "npr_page"
    return "", ""


def _find_latest_abc_youtube_video_id(channel_rss_url: str) -> Optional[str]:
    """Find the most recent World News Tonight full broadcast video ID on ABC News YouTube."""
    try:
        feed = feedparser.parse(channel_rss_url)
        for entry in feed.entries[:25]:
            title = (getattr(entry, "title", "") or "").lower()
            if "world news tonight" in title and (
                "full broadcast" in title or "episode" in title or "david muir" in title
            ):
                vid = getattr(entry, "yt_videoid", None)
                if vid:
                    return vid
                link = getattr(entry, "link", "")
                m = re.search(r"v=([A-Za-z0-9_-]{11})", link)
                if m:
                    return m.group(1)
    except Exception:
        return None
    return None


def _fetch_youtube_captions(video_id: str) -> str:
    """Fetch English captions using youtube-transcript-api (supports v0.x and v1.x)."""
    try:
        from youtube_transcript_api import YouTubeTranscriptApi
    except ImportError:
        return ""

    # Try v1.x instance API first, then v0.x classmethod API
    try:
        api = YouTubeTranscriptApi()
        if hasattr(api, "fetch"):
            fetched = api.fetch(video_id, languages=["en", "en-US"])
            lines = [getattr(seg, "text", "") for seg in fetched]
            return _clean_caption_lines(lines)
    except Exception:
        pass

    try:
        transcript = YouTubeTranscriptApi.get_transcript(
            video_id, languages=["en", "en-US"]
        )
        lines = [seg.get("text", "") for seg in transcript]
        return _clean_caption_lines(lines)
    except Exception:
        return ""


def _clean_caption_lines(lines: list[str]) -> str:
    cleaned: list[str] = []
    for line in lines:
        txt = re.sub(r"\[[^\]]*\]", "", line)  # remove [Music], [Applause]
        txt = re.sub(r">>\s*", "", txt)
        txt = re.sub(r"\s+", " ", html.unescape(txt)).strip()
        if txt:
            cleaned.append(txt)
    return " ".join(cleaned)


def fetch_latest_episode(show_id: str) -> EpisodeSource:
    """Fetch the latest episode metadata and best available zero-token transcript."""
    if show_id not in SHOWS:
        raise ValueError(f"Unknown show_id: {show_id}. Expected one of {list(SHOWS)}")

    cfg = SHOWS[show_id]
    feed = feedparser.parse(cfg["rss_url"])
    if not feed.entries:
        raise RuntimeError(f"No entries found in RSS feed for {show_id}: {cfg['rss_url']}")

    entry = feed.entries[0]
    title = html.unescape(getattr(entry, "title", "") or cfg["name"]).strip()
    published = _format_published(entry)
    episode_url = getattr(entry, "link", "") or ""
    audio_url = _extract_audio_url(entry)

    raw_desc = ""
    if getattr(entry, "content", None):
        raw_desc = entry.content[0].get("value", "")
    if not raw_desc:
        raw_desc = getattr(entry, "summary", "") or getattr(entry, "description", "")
    description = _strip_html(raw_desc)
    extra_links = _extract_links(raw_desc)

    transcript_text = ""
    transcript_source = "rss_summary"

    if show_id == "npr":
        text, src = _extract_npr_transcript(entry, raw_desc)
        if text:
            transcript_text = text
            transcript_source = src
    elif show_id == "abc":
        video_id = _find_latest_abc_youtube_video_id(cfg["youtube_channel_rss"])
        if video_id:
            text = _fetch_youtube_captions(video_id)
            if len(text) >= 400:
                transcript_text = text
                transcript_source = "youtube_captions"
                episode_url = f"https://www.youtube.com/watch?v={video_id}"

    if not transcript_text:
        transcript_text = description
        transcript_source = "rss_summary"

    return EpisodeSource(
        show_id=show_id,
        show_name=cfg["name"],
        short_name=cfg["short_name"],
        title=title,
        published=published,
        episode_url=episode_url,
        audio_url=audio_url,
        description=description,
        transcript_text=transcript_text,
        transcript_source=transcript_source,
        extra_links=extra_links,
    )
