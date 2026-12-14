"""
Animation & Composition Module (v3 - AI-Planned Ken Burns with FFmpeg)
---------------------------------------------------

Responsibility:
- Use AI-planned animation instructions from the manifest.
- Generate animated clips (pan/zoom) from static images using FFmpeg.
- Composite the animated clip with its narration audio.
"""

import subprocess
from pathlib import Path
import wave

# --- CONFIGURATION ---
PIPELINE_IMAGES_DIR = Path("outputs/images")
PIPELINE_AUDIO_DIR = Path("outputs/audio")
PIPELINE_VIDEOS_DIR = Path("outputs/videos")
PIPELINE_VIDEOS_DIR.mkdir(parents=True, exist_ok=True)

DEFAULT_VIDEO_FPS = 24

# --- HELPERS ---

def _find_scene_image(run_id: str, scene_id: int) -> Path:
    """Finds the generated image for a given scene."""
    matches = list(PIPELINE_IMAGES_DIR.glob(f"{run_id}_scene_{scene_id}_*.png"))
    if not matches:
        raise FileNotFoundError(f"Image for run '{run_id}', scene {scene_id} not found.")
    return max(matches, key=lambda p: p.stat().st_mtime)

def _get_wav_duration(path: Path) -> float:
    """Gets the duration of a WAV file in seconds."""
    if not path.exists():
        return 0.0
    try:
        with wave.open(str(path), 'rb') as wf:
            frames = wf.getnframes()
            rate = wf.getframerate()
            return frames / float(rate)
    except (wave.Error, EOFError):
        # Handle empty or corrupted files
        return 0.0

