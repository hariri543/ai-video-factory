import streamlit as st
import os
import re
import requests
import sqlite3
import json
import time
import math
import base64
import io
from dotenv import load_dotenv
from gtts import gTTS

load_dotenv()

APP_VERSION = "V6"


def sanitize_ascii_key(raw_key: str) -> str:
    if not raw_key:
        return ""
    return raw_key.encode("ascii", "ignore").decode("ascii").strip()


GOOGLE_API_KEY = sanitize_ascii_key(
    os.getenv("GOOGLE_API_KEY")
    or os.getenv("GEMINI_API_KEY")
    or st.secrets.get("GOOGLE_API_KEY", "")
    or st.secrets.get("GEMINI_API_KEY", "")
)
PEXELS_API_KEY = sanitize_ascii_key(os.getenv("PEXELS_API_KEY") or st.secrets.get("PEXELS_API_KEY", ""))
PIXABAY_API_KEY = sanitize_ascii_key(os.getenv("PIXABAY_API_KEY") or st.secrets.get("PIXABAY_API_KEY", ""))

MODEL_CATALOG = {
    "Google Gemini": [
        "gemini-2.5-flash",
        "gemini-2.5-pro",
        "gemini-2.0-flash",
    ],
}

TONE_PROFILES = {
    "Documentary": {
        "style_note": "Write in a calm, authoritative, narrative documentary style suitable for spoken voiceover.",
        "default_speed": "Normal",
    },
    "Political": {
        "style_note": "Write in a measured, formal, analytical political commentary style suitable for spoken broadcast.",
        "default_speed": "Normal",
    },
    "Economic": {
        "style_note": "Write in a clear, structured, objective economic analysis style suitable for spoken narration.",
        "default_speed": "Normal",
    },
    "Children": {
        "style_note": "Write in a warm, friendly, simple, engaging style for children's narration.",
        "default_speed": "Slow",
    },
    "General": {
        "style_note": "Write in a natural, clear, conversational narration style.",
        "default_speed": "Normal",
    },
}

DEFAULT_PROMPT_TEMPLATE = (
    "Write a natural spoken voiceover script about: '{topic}'.\n"
    "Tone guidance: {tone_style}\n"
    "Strict formatting rules for voiceover:\n"
    "- Output pure spoken sentences only.\n"
    "- Do NOT use asterisks (*), markdown symbols (#, -, `), bullet points, emojis, stage directions like [Scene 1] or (Pause), or labels like Narrator:.\n"
    "- Match the exact language of '{topic}' (Arabic if the topic is in Arabic, English if the topic is in English)."
)


