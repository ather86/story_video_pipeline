import streamlit as st
from pathlib import Path
import json
import time

from src.utils.run_id import generate_run_id
from src.utils.ollama_client import call_ollama # For critic agent
from src.utils.text_sanitizer import sanitize_text

# PIPELINE IMPORTS
from pipeline.planner import run_planner
from src.image_generation.comfy_t2i import run_comfy_api_workflow
from src.prompts.prompt_builder import build_image_prompt
from pipeline.audio_gen import generate_audio, load_tts
from pipeline.animation import animate_and_composite_scenes
from pipeline.stitcher import stitch_final_video


# --- AGENT CONFIG ---
MAX_RETRIES = 2

# --- SESSION STATE ---
# Initialize session state for the final video path to prevent media player errors on rerun.
if "final_video_path" not in st.session_state:
    st.session_state.final_video_path = None

# --- HELPER FUNCTIONS ---
def generate_social_media_post(story_text: str, manifest: dict) -> dict:
    """
    Uses an LLM to generate a title, description, and hashtags for a social media post
    based on the story and its generated scenes.
    """
    narration_texts = [scene["narration"]["text"] for scene in manifest.get("scenes", [])]
    full_narration = " ".join(narration_texts)

    prompt = f"""
You are a social media manager. Your task is to create a compelling title, a concise description, and relevant hashtags for a short video based on the following story and its narration.

Story:
---
{story_text}
---

Video Narration:
---
{full_narration}
---

Provide the output as a JSON object with the following keys:
- `title`: A catchy title for the video (max 15 words).
- `description`: A brief, engaging description of the video (max 50 words).
- `hashtags`: A comma-separated string of relevant hashtags (e.g., "#story #adventure #AIgenerated").
"""
    try:
        print("[APP] Generating social media post details...")
        llm_output = call_ollama(prompt, format='json')
        print("[APP] ✓ Successfully generated social media post details.")
        return llm_output
    except (ConnectionError, ValueError) as e:
        print(f"[APP][ERROR] Failed to generate social media post details with LLM: {e}")
        return {"title": "Generated Title (LLM Failed)", "description": "Generated Description (LLM Failed)", "hashtags": "#error #AI"}

def save_post_details(run_id: str, post_details: dict) -> Path:
    """Saves the generated social media post details to a text file."""
    output_dir = Path("outputs/posts")
    output_dir.mkdir(parents=True, exist_ok=True)

    file_path = output_dir / f"{run_id}_post.txt"
    with open(file_path, "w", encoding="utf-8") as f:
        f.write(f"Title:\n{post_details.get('title', '')}\n\n")
        f.write(f"Description:\n{post_details.get('description', '')}\n\n")
        f.write(f"Hashtags:\n{post_details.get('hashtags', '')}\n")

    print(f"[APP] ✓ Social media post details saved to {file_path}")
    return file_path

st.set_page_config(page_title="Story → Video Agent", layout="wide")

st.title("🎬 Story → Video Agent")
st.write("An agentic system to convert a story into a structured video using local LLMs.")

