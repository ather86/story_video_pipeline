"""
Planner Agent Module (v3 - LLM-Driven)
--------------------------------------------------------

Responsibility:
- Use an LLM to break down a story into a structured scene manifest.
- The agent decides the number of scenes, narration, visuals, emotion, and importance.
"""

from pathlib import Path
import json
from pipeline.llm_character_extractor import extract_characters
from src.utils.ollama_client import call_ollama, call_ollama_text

SCHEMA_PATH = Path("schemas/scene_manifest.json")


def _create_planner_prompt(story_text: str, characters: list, language: str) -> str:
    """Creates the prompt for the Planner Agent."""
    # Convert characters to a string for the prompt
    characters_json_string = json.dumps(characters, indent=2)

    return f"""You are a film director's assistant responsible for breaking down a text into a sequence of visual scenes for a short video.

Your task is to analyze the following text and output a structured JSON object representing the scenes. The text might be a story, a speech, or a list of points. Your goal is to treat each distinct idea or paragraph as a separate scene.

Text:
---
{story_text}
---

You have also been provided with a list of characters identified in the story. When a character is present in a scene, you MUST include their `character_id` in the `characters_present` field for that scene.

Available Characters:
---
{characters_json_string}
---

Follow these rules precisely:
0.  **Language Rules**:     

















































    - The `narration` field MUST be in **{language}**. If the input is Romanized, the narration must also be Romanized.
    - All fields related to visual descriptions (`environment`, `key_objects`, `action`) MUST be in **English** for the image generation model.
1.  **Scene Breakdown**: Divide the text into a logical sequence of scenes. Each paragraph or distinct idea should become its own scene. It is absolutely critical that you process the ENTIRE text from beginning to end and do not omit any parts. If the text has 10 paragraphs, you should generate 10 scenes.
2.  **Narration**: For each scene, you MUST use a direct quote from the original text as the narration. Do NOT summarize, rephrase, or invent new text. The narration for all scenes combined should represent the complete, original text.
3.  **Visual Description**: For each scene, describe the key visual elements in **English** based on the narration. This is for the image generation AI.
    -   `environment`: The setting (e.g., "a dusty library", "a futuristic city at night").
    -   `key_objects`: A list of important physical objects in the scene.
    -   `action`: A brief description of the main action occurring.
4.  **Characters Present**: Identify which characters from the "Available Characters" list are in the scene. Use their `character_id`. If no characters are relevant, use an empty list [].
5.  **Emotion**: Describe the primary emotion or mood of the scene in one or two words (e.g., "mysterious", "urgent", "optimistic").
6.  **Importance:** Rate the scene's importance to the overall story on a scale of "low", "medium", or "high". High-importance scenes are crucial plot points.
7.  **Negative Keywords**: Provide a list of keywords to AVOID for this scene to prevent misinterpretation. For a fantasy scene, you might add ["modern", "car", "computer"]. For a scene with an animal, you might add ["human", "person"].

Produce a single, valid JSON object with a root key "scenes". Each item in the "scenes" list must contain:
-   `scene_id`: An integer, starting from 1.
-   `narration`: The text for the voiceover for this scene.
-   `visual`: A JSON object with `environment`, `key_objects` (list of strings), `action`, and `characters_present` (a list of character_ids).
-   `emotion`: A string describing the mood.
-   `importance`: A string ("low", "medium", "high").
-   `negative_prompt_keywords`: A list of strings.

Example of a single scene object:
{{
    "scene_id": 1,
    "narration": "In a quiet village, lived a young woman named Elara.",
    "visual": {{
        "environment": "a peaceful, rustic village square",
        "key_objects": ["thatched-roof cottages", "a central well"],
        "action": "Establishing shot of the village, calm and serene.",
        "characters_present": ["elara"]
    }},
    "emotion": "peaceful",
    "importance": "low",
    "negative_prompt_keywords": ["modern clothing", "technology"]
}}

Now, analyze the text and provide the complete JSON output.
"""


def _get_animation_plan_from_llm(scene_description: str) -> dict:
    """Uses an LLM to decide the camera animation for a scene."""
    prompt = f"""
You are a film director deciding on a camera movement for a scene.
Based on the scene description, choose the best camera animation from the list below to enhance the storytelling.

Scene Description:
"{scene_description}"

Available Animations:
- 'static': No camera movement. Good for simple, direct shots.
- 'slow_zoom_in': Gently zoom in towards the center. Creates focus and intimacy.
- 'slow_zoom_out': Gently zoom out. Reveals more of the environment.
- 'dramatic_zoom_in': A faster, more noticeable zoom-in. Use for moments of surprise or emphasis.
- 'pan_left': Slowly pan the camera from right to left. Good for reveals or following action.
- 'pan_right': Slowly pan the camera from left to right.
- 'pan_up_left': Pan diagonally from bottom-right to top-left. Creates a dynamic sweeping feel.
- 'pan_up_right': Pan diagonally from bottom-left to top-right.
- 'pan_down_left': Pan diagonally from top-right to bottom-left.
- 'pan_down_right': Pan diagonally from top-left to bottom-right.

Respond with a single JSON object containing your choice, like {{"animation_type": "your_choice"}}.
"""
    return call_ollama(prompt, format='json')