def clean_text_for_voiceover(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    # إزالة النجوم والرموز الزخرفية والوسوم الأقواسية الخاصة بالإخراج
    cleaned = re.sub(r"[\*\#\~\_\`\•\▶\▸\►]+", " ", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    cleaned = re.sub(r"\([^\)]*\)", " ", cleaned)
    cleaned = re.sub(r"(?im)^(narrator|voiceover|speaker|scene\s*\d*|المعلق|المتحدث|المشهد\s*\d*)\s*:\s*", "", cleaned)
    # توحيد المسافات والأسطر الفارغة بشكل نظيف للقراءة
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.splitlines()]
    lines = [line for line in lines if line]
    return "\n\n".join(lines).strip()


def init_db():
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute(
        """CREATE TABLE IF NOT EXISTS history 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT, script TEXT, pexels_v TEXT, pixabay_v TEXT, duration TEXT, audio_b64 TEXT)"""
    )
    c.execute("PRAGMA table_info(history)")
    cols = [row[1] for row in c.fetchall()]
    if "audio_b64" not in cols:
        c.execute("ALTER TABLE history ADD COLUMN audio_b64 TEXT")
    conn.commit()
    conn.close()


def save_to_db(topic, script, pexels_v, pixabay_v, duration, audio_b64=""):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    cursor = c.execute(
        "INSERT INTO history (topic, script, pexels_v, pixabay_v, duration, audio_b64) VALUES (?, ?, ?, ?, ?, ?)",
        (topic, script, json.dumps(pexels_v), json.dumps(pixabay_v), duration, audio_b64 or ""),
    )
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return new_id


def update_entry_script(entry_id, script, duration):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute(
        "UPDATE history SET script=?, duration=? WHERE id=?",
        (script, duration, entry_id),
    )
    conn.commit()
    conn.close()


def update_entry_audio(entry_id, audio_b64):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute(
        "UPDATE history SET audio_b64=? WHERE id=?",
        (audio_b64 or "", entry_id),
    )
    conn.commit()
    conn.close()


def get_history():
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute("SELECT id, topic FROM history ORDER BY id DESC")
    rows = c.fetchall()
    conn.close()
    return rows


def get_entry(entry_id):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute("SELECT topic, script, pexels_v, pixabay_v, duration, audio_b64 FROM history WHERE id=?", (entry_id,))
    row = c.fetchone()
    conn.close()
    return row


def compute_duration_info(script_text: str) -> str:
    word_count = len((script_text or "").split())
    est_seconds = max(5, math.ceil(word_count / 2.5))
    needed_clips = min(max(6, math.ceil(est_seconds / 4)), 10)
    return f"~{est_seconds}s ({needed_clips} clips/source)"


def build_prompt_from_template(template_text: str, topic_text: str, tone_name: str = "Documentary") -> str:
    tpl = (template_text or "").strip() or DEFAULT_PROMPT_TEMPLATE
    topic_clean = (topic_text or "").strip()
    tone_info = TONE_PROFILES.get(tone_name, TONE_PROFILES["General"])
    style_note = tone_info["style_note"]

    rendered = tpl
    if "{topic}" in rendered:
        rendered = rendered.replace("{topic}", topic_clean)
    else:
        rendered = f"{rendered}\n\nTopic: {topic_clean}"

    if "{tone}" in rendered:
        rendered = rendered.replace("{tone}", tone_name)
    if "{tone_style}" in rendered:
        rendered = rendered.replace("{tone_style}", style_note)
    else:
        rendered = f"{rendered}\nVoiceover Tone ({tone_name}): {style_note}"

    return (
        f"{rendered}\n\n"
        f"Language enforcement: Write strictly in the same language as the topic '{topic_clean}'. "
        f"Do not include asterisks or markdown formatting."
    )


def detect_tts_lang(text: str) -> str:
    sample = (text or "")[:400]
    arabic_chars = sum(1 for ch in sample if "\u0600" <= ch <= "\u06FF")
    latin_chars = sum(1 for ch in sample if ("a" <= ch.lower() <= "z"))
    if arabic_chars > latin_chars:
        return "ar"
    return "en"


def synthesize_tts_mp3(
    text: str,
    voice_gender: str = "Female",
    speed_option: str = "Normal",
    tone_name: str = "Documentary",
) -> bytes:
    spoken_text = clean_text_for_voiceover(text)
    if not spoken_text:
        raise ValueError("Script text is empty after cleaning.")

    lang_code = detect_tts_lang(spoken_text)
    slow_flag = speed_option == "Slow"

    tld_by_tone_and_gender = {
        ("en", "Female", "Documentary"): "com",
        ("en", "Male", "Documentary"): "co.uk",
        ("en", "Female", "Political"): "ca",
        ("en", "Male", "Political"): "com.au",
        ("en", "Female", "Economic"): "co.in",
        ("en", "Male", "Economic"): "co.uk",
        ("en", "Female", "Children"): "com",
        ("en", "Male", "Children"): "co.uk",
        ("ar", "Female", "Documentary"): "com",
        ("ar", "Male", "Documentary"): "com.eg",
        ("ar", "Female", "Political"): "ae",
        ("ar", "Male", "Political"): "com.sa",
        ("ar", "Female", "Economic"): "com",
        ("ar", "Male", "Economic"): "com.eg",
        ("ar", "Female", "Children"): "com",
        ("ar", "Male", "Children"): "com.eg",
    }
    tld_choice = tld_by_tone_and_gender.get((lang_code, voice_gender, tone_name), "com")

    buf = io.BytesIO()
    tts = gTTS(text=spoken_text, lang=lang_code, tld=tld_choice, slow=slow_flag)
    tts.write_to_fp(buf)
    buf.seek(0)
    return buf.read()


def generate_gemini_script(api_key: str, model_name: str, prompt_text: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent"
    payload = {
        "contents": [
            {
                "parts": [{"text": prompt_text}],
            }
        ]
    }
    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": api_key,
    }
    response = requests.post(url, json=payload, headers=headers, timeout=30)
    try:
        data = response.json()
    except ValueError:
        raise Exception(f"Non-JSON response from Google (HTTP {response.status_code}): {response.text[:300]}")

    if not response.ok:
        err_msg = ""
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            err_msg = data["error"].get("message") or json.dumps(data["error"])
        raise Exception(f"Google API Error (HTTP {response.status_code}): {err_msg or str(data)[:300]}")

    candidates = data.get("candidates") or []
    parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
    texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
    raw_script = "\n".join(texts).strip()
    if not raw_script:
        raise Exception(f"Google returned empty response: {str(data)[:300]}")
    return clean_text_for_voiceover(raw_script)


def fetch_media_clips(topic_text: str, needed_clips: int):
    v_pexels = []
    if PEXELS_API_KEY:
        pex_headers = {"Authorization": PEXELS_API_KEY}
        pex_res = requests.get(
            f"https://api.pexels.com/videos/search?query={topic_text}&per_page={needed_clips}",
            headers=pex_headers,
            timeout=20,
        )
        if pex_res.ok:
            v_pexels = [
                v["video_files"][0]["link"]
                for v in pex_res.json().get("videos", [])
                if v.get("video_files")
            ]

    v_pixabay = []
    if PIXABAY_API_KEY:
        pix_params = {
            "key": PIXABAY_API_KEY,
            "q": topic_text,
            "per_page": needed_clips,
            "video_type": "film",
        }
        pix_res = requests.get("https://pixabay.com/api/videos/", params=pix_params, timeout=20)
        if pix_res.ok:
            v_pixabay = [
                h["videos"]["medium"]["url"]
                for h in pix_res.json().get("hits", [])
                if h.get("videos", {}).get("medium", {}).get("url")
            ]

    return v_pexels, v_pixabay


init_db()

if "prompt_template" not in st.session_state:
    st.session_state["prompt_template"] = DEFAULT_PROMPT_TEMPLATE

st.set_page_config(page_title=f"AI Video factory - {APP_VERSION}", layout="wide")

st.sidebar.title("Factory Control")
st.sidebar.caption(f"Version: {APP_VERSION}")
st.sidebar.subheader("Brain Configuration")

providers = list(MODEL_CATALOG.keys())
selected_provider = st.sidebar.selectbox("AI Provider:", providers)
available_models = MODEL_CATALOG[selected_provider]
preset_model = st.sidebar.selectbox("Active AI Model:", available_models)
custom_model = st.sidebar.text_input("Custom Model ID (optional):", placeholder="Leave empty to use selection above")
selected_model = sanitize_ascii_key(custom_model) if sanitize_ascii_key(custom_model) else preset_model

st.sidebar.divider()
st.sidebar.subheader("Recent Generations")
if st.sidebar.button("➕ Start New Topic"):
    if "view_id" in st.session_state:
        del st.session_state["view_id"]
    st.rerun()

for item_id, item_topic in get_history():
    if st.sidebar.button(f"📄 {item_topic[:20]}...", key=f"hist_{item_id}"):
        st.session_state["view_id"] = item_id

st.title(f"AI Video factory ({APP_VERSION})")

if "view_id" in st.session_state:
    current_id = st.session_state["view_id"]
    res = get_entry(current_id)
    if res:
        topic, script, pexels_json, pixabay_json, duration_info, audio_b64 = res
        v_pexels = json.loads(pexels_json or "[]")
        v_pixabay = json.loads(pixabay_json or "[]")

        st.info(f"Viewing Result: {topic} | Est. Duration: {duration_info}")

        st.subheader("📝 Script Editor & Regeneration")
        editor_key = f"script_editor_{current_id}"
        if editor_key not in st.session_state:
            st.session_state[editor_key] = clean_text_for_voiceover(script or "")

        edited_script = st.text_area(
            "Edit script text (change/delete a word, remove stray stars, or paste a completely new script):",
            height=260,
            key=editor_key,
        )

        col_act1, col_act2, col_act3, col_act4 = st.columns(4)
        with col_act1:
            if st.button("💾 Save Script Changes", key=f"save_script_{current_id}"):
                new_dur = compute_duration_info(edited_script)
                update_entry_script(current_id, edited_script, new_dur)
                st.success("Script saved. You can now regenerate or update the audio.")
                st.rerun()

        with col_act2:
            if st.button("🧹 Strip Stars & Symbols", key=f"clean_script_{current_id}"):
                cleaned_now = clean_text_for_voiceover(edited_script)
                st.session_state[editor_key] = cleaned_now
                new_dur = compute_duration_info(cleaned_now)
                update_entry_script(current_id, cleaned_now, new_dur)
                st.rerun()

        with col_act3:
            if st.button("🔄 Regenerate Script", key=f"regen_script_{current_id}"):
                if not GOOGLE_API_KEY:
                    st.error("❌ Google API Key is missing.")
                else:
                    try:
                        tone_now = st.session_state.get(f"voice_tone_{current_id}", "Documentary")
                        final_prompt = build_prompt_from_template(st.session_state["prompt_template"], topic, tone_now)
                        fresh_script = generate_gemini_script(
                            api_key=GOOGLE_API_KEY,
                            model_name=selected_model,
                            prompt_text=final_prompt,
                        )
                        new_dur = compute_duration_info(fresh_script)
                        update_entry_script(current_id, fresh_script, new_dur)
                        st.session_state[editor_key] = fresh_script
                        st.success("New clean script generated.")
                        st.rerun()
                    except Exception as e:
                        st.error(f"🚨 Error: {str(e)}")

        with col_act4:
            if st.button("✍️ Change Prompt & Search", key=f"change_prompt_go_{current_id}"):
                del st.session_state["view_id"]
                st.rerun()

        st.divider()

        st.subheader("🎙️ Voiceover Studio (Generate & Re-generate Audio)")
        v_col1, v_col2, v_col3, v_col4 = st.columns(4)
        with v_col1:
            voice_tone = st.selectbox(
                "Voiceover Tone:",
                ["Documentary", "Political", "Economic", "Children", "General"],
                key=f"voice_tone_{current_id}",
            )
        with v_col2:
            voice_gender = st.selectbox("Voice Gender:", ["Female", "Male"], key=f"voice_gender_{current_id}")
        with v_col3:
            default_spd = TONE_PROFILES.get(voice_tone, {}).get("default_speed", "Normal")
            speed_key = f"speed_{current_id}"
            if speed_key not in st.session_state:
                st.session_state[speed_key] = default_spd
            reading_speed = st.selectbox("Reading Speed:", ["Normal", "Slow"], key=speed_key)
        with v_col4:
            st.write("")
            st.write("")
            has_existing_audio = bool(audio_b64)
            audio_btn_label = "🔁 Re-generate Audio" if has_existing_audio else "🔊 Generate Audio"
            gen_audio_clicked = st.button(audio_btn_label, key=f"gen_audio_{current_id}")

        if gen_audio_clicked:
            text_for_audio = clean_text_for_voiceover(edited_script or "")
            if not text_for_audio:
                st.warning("⚠️ Script text is empty. Add or generate text first.")
            else:
                try:
                    with st.spinner("Synthesizing clean voiceover..."):
                        mp3_bytes = synthesize_tts_mp3(
                            text=text_for_audio,
                            voice_gender=voice_gender,
                            speed_option=reading_speed,
                            tone_name=voice_tone,
                        )
                        encoded_audio = base64.b64encode(mp3_bytes).decode("ascii")
                        new_dur = compute_duration_info(text_for_audio)
                        update_entry_script(current_id, text_for_audio, new_dur)
                        update_entry_audio(current_id, encoded_audio)
                        st.session_state[editor_key] = text_for_audio
                        audio_b64 = encoded_audio
                    st.success(f"Audio ready ({voice_tone} | {voice_gender} | {reading_speed}).")
                except Exception as e:
                    st.error(f"🚨 Audio Error: {str(e)}")

        if audio_b64:
            try:
                audio_bytes = base64.b64decode(audio_b64.encode("ascii"))
                st.audio(audio_bytes, format="audio/mp3")
                st.download_button(
                    label="⬇️ Download Audio (MP3)",
                    data=audio_bytes,
                    file_name=f"voiceover_{current_id}.mp3",
                    mime="audio/mpeg",
                    key=f"dl_audio_{current_id}",
                )
            except Exception:
                st.warning("⚠️ Stored audio could not be decoded.")

        st.divider()

        tab1, tab2 = st.tabs(["📊 Side-by-Side Comparison", "📱 Full Vertical View"])

        with tab1:
            col1, col2 = st.columns(2)
            with col1:
                st.subheader("🔵 Pexels Results")
                for idx, v in enumerate(v_pexels):
                    st.video(v)
                    st.markdown(f"[⬇️ Download Pexels {idx+1}]({v})")
            with col2:
                st.subheader("🟢 Pixabay Results")
                for idx, v in enumerate(v_pixabay):
                    st.video(v)
                    st.markdown(f"[⬇️ Download Pixabay {idx+1}]({v})")

        with tab2:
            st.subheader("All Collected Assets (High Resolution View)")
            st.write("---")
            st.markdown("#### Pexels Clips")
            for idx, v in enumerate(v_pexels):
                st.video(v)
                st.write(f"Source: Pexels Clip {idx+1}")

            st.write("---")
            st.markdown("#### Pixabay Clips")
            for idx, v in enumerate(v_pixabay):
                st.video(v)
                st.write(f"Source: Pixabay Clip {idx+1}")

        if st.button("Back to Generator"):
            del st.session_state["view_id"]
            st.rerun()
else:
    topic = st.text_input("Enter video topic:", placeholder="e.g., The future of smart infrastructure or اللغة العربية")

    init_tone = st.selectbox(
        "Voiceover Tone (matches topic style & narration):",
        ["Documentary", "Political", "Economic", "Children", "General"],
        key="init_voice_tone",
    )

    prompt_box = st.text_area(
        "Script Prompt Template (editable — supports {topic}, {tone}, {tone_style}):",
        value=st.session_state["prompt_template"],
        height=140,
    )
    st.session_state["prompt_template"] = prompt_box

    if st.button("Generate & Compare Assets"):
        if not GOOGLE_API_KEY:
            st.error("❌ Google API Key is missing.")
        elif not topic:
            st.warning("⚠️ Please enter a topic.")
        else:
            status_msg = st.empty()
            progress_bar = st.progress(0)
            try:
                status_msg.info("⏳ Step 1: Brainstorming Clean Voiceover Script...")
                progress_bar.progress(20)
                final_prompt = build_prompt_from_template(prompt_box, topic, init_tone)
                script = generate_gemini_script(
                    api_key=GOOGLE_API_KEY,
                    model_name=selected_model,
                    prompt_text=final_prompt,
                )

                duration_text = compute_duration_info(script)
                word_count = len(script.split())
                est_seconds = max(5, math.ceil(word_count / 2.5))
                needed_clips = min(max(6, math.ceil(est_seconds / 4)), 10)

                status_msg.info("🔍 Step 2 & 3: Fetching clips from Pexels and Pixabay...")
                progress_bar.progress(65)
                v_pexels, v_pixabay = fetch_media_clips(topic, needed_clips)

                new_id = save_to_db(topic, script, v_pexels, v_pixabay, duration_text, audio_b64="")
                st.session_state["view_id"] = new_id
                st.session_state[f"voice_tone_{new_id}"] = init_tone
                progress_bar.progress(100)
                st.success("✨ Generation Complete!")
                time.sleep(1)
                st.rerun()

            except Exception as e:
                st.error(f"🚨 Error: {str(e)}")
            finally:
                progress_bar.empty()
