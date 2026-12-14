"""
Final Stitcher Module (v6 - Background Music Mixing)
----------------------------------------------------

Uses FFmpeg filter_complex concat
✔ Works on Windows
✔ Preserves audio
✔ Forces identical audio format
✔ Safe re-encode
✔ Run-aware (no cross-run collisions)
"""

from typing import Optional
import json
import subprocess
from pathlib import Path


SCENE_PATH = Path("schemas/scene_manifest.json")
VIDEOS_DIR = Path("outputs/videos")
OUTPUT_DIR = Path("outputs/final")
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)


def stitch_final_video(run_id: str, manifest: dict, music_path: Optional[Path] = None):
    scenes = manifest.get("scenes", [])
    if not scenes:
        raise RuntimeError("No scenes found to stitch.")

    ffmpeg_inputs = []
    filter_parts = []

    for idx, scene in enumerate(scenes):
        scene_id = scene["scene_id"]
        clip_path = VIDEOS_DIR / f"{run_id}_scene_{scene_id}.mp4"

        if not clip_path.exists():
            raise FileNotFoundError(f"Missing clip: {clip_path}")

        ffmpeg_inputs.extend(["-i", str(clip_path)])
        filter_parts.append(f"[{idx}:v][{idx}:a]")

    # --- NEW: Dynamic Filter Complex for Music ---
    concat_filter = "".join(filter_parts) + f"concat=n={len(scenes)}:v=1:a=1[outv][outa]"

    if music_path and music_path.exists():
        print(f"[STITCH] Adding background music: {music_path.name}")
        # Add music file as the last input
        ffmpeg_inputs.extend(["-i", str(music_path)])
        music_stream_index = len(scenes)

        # Create a filter that concatenates scenes, then mixes narration with background music.
        # The 'amix' filter automatically handles looping/trimming the shorter stream (music).
        filter_complex = (
            f"{concat_filter};"
            f"[{music_stream_index}:a]volume=0.15,aloop=loop=-1:size=2e9[bg_music];" # Loop music indefinitely and lower volume
            f"[outa][bg_music]amix=inputs=2:duration=first:dropout_transition=3[final_audio]" # Mix narration and music
        )
    else:
        # Original filter if no music is provided, just boosting narration volume.
        filter_complex = f"{concat_filter}; [outa]volume=1.5[final_audio]"

    final_video_path = OUTPUT_DIR / f"{run_id}_final.mp4"

    cmd = [
        "ffmpeg",
        "-y",
        *ffmpeg_inputs,
        "-filter_complex",
        filter_complex,

        # explicit mapping
        "-map", "[outv]",
        "-map", "[final_audio]",

        # force audio compatibility
        "-ar", "44100",
        "-ac", "2",

        # codecs
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "160k",

        # playback safety
        "-movflags", "+faststart",

        str(final_video_path)
    ]

    print(f"[STITCH] Stitching final video for run: {run_id}")
    subprocess.run(cmd, check=True)

    print(f"[STITCH] Final video ready: {final_video_path}")
    return final_video_path