# --- UI Configuration ---
with st.sidebar:
    st.header("⚙️ Agent & Pipeline Settings")

    # --- NEW: Agent Autonomy Toggle ---
    agent_autonomy_mode = st.toggle(
        "🤖 Agent Autonomy Mode",
        value=False,
        help="**OFF:** Manual Mode. The pipeline stops on the first error. \n\n**ON:** Autonomous Mode. The agent will attempt to reason about failures and retry up to a limit."
    )

    # --- NEW: Model/Style Selection (now a Tool Router hint) ---
    st.write("The agent will try to select the best style, but you can provide a hint for high-importance scenes.")
    MODEL_STYLES = {
        "Storybook Illustration (Default)": "comfy/workflows/image_netayume_lumina_t2i_api.json",
        "Anime Style (High Quality)": "comfy/workflows/anime_style_api.json",
        "Photorealistic (High Quality)": "comfy/workflows/photorealistic_style_api.json",
    }
    selected_style_name = st.selectbox(
        "🎨 Preferred High-Quality Style",
        options=list(MODEL_STYLES.keys())
    )
    # This is now a suggestion, the agent can override it.
    preferred_workflow_path = MODEL_STYLES[selected_style_name]

    st.divider()

    # --- NEW: Video Output Settings ---
    st.header("🎬 Video Output Settings")
    PLATFORM_ASPECT_RATIOS = {
        "YouTube (16:9)": "16:9",
        "Instagram (1:1)": "1:1",
        "Facebook (16:9)": "16:9",
        "LinkedIn (1:1)": "1:1",
    }
    selected_platform_display = st.selectbox(
        "📺 Target Platform & Aspect Ratio",
        options=list(PLATFORM_ASPECT_RATIOS.keys()),
        index=0, # Default to YouTube 16:9
        help="Select the target platform to set the video's aspect ratio."
    )

    st.divider()

    # --- NEW: Character Ethnicity Control ---
    st.header("👥 Character Settings")
    selected_ethnicity = st.selectbox(
        "🌍 Character Ethnicity",
        options=["Automatic (from story)", "Indian", "East Asian", "European", "African", "Middle Eastern", "Latin American"],
        index=0,
        help="Guide the appearance of characters. 'Automatic' lets the AI decide from the story context."
    )

    st.divider()

    # --- NEW: Voice Selection ---
    st.header("🎙️ Audio Settings")

    @st.cache_resource
    def get_tts_model():
        """Load and cache the TTS model resource."""
        try:
            return load_tts()
        except Exception as e:
            st.error(f"Fatal: Could not load TTS model. Audio generation will be disabled. Error: {e}")
            return None

    tts_model = get_tts_model()
    available_speakers = []
    if tts_model:
        available_speakers = list(tts_model.synthesizer.tts_model.speaker_manager.name_to_id)

    default_narrator = "Kumar Dahl"
    default_index = 0
    if available_speakers and default_narrator in available_speakers:
        default_index = available_speakers.index(default_narrator)

    selected_narrator_voice = st.selectbox(
        "🗣️ Narrator Voice",
        options=available_speakers,
        index=default_index,
        help="Choose the main narrator voice. Character voices are assigned automatically.",
        disabled=not available_speakers
    )

    selected_language_name = st.selectbox(
        "🌐 Language (for Audio & Narration)",
        options=["English", "Hindi"],
        index=0,
        help="Select the language for the narration. If you select Hindi, please provide the story in Hindi for best results."
    )

    st.divider()

    # --- NEW: Background Music Selection ---
    st.header("🎵 Background Music")
    MUSIC_DIR = Path("assets/music")
    if not MUSIC_DIR.exists():
        MUSIC_DIR.mkdir(parents=True)

    music_files = ["None"] + [f.name for f in MUSIC_DIR.glob("*.mp3")]
    selected_music = st.selectbox(
        "Choose background music",
        options=music_files,
        help="Place MP3 files in the 'assets/music' folder. The music will be looped or trimmed to fit the video length."
    )

    skip_images = st.checkbox("⚡ Skip Image Generation", value=False)
    skip_audio = st.checkbox("🔇 Skip Audio Generation", value=False)
    animate_scenes = st.checkbox("✨ Add Camera Animation (AI-Planned)", value=True, help="Uses an LLM to plan camera movements (pan/zoom) for each scene. Fast and professional.")

story_text = st.text_area(
    "Enter your story",
    height=250,
    placeholder="Paste your story, LinkedIn post, or idea here..."
)

st.divider()

