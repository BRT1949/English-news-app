"""End-to-end daily pipeline: fetch -> 0-token filter -> minimal-token format -> accumulate -> MP3 + RSS."""

from __future__ import annotations

import argparse
import email.utils
import json
import os
import random
from datetime import datetime, timezone
from pathlib import Path

from .build_feed import build_podcast_rss
from .extract_vocab import extract_vocab_items
from .fetch_sources import SHOWS, fetch_latest_episode
from .generate_audio import generate_briefing_mp3

ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = ROOT / "data" / "vocab.json"
DOCS_DIR = ROOT / "docs"
DOCS_DATA_PATH = DOCS_DIR / "data" / "vocab.json"
AUDIO_DIR = DOCS_DIR / "audio"
FEED_PATH = DOCS_DIR / "feed.xml"


def _load_db() -> dict:
    if DATA_PATH.exists():
        try:
            return json.loads(DATA_PATH.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"updated_at": None, "episodes": [], "items": []}


def _save_db(db: dict) -> None:
    db["updated_at"] = datetime.now(timezone.utc).isoformat()
    raw = json.dumps(db, ensure_ascii=False, indent=2)
    DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DOCS_DATA_PATH.parent.mkdir(parents=True, exist_ok=True)
    DATA_PATH.write_text(raw, encoding="utf-8")
    DOCS_DATA_PATH.write_text(raw, encoding="utf-8")


def _select_review_items(all_items: list[dict], today_ids: set[str], limit: int = 8) -> list[dict]:
    """Select a hands-free review mix: unmastered older items + a couple from today."""
    active = [it for it in all_items if not it.get("mastered")]
    older = [it for it in active if it.get("id") not in today_ids]
    today = [it for it in active if it.get("id") in today_ids]

    def priority(it: dict) -> tuple[int, float]:
        seen = int(it.get("seen_count", 0))
        return (seen, random.random())

    older.sort(key=priority)
    selected = older[: max(limit - 3, 4)]
    selected.extend(today[: limit - len(selected)])
    if len(selected) < limit:
        remaining = [it for it in active if it not in selected]
        selected.extend(remaining[: limit - len(selected)])
    return selected[:limit]


def _prune_old_audio(keep_days: int = 21) -> None:
    if not AUDIO_DIR.exists():
        return
    now_ts = datetime.now(timezone.utc).timestamp()
    for path in AUDIO_DIR.glob("*.mp3"):
        if path.name.startswith("latest_"):
            continue
        age_days = (now_ts - path.stat().st_mtime) / 86400
        if age_days > keep_days:
            path.unlink(missing_ok=True)