def _get_zoompan_filter(animation_type: str, duration: float, fps: int, aspect_ratio: str) -> str:
    """
    Generates an FFmpeg zoompan filter string for a given animation type.
    This creates the Ken Burns effect.
    """
    total_frames = int(duration * fps)
    if total_frames <= 1:
        total_frames = 2 # Ensure at least 2 frames for expressions

    zoom_rate = 0.15  # How much to zoom in/out over the duration
    dramatic_zoom_rate = 0.30  # For more intense zooms

    # --- NEW: Dynamic Resolution ---
    try:
        w_ratio, h_ratio = map(int, aspect_ratio.split(':'))
        # Let's stick to a common height like 1080 and calculate width
        height = 1080
        width = int(height * w_ratio / h_ratio)
        # ensure it's even
        width = (width // 2) * 2
        size_str = f"{width}x{height}"
    except (ValueError, ZeroDivisionError):
        size_str = "1920x1080"  # fallback to hd1080

    # Default is a static shot
    zoom_filter = f"zoompan=z=1:d={total_frames}:s={size_str}"

    # --- REFACTORED & NEW ANIMATIONS ---
    # Using cleaner expressions for panning that are independent of zoom level during the pan.
    # `(on-1)/({total_frames}-1)` creates a normalized timeline from 0.0 to 1.0.
    if animation_type == 'slow_zoom_in':
        zoom_filter = f"zoompan=z='min(zoom+{zoom_rate/total_frames}, {1+zoom_rate})':d={total_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={size_str}"
    elif animation_type == 'dramatic_zoom_in':
        zoom_filter = f"zoompan=z='min(zoom+{dramatic_zoom_rate/total_frames}, {1+dramatic_zoom_rate})':d={total_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={size_str}"
    elif animation_type == 'slow_zoom_out':
        zoom_filter = f"zoompan=z='if(eq(on,1),{1+zoom_rate},max(zoom-{zoom_rate/total_frames},1))':d={total_frames}:x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':s={size_str}"

    # --- Panning animations (now with constant zoom) ---
    elif animation_type.startswith('pan_'):
        z = 1 + zoom_rate  # Constant zoom during pan
        y_centered = f'(ih-ih/{z})/2'
        x_pan_right = f'(iw-iw/{z})*((on-1)/({total_frames}-1))'
        x_pan_left = f'(iw-iw/{z})*(1-((on-1)/({total_frames}-1)))'
        y_pan_down = f'(ih-ih/{z})*((on-1)/({total_frames}-1))'
        y_pan_up = f'(ih-ih/{z})*(1-((on-1)/({total_frames}-1)))'

        if animation_type == 'pan_left':
            zoom_filter = f"zoompan=z={z}:d={total_frames}:x={x_pan_left}:y={y_centered}:s={size_str}"
        elif animation_type == 'pan_right':
            zoom_filter = f"zoompan=z={z}:d={total_frames}:x={x_pan_right}:y={y_centered}:s={size_str}"
        elif animation_type == 'pan_up_left':
            zoom_filter = f"zoompan=z={z}:d={total_frames}:x={x_pan_left}:y={y_pan_up}:s={size_str}"
        elif animation_type == 'pan_up_right':
            zoom_filter = f"zoompan=z={z}:d={total_frames}:x={x_pan_right}:y={y_pan_up}:s={size_str}"
        elif animation_type == 'pan_down_left':
            zoom_filter = f"zoompan=z={z}:d={total_frames}:x={x_pan_left}:y={y_pan_down}:s={size_str}"
        elif animation_type == 'pan_down_right':
            zoom_filter = f"zoompan=z={z}:d={total_frames}:x={x_pan_right}:y={y_pan_down}:s={size_str}"

    return zoom_filter

def _create_animated_video(
    image_path: Path,
    audio_path: Path,
    output_path: Path,
    duration: float,
    animation_type: str,
    has_audio: bool,
    aspect_ratio: str
):
    """Creates an animated or static video clip from an image and optional audio."""
    print(f"[ANIMATE] Creating video for {output_path.name} (Animation: {animation_type})")

    # Base command for all variations
    cmd = [
        "ffmpeg",
        "-y",
        "-loop", "1", "-i", str(image_path), # Input 0: Image
    ]
    # Add audio input
    if has_audio:
        cmd.extend(["-i", str(audio_path)]) # Input 1: Audio
    else:
        # Use a silent audio track if no audio is present
        cmd.extend(["-f", "lavfi", "-i", "anullsrc=r=44100"]) # Input 1: Silent Audio

    # Add video filter for animation
    video_filter = _get_zoompan_filter(animation_type, duration, DEFAULT_VIDEO_FPS, aspect_ratio)
    cmd.extend(["-vf", video_filter])

    # Add mapping and encoding options
    cmd.extend([
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "libx264",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
    ])

    # Set duration
    if has_audio:
        cmd.append("-shortest") # Duration is determined by the audio
    else:
        cmd.extend(["-t", str(duration)]) # Use the planned duration

    # Add output path
    cmd.append(str(output_path))

    try:
        subprocess.run(cmd, check=True, capture_output=True)
        print(f"[ANIMATE] ✓ Video created: {output_path.name}")
    except subprocess.CalledProcessError as e:
        print(f"[ANIMATE][ERROR] FFmpeg failed for scene {output_path.name}.")
        print(f"         Command: {' '.join(cmd)}")
        print(f"         Stderr: {e.stderr.decode()}")
        raise RuntimeError(f"FFmpeg execution failed for {output_path.name}") from e

# --- PUBLIC ENTRY POINT ---

def animate_and_composite_scenes(
    run_id: str,
    manifest: dict,
    animate: bool = True
):
    """
    Public entry point.
    For each scene, animates the image and composites it with audio.
    If `animate` is False, it creates static videos.
    """
    scenes = manifest.get("scenes", [])
    aspect_ratio_str = manifest.get("video_meta", {}).get("aspect_ratio", "16:9")

    if not scenes:
        print("[ANIMATE] No scenes to animate.")
        return

    for scene in scenes:
        scene_id = scene["scene_id"]
        narration_text = scene.get("narration", {}).get("text", "").strip()

        # --- 1. Asset Pre-flight Check ---
        image_path = _find_scene_image(run_id, scene_id)
        audio_path = PIPELINE_AUDIO_DIR / f"{run_id}_scene_{scene_id}.wav"
        has_audio = bool(narration_text) and audio_path.exists()

        if bool(narration_text) and not has_audio:
            print(f"[ANIMATE][WARN] Audio for scene {scene_id} was expected but not found. Creating silent clip.")

        # --- 2. Video Generation ---
        final_video_path = PIPELINE_VIDEOS_DIR / f"{run_id}_scene_{scene_id}.mp4"
        scene_duration = scene.get("duration_sec", 4.0)

        # --- NEW: Use actual audio duration for animation timing ---
        actual_duration = scene_duration
        if has_audio:
            audio_duration = _get_wav_duration(audio_path)
            if audio_duration > 0.2:  # Use audio duration if it's valid (more than a tiny blip)
                actual_duration = audio_duration

        # Decide on animation type based on user setting and manifest
        animation_type = "static"
        if animate:
            animation_type = scene.get("animation", {}).get("type", "static")

        _create_animated_video(
            image_path=image_path,
            audio_path=audio_path,
            output_path=final_video_path,
            duration=actual_duration,
            animation_type=animation_type,
            has_audio=has_audio,
            aspect_ratio=aspect_ratio_str
        )