if st.button("🚀 Run Agentic Pipeline"):
    if not story_text.strip():
        st.warning("Please enter a story.")
        st.stop()

    # --- NEW: Clear previous video from display ---
    st.session_state.final_video_path = None

    # --- NEW: Sanitize text at the very beginning ---
    # This prevents issues with special characters (e.g., unicode bold) confusing the LLM planner.
    sanitized_story = sanitize_text(story_text)
    with st.expander("View Sanitized Text (Used by AI)"):
        st.text(sanitized_story)

    run_id = generate_run_id()
    st.info(f"🆔 Run ID: {run_id}")

    # -------------------------------
    # 1️⃣ PLAN SCENES
    # -------------------------------
    with st.spinner("🧠 Planner Agent is breaking down the story..."):
        try:
            # The planner writes the manifest and also returns it.
            manifest = run_planner(sanitized_story, language=selected_language_name, ethnicity_hint=selected_ethnicity, platform=selected_platform_display)
        except (ConnectionError, ValueError) as e:
            st.error(f"**Planning Agent Failed:** {e}") # type: ignore
            st.error("The pipeline cannot start without a valid plan. Please ensure your Ollama server is running and the model is available.")
            st.stop()

    # We now have the manifest in memory and can pass it directly
    # to subsequent stages, avoiding reliance on the file.
    scenes = manifest["scenes"]
    global_style = manifest["global_style"]
    aspect_ratio = manifest.get("video_meta", {}).get("aspect_ratio", "16:9")
    character_map = {
        c["character_id"]: c for c in manifest.get("characters", [])
    }

    st.success("✅ Story planning complete.")

    # --- NEW: Generate Social Media Post ---
    st.subheader("📝 Generating Social Media Post Details...")
    with st.spinner("Generating title and description..."):
        try:
            generated_post_details = generate_social_media_post(sanitized_story, manifest)

            # --- NEW: Save post details to file ---
            post_file_path = save_post_details(run_id, generated_post_details)

            st.success(f"✅ Social media post details generated and saved to `{post_file_path}`.")
            st.subheader("Generated Post Details:")
            st.text_area("Suggested Title", value=generated_post_details.get("title", ""), height=50)
            st.text_area("Suggested Description", value=generated_post_details.get("description", ""), height=150)
            st.text_area("Suggested Hashtags", value=generated_post_details.get("hashtags", ""), height=50)
        except Exception as e:
            st.error(f"Failed to generate social media post details: {e}")
    with st.expander("📚 View Scene Manifest"):
        st.json(manifest)

    # --- CENTRAL DECISION CONTROLLER ---
    try:
        # -------------------------------
        # 2️⃣ IMAGE GENERATION (with Tool Router & Critic)
        # -------------------------------
        if not skip_images:
            st.subheader("🖼️ Image Generation Stage")
            image_gen_logs = st.container()

            for scene in scenes:
                scene_id = scene["scene_id"]
                
                # --- AGENT LOOP for this scene ---
                for attempt in range(MAX_RETRIES + 1):
                    try:
                        with st.spinner(f"🎨 Generating image for scene {scene_id} (Attempt {attempt + 1})..."):
                            # --- TOOL ROUTER ---
                            importance = scene.get("importance", "medium")
                            if importance == "high":
                                workflow_path = preferred_workflow_path
                                image_gen_logs.info(f"Scene {scene_id} (Importance: High) → Using preferred high-quality workflow: `{workflow_path}`")
                            else:
                                workflow_path = "comfy/workflows/image_netayume_lumina_t2i_api.json"
                                image_gen_logs.info(f"Scene {scene_id} (Importance: {importance}) → Using default workflow: `{workflow_path}`")

                            if not Path(workflow_path).exists():
                                st.warning(f"Workflow file `{workflow_path}` not found. Falling back to default.")
                                workflow_path = "comfy/workflows/image_netayume_lumina_t2i_api.json"

                            prompt = build_image_prompt(scene, global_style, character_map)

                            run_comfy_api_workflow(
                                api_workflow_path=workflow_path,
                                prompts=prompt,
                                run_id=run_id,
                                scene_id=scene_id,
                                aspect_ratio=aspect_ratio
                            )
                        image_gen_logs.success(f"✅ Image for scene {scene_id} generated successfully.")
                        break 

                    except Exception as e:
                        image_gen_logs.error(f"❌ Failed to generate image for scene {scene_id} on attempt {attempt + 1}: {e}")
                        
                        if not agent_autonomy_mode or attempt >= MAX_RETRIES:
                            raise RuntimeError(f"Pipeline stopped. Could not generate image for scene {scene_id} after {attempt + 1} attempts.")
                        
                        # --- CRITIC AGENT (Autonomous Mode) ---
                        with st.spinner(f"🤔 Critic Agent is analyzing the failure for scene {scene_id}..."):
                            critic_prompt = f"""
An image generation task failed for a scene in a story-to-video pipeline.

Scene Details: {json.dumps(scene, indent=2)}
Error Message: {str(e)}

Your task is to decide the next step. You have two choices:
1. "RETRY": Retry the operation with the exact same parameters. This is a good choice for transient errors like network issues or timeouts.
2. "MODIFY": Suggest a change to the scene's visual prompt to fix a potential content issue.

Based on the error, which action is more logical?

Respond with a single JSON object containing:
{{
    "action": "RETRY" or "MODIFY",
    "reasoning": "A brief explanation of your choice.",
    "new_positive_prompt": "If action is MODIFY, provide a new, improved positive prompt here. Otherwise, an empty string."
}}
"""
                            try:
                                decision = call_ollama(critic_prompt, format='json')
                                image_gen_logs.info(f"🕵️ Critic Agent Decision: {decision.get('action')}. Reason: {decision.get('reasoning')}")

                                if decision.get("action") == "MODIFY":
                                    new_prompt_text = decision.get("new_positive_prompt")
                                    if new_prompt_text:
                                        image_gen_logs.warning(f"Critic suggests modifying prompt. For this version, we will just retry. Suggested prompt: {new_prompt_text}")
                                
                            except Exception as critic_e:
                                image_gen_logs.error(f"Critic Agent failed: {critic_e}. Retrying without changes.")
                        
                        time.sleep(3)
        else:
            st.info("⚡ Image generation skipped by user.")

        # -------------------------------
        # 3️⃣ AUDIO GENERATION
        # -------------------------------
        if not skip_audio:
            with st.spinner("🎧 Generating audio..."):
                if tts_model:
                    language_code = "hi" if selected_language_name == "Hindi" else "en"
                    generate_audio(run_id, manifest, tts=tts_model, narrator_voice=selected_narrator_voice, language=language_code)
                    st.success("✅ Audio generation complete.")
                else:
                    st.warning("Audio generation skipped: TTS model could not be loaded.")
        else:
            st.info("🔇 Audio generation skipped")

        # -------------------------------
        # 4️⃣ IMAGE → VIDEO
        # -------------------------------
        spinner_text = "🎞️ Animating scenes..." if animate_scenes else "🎞️ Creating static scene videos..."
        with st.spinner(spinner_text):
            animate_and_composite_scenes(run_id, manifest, animate=animate_scenes)
        st.success("✅ Scene video composition complete.")

        # -------------------------------
        # 5️⃣ STITCH FINAL VIDEO
        # -------------------------------
        with st.spinner("🧩 Stitching final video..."):
            # --- NEW: Pass selected music to stitcher ---
            music_path = None
            if selected_music != "None":
                music_path = MUSIC_DIR / selected_music

            final_path = stitch_final_video(run_id, manifest, music_path=music_path)
        st.success("✅ Final video stitched.")
        
        # --- NEW: Set session state and rerun to display video cleanly ---
        st.session_state.final_video_path = str(final_path)
        st.rerun()

    except (RuntimeError, FileNotFoundError, ConnectionError) as e:
        st.error(f"**A critical error occurred in the pipeline:** {e}")
        st.info("The agentic pipeline has been halted. Please check the logs and your service connections (Ollama, ComfyUI).")
        st.stop()

# --- NEW: Display video outside the main button logic ---
# This ensures the video player is handled correctly across reruns.
if st.session_state.final_video_path:
    final_path = st.session_state.final_video_path
    if Path(final_path).exists():
        st.balloons()
        st.header("🎉 Pipeline Completed Successfully!", anchor=False)
        st.video(final_path)
        st.download_button(
            "⬇️ Download Final Video",
            data=open(final_path, "rb"),
            file_name=Path(final_path).name,
            mime="video/mp4"
        )
    else:
        st.warning("The previously generated video file could not be found. It may have been deleted.")
        st.session_state.final_video_path = None