def run_pipeline(
    shows: list[str],
    limit_per_show: int = 8,
    skip_audio: bool = False,
    no_gemini: bool = False,
    transcript_file: str | None = None,
    transcript_show: str = "abc",
    base_url: str = "",
) -> dict:
    db = _load_db()
    existing_items: list[dict] = db.get("items", [])
    existing_terms = {it["term"].lower().strip() for it in existing_items if it.get("term")}
    existing_ids = {it["id"] for it in existing_items if it.get("id")}

    today_str = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    newly_added: list[dict] = []
    run_episodes: list[dict] = []

    if transcript_file:
        path = Path(transcript_file)
        raw_text = path.read_text(encoding="utf-8")
        cfg = SHOWS.get(transcript_show, SHOWS["abc"])
        items, mode = extract_vocab_items(
            text=raw_text,
            show_id=cfg["id"],
            show_name=cfg["name"],
            date_str=today_str,
            existing_terms=existing_terms,
            limit=limit_per_show,
            use_gemini=not no_gemini,
        )
        print(f"[info] manual transcript ({cfg['short_name']}): extracted {len(items)} items via {mode}")
        for it in items:
            d = it.to_dict()
            if d["id"] not in existing_ids:
                existing_items.insert(0, d)
                newly_added.append(d)
                existing_ids.add(d["id"])
                existing_terms.add(d["term"].lower().strip())
        run_episodes.append(
            {
                "show_id": cfg["id"],
                "show_name": cfg["name"],
                "short_name": cfg["short_name"],
                "title": f"Manual transcript ({path.name})",
                "published": today_str,
                "episode_url": "",
                "audio_url": "",
                "transcript_source": "manual_file",
                "extracted_count": len(items),
                "mode": mode,
            }
        )
    else:
        for show_id in shows:
            try:
                ep = fetch_latest_episode(show_id)
                print(
                    f"[info] fetched {ep.short_name}: {ep.title} "
                    f"(source={ep.transcript_source}, chars={len(ep.transcript_text)})"
                )
                items, mode = extract_vocab_items(
                    text=ep.transcript_text,
                    show_id=ep.show_id,
                    show_name=ep.show_name,
                    date_str=ep.published,
                    existing_terms=existing_terms,
                    limit=limit_per_show,
                    use_gemini=not no_gemini,
                )
                print(f"[info] {ep.short_name}: extracted {len(items)} items via {mode}")
                for it in items:
                    d = it.to_dict()
                    if d["id"] not in existing_ids:
                        existing_items.insert(0, d)
                        newly_added.append(d)
                        existing_ids.add(d["id"])
                        existing_terms.add(d["term"].lower().strip())
                run_episodes.append(
                    {
                        "show_id": ep.show_id,
                        "show_name": ep.show_name,
                        "short_name": ep.short_name,
                        "title": ep.title,
                        "published": ep.published,
                        "episode_url": ep.episode_url,
                        "audio_url": ep.audio_url,
                        "transcript_source": ep.transcript_source,
                        "extracted_count": len(items),
                        "mode": mode,
                    }
                )
            except Exception as exc:
                print(f"[error] failed processing show {show_id}: {exc}")

    # Merge episode history (keep most recent 40, deduplicate by show_id+published)
    prev_eps: list[dict] = db.get("episodes", [])
    seen_ep_keys = {(e.get("show_id"), e.get("published")) for e in run_episodes}
    merged_eps = run_episodes + [
        e for e in prev_eps if (e.get("show_id"), e.get("published")) not in seen_ep_keys
    ]
    db["episodes"] = merged_eps[:40]
    db["items"] = existing_items

    # Audio briefing generation (preview = today's items, review = mixed SRS-lite)
    today_ids = {it["id"] for it in newly_added}
    preview_items = newly_added[:10] if newly_added else existing_items[:8]
    review_items = _select_review_items(existing_items, today_ids, limit=8)

    rss_episodes: list[dict] = []
    if not skip_audio and preview_items:
        AUDIO_DIR.mkdir(parents=True, exist_ok=True)
        preview_mp3 = AUDIO_DIR / "latest_preview.mp3"
        dated_preview_mp3 = AUDIO_DIR / f"preview-{today_str}.mp3"

        intro_preview = f"今日のニュース予習ブリーフィング。{len(preview_items)}個の表現を確認します。"
        ok_prev = generate_briefing_mp3(
            preview_items,
            preview_mp3,
            intro_ja=intro_preview,
            outro_ja="以上です。本番のニュースで聞き取れるか試してみてください。",
        )
        if ok_prev:
            dated_preview_mp3.write_bytes(preview_mp3.read_bytes())
            rss_episodes.append(
                {
                    "guid": f"preview-{today_str}",
                    "title": f"[{today_str}] 聞く前予習 ({len(preview_items)}表現)",
                    "description": " / ".join(it["term"] for it in preview_items),
                    "pub_date_rfc": email.utils.format_datetime(datetime.now(timezone.utc)),
                    "audio_rel_path": f"audio/{dated_preview_mp3.name}",
                    "length_bytes": dated_preview_mp3.stat().st_size,
                }
            )
            print(f"[info] generated {preview_mp3} ({preview_mp3.stat().st_size} bytes)")

        if review_items:
            review_mp3 = AUDIO_DIR / "latest_review.mp3"
            dated_review_mp3 = AUDIO_DIR / f"review-{today_str}.mp3"
            intro_review = f"耳だけ復習モード。{len(review_items)}個の表現を流します。"
            ok_rev = generate_briefing_mp3(
                review_items,
                review_mp3,
                intro_ja=intro_review,
                outro_ja="お疲れさまでした。",
            )
            if ok_rev:
                dated_review_mp3.write_bytes(review_mp3.read_bytes())
                rss_episodes.append(
                    {
                        "guid": f"review-{today_str}",
                        "title": f"[{today_str}] 耳だけ復習 ({len(review_items)}表現)",
                        "description": " / ".join(it["term"] for it in review_items),
                        "pub_date_rfc": email.utils.format_datetime(datetime.now(timezone.utc)),
                        "audio_rel_path": f"audio/{dated_review_mp3.name}",
                        "length_bytes": dated_review_mp3.stat().st_size,
                    }
                )
                print(f"[info] generated {review_mp3} ({review_mp3.stat().st_size} bytes)")

        _prune_old_audio()

    # Keep feed.xml updated with any existing dated audio files
    if not rss_episodes and AUDIO_DIR.exists():
        for mp3 in sorted(AUDIO_DIR.glob("preview-*.mp3"), reverse=True)[:10]:
            rss_episodes.append(
                {
                    "guid": mp3.stem,
                    "title": f"聞く前予習 ({mp3.stem.replace('preview-', '')})",
                    "description": "ニュース予習ブリーフィング",
                    "pub_date_rfc": email.utils.format_datetime(
                        datetime.fromtimestamp(mp3.stat().st_mtime, tz=timezone.utc)
                    ),
                    "audio_rel_path": f"audio/{mp3.name}",
                    "length_bytes": mp3.stat().st_size,
                }
            )
    build_podcast_rss(rss_episodes, FEED_PATH, base_url=base_url or os.environ.get("PAGES_BASE_URL", ""))

    _save_db(db)
    print(f"[done] total accumulated items: {len(db['items'])} (+{len(newly_added)} new)")
    return db


def main() -> None:
    parser = argparse.ArgumentParser(description="Daily English news vocab briefing pipeline")
    parser.add_argument(
        "--shows",
        nargs="+",
        default=["abc", "npr"],
        choices=list(SHOWS.keys()),
        help="Shows to fetch (default: abc npr)",
    )
    parser.add_argument("--limit", type=int, default=8, help="Max expressions per show (default: 8)")
    parser.add_argument("--skip-audio", action="store_true", help="Skip MP3 generation")
    parser.add_argument("--no-gemini", action="store_true", help="Force 0-token fallback mode")
    parser.add_argument("--transcript-file", type=str, default=None, help="Manual transcript text file")
    parser.add_argument("--transcript-show", type=str, default="abc", choices=list(SHOWS.keys()))
    parser.add_argument("--base-url", type=str, default="", help="GitHub Pages base URL for feed.xml")
    args = parser.parse_args()

    run_pipeline(
        shows=args.shows,
        limit_per_show=args.limit,
        skip_audio=args.skip_audio,
        no_gemini=args.no_gemini,
        transcript_file=args.transcript_file,
        transcript_show=args.transcript_show,
        base_url=args.base_url,
    )


if __name__ == "__main__":
    main()
