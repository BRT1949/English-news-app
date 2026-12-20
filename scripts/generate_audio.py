"""Generate single-file MP3 briefings using free edge-tts (zero API key cost)."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Iterable

EN_VOICE = "en-US-GuyNeural"
JA_VOICE = "ja-JP-NanamiNeural"


def _has_ffmpeg() -> bool:
    return shutil.which("ffmpeg") is not None


async def _tts_to_file(text: str, voice: str, out_path: Path, rate: str = "+0%") -> None:
    import edge_tts

    communicate = edge_tts.Communicate(text=text, voice=voice, rate=rate)
    await communicate.save(str(out_path))


async def _build_briefing_async(
    items: list[dict],
    output_mp3: Path,
    intro_ja: str = "",
    outro_ja: str = "",
    en_voice: str = EN_VOICE,
    ja_voice: str = JA_VOICE,
) -> bool:
    if not items:
        return False

    try:
        import edge_tts  # noqa: F401
    except ImportError:
        print("[warn] edge-tts not installed; skipping MP3 generation.")
        return False

    output_mp3.parent.mkdir(parents=True, exist_ok=True)
    segments: list[Path] = []

    with tempfile.TemporaryDirectory() as tmpdir:
        tmp = Path(tmpdir)
        idx = 0

        async def add_seg(text: str, voice: str, rate: str = "+0%") -> None:
            nonlocal idx
            cleaned = (text or "").strip()
            if not cleaned:
                return
            seg_path = tmp / f"seg_{idx:04d}.mp3"
            idx += 1
            await _tts_to_file(cleaned, voice=voice, out_path=seg_path, rate=rate)
            segments.append(seg_path)

        if intro_ja:
            await add_seg(intro_ja, ja_voice, rate="+5%")

        for item in items:
            term = str(item.get("term", "")).strip()
            example = str(item.get("example", "")).strip()
            meaning = str(item.get("meaning_ja", "")).strip()
            if not term:
                continue

            # English expression -> short example -> Japanese meaning -> English again
            await add_seg(term, en_voice, rate="-5%")
            if example:
                await add_seg(example, en_voice, rate="-3%")
            if meaning and not meaning.startswith("（要確認"):
                await add_seg(meaning, ja_voice, rate="+5%")
            await add_seg(term, en_voice, rate="-5%")

        if outro_ja:
            await add_seg(outro_ja, ja_voice, rate="+5%")

        if not segments:
            return False

        if _has_ffmpeg():
            list_file = tmp / "concat.txt"
            list_file.write_text(
                "\n".join(f"file '{p.as_posix()}'" for p in segments),
                encoding="utf-8",
            )
            cmd = [
                "ffmpeg",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c:a",
                "libmp3lame",
                "-b:a",
                "64k",
                str(output_mp3),
            ]
            subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            # edge-tts outputs uniform MP3 streams; direct byte concat is a clean fallback.
            with output_mp3.open("wb") as out_f:
                for seg in segments:
                    out_f.write(seg.read_bytes())

    return output_mp3.exists() and output_mp3.stat().st_size > 0


def generate_briefing_mp3(
    items: Iterable[dict],
    output_mp3: Path,
    intro_ja: str = "",
    outro_ja: str = "",
) -> bool:
    """Synchronous wrapper to build a briefing MP3."""
    item_list = list(items)
    if not item_list:
        return False
    return asyncio.run(
        _build_briefing_async(
            items=item_list,
            output_mp3=output_mp3,
            intro_ja=intro_ja,
            outro_ja=outro_ja,
        )
    )
