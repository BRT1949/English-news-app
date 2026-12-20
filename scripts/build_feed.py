"""Generate an Apple Podcasts-compatible RSS feed for personal briefing MP3s."""

from __future__ import annotations

import email.utils
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable


def _rfc2822_now() -> str:
    return email.utils.format_datetime(datetime.now(timezone.utc))


def build_podcast_rss(
    episodes: Iterable[dict],
    output_xml: Path,
    base_url: str,
    title: str = "My News Vocab Briefing",
    description: str = "Daily hands-free English news vocabulary preview and review for ABC World News Tonight & Up First.",
) -> Path:
    """
    Create docs/feed.xml pointing to generated MP3 files hosted on GitHub Pages.
    Each episode dict expects: guid, title, description, pub_date_rfc, audio_rel_path, length_bytes
    """
    base_url = base_url.rstrip("/")

    ET.register_namespace("itunes", "http://www.itunes.com/dtds/podcast-1.0.dtd")
    rss = ET.Element("rss", {"version": "2.0"})
    channel = ET.SubElement(rss, "channel")

    ET.SubElement(channel, "title").text = title
    ET.SubElement(channel, "link").text = base_url or "https://example.github.io/news-vocab-app"
    ET.SubElement(channel, "language").text = "ja"
    ET.SubElement(channel, "description").text = description
    ET.SubElement(channel, "lastBuildDate").text = _rfc2822_now()
    ET.SubElement(channel, "{http://www.itunes.com/dtds/podcast-1.0.dtd}explicit").text = "false"

    for ep in episodes:
        item = ET.SubElement(channel, "item")
        ET.SubElement(item, "title").text = ep["title"]
        ET.SubElement(item, "description").text = ep.get("description", "")
        ET.SubElement(item, "guid", {"isPermaLink": "false"}).text = ep["guid"]
        ET.SubElement(item, "pubDate").text = ep.get("pub_date_rfc") or _rfc2822_now()

        audio_url = f"{base_url}/{ep['audio_rel_path'].lstrip('/')}" if base_url else ep["audio_rel_path"]
        ET.SubElement(
            item,
            "enclosure",
            {
                "url": audio_url,
                "length": str(int(ep.get("length_bytes", 0))),
                "type": "audio/mpeg",
            },
        )

    output_xml.parent.mkdir(parents=True, exist_ok=True)
    tree = ET.ElementTree(rss)
    ET.indent(tree, space="  ")
    tree.write(output_xml, encoding="utf-8", xml_declaration=True)
    return output_xml
