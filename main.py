import streamlit as st
import os
import requests
import sqlite3
import json
import time
import math
from dotenv import load_dotenv

load_dotenv()

APP_VERSION = "V1"

GROQ_API_KEY = os.getenv("GROQ_API_KEY") or st.secrets.get("GROQ_API_KEY", "")
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY") or st.secrets.get("PEXELS_API_KEY", "")
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY") or st.secrets.get("PIXABAY_API_KEY", "")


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


def extract_groq_script(response):
    try:
        data = response.json()
    except ValueError:
        raise Exception(f"Non-JSON response from Groq (HTTP {response.status_code}): {response.text[:300]}")

    if not response.ok or "choices" not in data:
        if isinstance(data, dict) and isinstance(data.get("error"), dict):
            msg = data["error"].get("message") or json.dumps(data["error"])
            raise Exception(f"Groq API Error (HTTP {response.status_code}): {msg}")
        raise Exception(f"Unexpected Groq response (HTTP {response.status_code}): {str(data)[:300]}")

    choices = data.get("choices") or []
    if not choices or "message" not in choices[0] or "content" not in choices[0]["message"]:
        raise Exception(f"Groq returned empty choices: {str(data)[:300]}")

    return choices[0]["message"]["content"]


init_db()

st.set_page_config(page_title=f"AI Video factory - {APP_VERSION}", layout="wide")

st.sidebar.title("Factory Control")
st.sidebar.caption(f"Version: {APP_VERSION}")
st.sidebar.subheader("Brain Configuration")
available_models = [
    "llama-3.3-70b-versatile",
    "llama-3.1-8b-instant",
    "gemma2-9b-it",
    "mixtral-8x7b-32768",
]
preset_model = st.sidebar.selectbox("Active AI Model:", available_models)
custom_model = st.sidebar.text_input("Custom Model ID (optional):", placeholder="Leave empty to use selection above")
selected_model = custom_model.strip() if custom_model.strip() else preset_model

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
        if not GROQ_API_KEY:
            st.error("❌ Groq API Key is missing.")
        elif not topic:
            st.warning("⚠️ Please enter a topic.")
        else:
            status_msg = st.empty()
            progress_bar = st.progress(0)
            try:
                status_msg.info("⏳ Step 1: Brainstorming Script...")
                progress_bar.progress(20)
                headers = {
                    "Authorization": f"Bearer {GROQ_API_KEY.strip()}",
                    "Content-Type": "application/json",
                }
                payload = {
                    "model": selected_model,
                    "messages": [{"role": "user", "content": f"Write a detailed video script about {topic}"}],
                }
                res = requests.post(
                    "https://api.groq.com/openai/v1/chat/completions",
                    json=payload,
                    headers=headers,
                    timeout=30,
                )
                script = extract_groq_script(res)

                word_count = len(script.split())
                est_seconds = math.ceil(word_count / 2.5)
                needed_clips = min(max(6, math.ceil(est_seconds / 4)), 10)
                duration_text = f"~{est_seconds}s ({needed_clips} clips/source)"

                status_msg.info("🔍 Step 2: Fetching clips from Pexels...")
                progress_bar.progress(50)
                v_pexels = []
                if PEXELS_API_KEY:
                    pex_headers = {"Authorization": PEXELS_API_KEY.strip()}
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
                        "key": PIXABAY_API_KEY.strip(),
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