def plan_story_to_scenes(story_text: str, language: str = "English", ethnicity_hint: str = "Automatic (from story)", platform: str = "Custom (16:9)") -> dict:
    """
    Uses an LLM agent to plan the story into a structured scene manifest.
    """
    # 1. Extract characters first, as they are a separate concern.
    characters = extract_characters(story_text)
    
    PLATFORM_ASPECT_RATIOS = {
        "YouTube (16:9)": "16:9",
        "Instagram (1:1)": "1:1",
        "Facebook (16:9)": "16:9",
        "LinkedIn (1:1)": "1:1",
    }
    selected_aspect_ratio = PLATFORM_ASPECT_RATIOS.get(platform, "16:9") # Default to 16:9 if platform not found

    # --- NEW: Apply ethnicity hint from UI ---
    # If the user selected a specific ethnicity, override what the LLM found.
    if ethnicity_hint and ethnicity_hint.lower() != "automatic (from story)":
        print(f"[PLANNER] Overriding character ethnicity with UI hint: '{ethnicity_hint}'")
        for char in characters:
            # Only apply to characters that are likely people/humanoids to avoid affecting animals/objects.
            if any(term in char.get("description", "").lower() for term in ["person", "man", "woman", "boy", "girl"]):
                 char["ethnicity"] = ethnicity_hint

    # 2. Use the Planner Agent to break the story into scenes.
    print("[PLANNER AGENT] Planning story into scenes...")
    planner_prompt = _create_planner_prompt(story_text, characters, language) # Pass the (potentially modified) characters
    
    try:
        # This call can raise ConnectionError or ValueError
        llm_planned_scenes = call_ollama(planner_prompt, format='json').get("scenes", [])
        if not llm_planned_scenes:
            raise ValueError("LLM planner returned no scenes.")
        print(f"[PLANNER AGENT] ✓ Successfully planned {len(llm_planned_scenes)} scenes.")
    except (ConnectionError, ValueError) as e:
        print(f"[PLANNER AGENT][ERROR] Failed to plan scenes with LLM: {e}")
        print("[PLANNER AGENT] Aborting pipeline run.")
        # In a UI context, this exception should be caught and displayed.
        raise e

    # 3. Assemble the final scene_manifest.json
    scene_count = len(llm_planned_scenes)


    if scene_count == 0:
        raise ValueError("Story text produced zero scenes.")

    # Calculate duration based on narration length and scene count
    # Aim for a minimum of 2 seconds per scene, but allow longer durations for complex scenes
    # Estimate: ~2-3 words per second for narration
    avg_words_per_scene = len(story_text.split()) / max(1, scene_count)
    estimated_narration_duration = max(1.5, avg_words_per_scene / 2.5)  # Conservative estimate
    scene_duration = max(3, min(8, estimated_narration_duration + 1))  # 3-8 seconds per scene
    total_duration = max(30, scene_count * scene_duration)  # Minimum 30 seconds for any video

    scene_manifest = {
        "video_meta": {
            "title": "AI Agent Story to Video",
            "platform": platform,
            "aspect_ratio": selected_aspect_ratio,
            "total_duration_sec": total_duration,
        },
        "global_style": {
            "visual_style": "clean digital illustration",
            "color_palette": "neutral tones",
            "lighting": "soft ambient",
            "camera_language": "stable framing",
        },
        "characters": characters,
        "scenes": [],
    }

    for idx, planned_scene in enumerate(llm_planned_scenes):
        # Robustness check: The LLM sometimes returns a list of JSON strings
        # instead of a list of objects. This handles that case.
        if isinstance(planned_scene, str):
            try:
                planned_scene = json.loads(planned_scene)
            except json.JSONDecodeError:
                print(f"[PLANNER AGENT][WARN] Scene {idx + 1} is a string but not valid JSON. Skipping.")
                continue

        # The LLM now provides characters_present inside the visual object.
        narration_text = planned_scene.get("narration", "")
        visual = planned_scene.get("visual", {})
        characters_in_scene = visual.get("characters_present", [])

        # --- NEW: Plan Animation ---
        animation_plan = {"type": "static"} # Default
        try:
            scene_desc_for_anim = f"Action: {visual.get('action', '')}, Environment: {visual.get('environment', '')}, Emotion: {planned_scene.get('emotion', '')}"
            planned_anim = _get_animation_plan_from_llm(scene_desc_for_anim)
            animation_plan["type"] = planned_anim.get("animation_type", "static")
        except Exception as e:
            print(f"[PLANNER AGENT][WARN] Failed to get animation plan for scene {idx + 1}: {e}")

        scene_manifest["scenes"].append({
            "scene_id": idx + 1,
            "duration_sec": scene_duration,
            "visual": {
                "environment": visual.get("environment", ""),
                "characters_present": characters_in_scene,
                "key_objects": visual.get("key_objects", []),
                "action": visual.get("action", ""),
                "camera": "static shot", # Keep this simple for now
            },
            "animation": animation_plan,
            "emotion": planned_scene.get("emotion", ""),
            "importance": planned_scene.get("importance", "medium"), # NEW
            "negative_prompt_keywords": planned_scene.get("negative_prompt_keywords", []),
            "narration": {
                "text": narration_text,
                "voice": "male", # This can be refined later
                "pace": "normal",
            },
        })

    return scene_manifest


def write_scene_manifest(scene_manifest: dict):
    SCHEMA_PATH.parent.mkdir(parents=True, exist_ok=True)
    with open(SCHEMA_PATH, "w", encoding="utf-8") as f:
        json.dump(scene_manifest, f, indent=2, ensure_ascii=False)


def run_planner(story_text: str, language: str = "English", ethnicity_hint: str = "Automatic (from story)", platform: str = "Custom (16:9)"):
    """
    Public entry point used by Streamlit.
    """
    scene_manifest = plan_story_to_scenes(story_text, language=language, ethnicity_hint=ethnicity_hint, platform=platform)
    write_scene_manifest(scene_manifest)
    return scene_manifest
