import streamlit as st
import os
import requests
import sqlite3
import json
import time
import math
from dotenv import load_dotenv

load_dotenv()

APP_VERSION = "V4"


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


def init_db():
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute(
        """CREATE TABLE IF NOT EXISTS history 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT, script TEXT, pexels_v TEXT, pixabay_v TEXT, duration TEXT)"""
    )
    conn.commit()
    conn.close()


def save_to_db(topic, script, pexels_v, pixabay_v, duration):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    cursor = c.execute(
        "INSERT INTO history (topic, script, pexels_v, pixabay_v, duration) VALUES (?, ?, ?, ?, ?)",
        (topic, script, json.dumps(pexels_v), json.dumps(pixabay_v), duration),
    )
    new_id = cursor.lastrowid
    conn.commit()
    conn.close()
    return new_id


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
    c.execute("SELECT topic, script, pexels_v, pixabay_v, duration FROM history WHERE id=?", (entry_id,))
    row = c.fetchone()
    conn.close()
    return row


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
    script_text = "\n".join(texts).strip()
    if not script_text:
        raise Exception(f"Google returned empty response: {str(data)[:300]}")
    return script_text


init_db()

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
    res = get_entry(st.session_state["view_id"])
    if res:
        topic, script, pexels_json, pixabay_json, duration_info = res
        v_pexels = json.loads(pexels_json)
        v_pixabay = json.loads(pixabay_json)

        st.info(f"Viewing Result: {topic} | Est. Duration: {duration_info}")
        with st.expander("📝 Full Script Content", expanded=False):
            st.write(script)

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
    topic = st.text_input("Enter video topic:", placeholder="e.g., The future of smart infrastructure")

    if st.button("Generate & Compare Assets"):
        if not GOOGLE_API_KEY:
            st.error("❌ Google API Key is missing.")
        elif not topic:
            st.warning("⚠️ Please enter a topic.")
        else:
            status_msg = st.empty()
            progress_bar = st.progress(0)
            try:
                status_msg.info("⏳ Step 1: Brainstorming Script...")
                progress_bar.progress(20)
                script = generate_gemini_script(
                    api_key=GOOGLE_API_KEY,
                    model_name=selected_model,
                    prompt_text=f"Write a detailed video script about {topic}",
                )

                word_count = len(script.split())
                est_seconds = math.ceil(word_count / 2.5)
                needed_clips = min(max(6, math.ceil(est_seconds / 4)), 10)
                duration_text = f"~{est_seconds}s ({needed_clips} clips/source)"

                status_msg.info("🔍 Step 2: Fetching clips from Pexels...")
                progress_bar.progress(50)
                v_pexels = []
                if PEXELS_API_KEY:
                    pex_headers = {"Authorization": PEXELS_API_KEY}
                    pex_res = requests.get(
                        f"https://api.pexels.com/videos/search?query={topic}&per_page={needed_clips}",
                        headers=pex_headers,
                        timeout=20,
                    )
                    if pex_res.ok:
                        v_pexels = [
                            v["video_files"][0]["link"]
                            for v in pex_res.json().get("videos", [])
                            if v.get("video_files")
                        ]

                status_msg.info("🔍 Step 3: Fetching clips from Pixabay...")
                progress_bar.progress(80)
                v_pixabay = []
                if PIXABAY_API_KEY:
                    pix_params = {
                        "key": PIXABAY_API_KEY,
                        "q": topic,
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

                new_id = save_to_db(topic, script, v_pexels, v_pixabay, duration_text)
                st.session_state["view_id"] = new_id
                progress_bar.progress(100)
                st.success("✨ Generation Complete!")
                time.sleep(1)
                st.rerun()

            except Exception as e:
                st.error(f"🚨 Error: {str(e)}")
            finally:
                progress_bar.empty()
