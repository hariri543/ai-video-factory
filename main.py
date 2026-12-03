import streamlit as st
import os
import re
import asyncio
import subprocess
import tempfile
import requests
import sqlite3
import json
import time
import math
import base64
import io
import wave
from dotenv import load_dotenv
from gtts import gTTS
import edge_tts

load_dotenv()

APP_VERSION = "V16"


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
COVERR_API_KEY = sanitize_ascii_key(os.getenv("COVERR_API_KEY") or st.secrets.get("COVERR_API_KEY", ""))
DEFAULT_PIPER_MODEL = (
    os.getenv("PIPER_MODEL_PATH")
    or st.secrets.get("PIPER_MODEL_PATH", "")
    or "/tmp/voices/ar_JO-kareem-medium.onnx"
).strip()

PIPER_HF_BASE = "https://huggingface.co/rhasspy/piper-voices/resolve/main/ar/ar_JO/kareem/medium"

MODEL_CATALOG = {
    "Google Gemini": [
        "gemini-2.5-flash",
        "gemini-3.8-flash",
        "gemini-2.5-pro",
    ],
}

GEMINI_AUDIO_MODELS = [
    "gemini-2.5-flash",
    "gemini-3.8-flash",
]

GEMINI_VOICE_MAP = {
    "Female": {
        "Documentary": "Aoede",
        "Political": "Kore",
        "Economic": "Leda",
        "Children": "Zephyr",
        "General": "Aoede",
    },
    "Male": {
        "Documentary": "Charon",
        "Political": "Fenrir",
        "Economic": "Puck",
        "Children": "Orus",
        "General": "Charon",
    },
}

EDGE_VOICE_CATALOG = {
    "ar": {
        "Female": {
            "Documentary": "ar-SA-ZariyahNeural",
            "Political": "ar-AE-FatimaNeural",
            "Economic": "ar-EG-SalmaNeural",
            "Children": "ar-SA-ZariyahNeural",
            "General": "ar-EG-SalmaNeural",
        },
        "Male": {
            "Documentary": "ar-SA-HamedNeural",
            "Political": "ar-AE-HamdanNeural",
            "Economic": "ar-EG-ShakirNeural",
            "Children": "ar-EG-ShakirNeural",
            "General": "ar-SA-HamedNeural",
        },
    },
    "en": {
        "Female": {
            "Documentary": "en-US-AriaNeural",
            "Political": "en-GB-SoniaNeural",
            "Economic": "en-US-JennyNeural",
            "Children": "en-US-AnaNeural",
            "General": "en-US-JennyNeural",
        },
        "Male": {
            "Documentary": "en-GB-RyanNeural",
            "Political": "en-US-GuyNeural",
            "Economic": "en-US-ChristopherNeural",
            "Children": "en-US-GuyNeural",
            "General": "en-US-GuyNeural",
        },
    },
}

TONE_PROFILES = {
    "Documentary": {
        "default_speed": "Normal",
        "direction": "Speak in a calm, authoritative, narrative documentary style.",
        "rate_normal": "-8%",
        "rate_slow": "-22%",
        "pitch": "-4Hz",
        "piper_scale_normal": "1.05",
        "piper_scale_slow": "1.25",
    },
    "Political": {
        "default_speed": "Normal",
        "direction": "Speak in a measured, formal, analytical political broadcast style.",
        "rate_normal": "+2%",
        "rate_slow": "-15%",
        "pitch": "-2Hz",
        "piper_scale_normal": "0.98",
        "piper_scale_slow": "1.18",
    },
    "Economic": {
        "default_speed": "Normal",
        "direction": "Speak in a clear, structured, objective economic commentary style.",
        "rate_normal": "+0%",
        "rate_slow": "-15%",
        "pitch": "+0Hz",
        "piper_scale_normal": "1.0",
        "piper_scale_slow": "1.2",
    },
    "Children": {
        "default_speed": "Slow",
        "direction": "Speak in a warm, friendly, gentle, clear style suited for children.",
        "rate_normal": "-12%",
        "rate_slow": "-25%",
        "pitch": "+8Hz",
        "piper_scale_normal": "1.15",
        "piper_scale_slow": "1.32",
    },
    "General": {
        "default_speed": "Normal",
        "direction": "Speak in a natural, clear, conversational narration style.",
        "rate_normal": "+0%",
        "rate_slow": "-15%",
        "pitch": "+0Hz",
        "piper_scale_normal": "1.0",
        "piper_scale_slow": "1.2",
    },
}

DEFAULT_PROMPT_TEMPLATE = (
    "Write a natural spoken voiceover script about: '{topic}'.\n"
    "Strict formatting rules for voiceover:\n"
    "- Output pure spoken sentences only.\n"
    "- Do NOT use asterisks (*), markdown symbols (#, -, `), bullet points, emojis, stage directions like [Scene 1] or (Pause), or labels like Narrator:.\n"
    "- Match the exact language of '{topic}' (Arabic if the topic is in Arabic, English if the topic is in English)."
)


def clean_text_for_voiceover(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    cleaned = re.sub(r"[\*\#\~\_\`\•\▶\▸\►]+", " ", cleaned)
    cleaned = re.sub(r"\[[^\]]*\]", " ", cleaned)
    cleaned = re.sub(r"\([^\)]*\)", " ", cleaned)
    cleaned = re.sub(r"(?im)^(narrator|voiceover|speaker|scene\s*\d*|المعلق|المتحدث|المشهد\s*\d*)\s*:\s*", "", cleaned)
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in cleaned.splitlines()]
    lines = [line for line in lines if line]
    return "\n\n".join(lines).strip()


def init_db():
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute(
        """CREATE TABLE IF NOT EXISTS history 
                 (id INTEGER PRIMARY KEY AUTOINCREMENT, topic TEXT, script TEXT, pexels_v TEXT, pixabay_v TEXT, coverr_v TEXT, duration TEXT, audio_b64 TEXT, audio_mime TEXT, audio_engine TEXT)"""
    )
    c.execute("PRAGMA table_info(history)")
    cols = [row[1] for row in c.fetchall()]
    if "coverr_v" not in cols:
        c.execute("ALTER TABLE history ADD COLUMN coverr_v TEXT")
    if "audio_b64" not in cols:
        c.execute("ALTER TABLE history ADD COLUMN audio_b64 TEXT")
    if "audio_mime" not in cols:
        c.execute("ALTER TABLE history ADD COLUMN audio_mime TEXT")
    if "audio_engine" not in cols:
        c.execute("ALTER TABLE history ADD COLUMN audio_engine TEXT")
    conn.commit()
    conn.close()


def save_to_db(topic, script, pexels_v, pixabay_v, duration, coverr_v=None, audio_b64="", audio_mime="audio/mp3", audio_engine=""):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    cursor = c.execute(
        "INSERT INTO history (topic, script, pexels_v, pixabay_v, coverr_v, duration, audio_b64, audio_mime, audio_engine) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            topic,
            script,
            json.dumps(pexels_v),
            json.dumps(pixabay_v),
            json.dumps(coverr_v or []),
            duration,
            audio_b64 or "",
            audio_mime or "audio/mp3",
            audio_engine or "",
        ),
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


def update_entry_audio(entry_id, audio_b64, audio_mime="audio/mp3", audio_engine=""):
    conn = sqlite3.connect("history.db")
    c = conn.cursor()
    c.execute(
        "UPDATE history SET audio_b64=?, audio_mime=?, audio_engine=? WHERE id=?",
        (audio_b64 or "", audio_mime or "audio/mp3", audio_engine or "", entry_id),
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
    c.execute(
        "SELECT topic, script, pexels_v, pixabay_v, coverr_v, duration, audio_b64, audio_mime, audio_engine FROM history WHERE id=?",
        (entry_id,),
    )
    row = c.fetchone()
    conn.close()
    return row


def compute_duration_info(script_text: str) -> str:
    word_count = len((script_text or "").split())
    est_seconds = max(5, math.ceil(word_count / 2.5))
    needed_clips = min(max(6, math.ceil(est_seconds / 4)), 10)
    return f"~{est_seconds}s ({needed_clips} clips/source)"


def build_prompt_from_template(template_text: str, topic_text: str) -> str:
    tpl = (template_text or "").strip() or DEFAULT_PROMPT_TEMPLATE
    topic_clean = (topic_text or "").strip()
    if "{topic}" in tpl:
        rendered = tpl.replace("{topic}", topic_clean)
    else:
        rendered = f"{tpl}\n\nTopic: {topic_clean}"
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


def ensure_piper_model_available(model_path: str) -> str:
    target_onnx = (model_path or "").strip() or DEFAULT_PIPER_MODEL
    target_json = f"{target_onnx}.json"

    if os.path.isfile(target_onnx) and os.path.isfile(target_json):
        return target_onnx

    cache_dir = "/tmp/voices"
    os.makedirs(cache_dir, exist_ok=True)
    cached_onnx = os.path.join(cache_dir, "ar_JO-kareem-medium.onnx")
    cached_json = f"{cached_onnx}.json"

    if not (os.path.isfile(cached_onnx) and os.path.isfile(cached_json)):
        for fname, dest in [
            ("ar_JO-kareem-medium.onnx", cached_onnx),
            ("ar_JO-kareem-medium.onnx.json", cached_json),
        ]:
            resp = requests.get(f"{PIPER_HF_BASE}/{fname}", stream=True, timeout=120)
            resp.raise_for_status()
            tmp_dest = f"{dest}.part"
            with open(tmp_dest, "wb") as out_f:
                for chunk in resp.iter_content(chunk_size=1024 * 256):
                    if chunk:
                        out_f.write(chunk)
            os.replace(tmp_dest, dest)

    return cached_onnx


def synthesize_piper_offline(
    spoken_text: str,
    model_path: str,
    speed_option: str = "Normal",
    tone_name: str = "Documentary",
):
    model_file = ensure_piper_model_available(model_path)
    tone_cfg = TONE_PROFILES.get(tone_name, TONE_PROFILES["General"])
    length_scale = tone_cfg["piper_scale_slow"] if speed_option == "Slow" else tone_cfg["piper_scale_normal"]

    with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp_wav:
        wav_path = tmp_wav.name

    try:
        cmd_candidates = [
            ["piper", "--model", model_file, "--output_file", wav_path, "--length_scale", str(length_scale)],
            ["python", "-m", "piper", "--model", model_file, "--output_file", wav_path, "--length_scale", str(length_scale)],
        ]
        last_err = ""
        for cmd in cmd_candidates:
            try:
                proc = subprocess.run(
                    cmd,
                    input=spoken_text,
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    timeout=60,
                )
                if proc.returncode == 0 and os.path.isfile(wav_path) and os.path.getsize(wav_path) > 0:
                    with open(wav_path, "rb") as f:
                        wav_bytes = f.read()
                    model_label = os.path.basename(model_file)
                    return wav_bytes, "audio/wav", "wav", f"Piper Offline ({model_label} | scale {length_scale})"
                last_err = (proc.stderr or proc.stdout or "").strip() or f"exit code {proc.returncode}"
            except FileNotFoundError:
                last_err = f"Command not found: {cmd[0]}"
                continue

        try:
            from piper import PiperVoice

            voice = PiperVoice.load(model_file)
            buf = io.BytesIO()
            with wave.open(buf, "wb") as wf:
                voice.synthesize_wav(spoken_text, wf)
            buf.seek(0)
            wav_bytes = buf.read()
            if wav_bytes:
                model_label = os.path.basename(model_file)
                return wav_bytes, "audio/wav", "wav", f"Piper Python ({model_label})"
        except Exception as py_err:
            last_err = f"{last_err} | Python API: {py_err}".strip(" |")

        raise Exception(f"Piper offline synthesis failed: {last_err}")
    finally:
        if os.path.exists(wav_path):
            try:
                os.remove(wav_path)
            except OSError:
                pass


def _pcm_to_wav_bytes(pcm_bytes: bytes, sample_rate: int = 24000, channels: int = 1, sample_width: int = 2) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(sample_width)
        wf.setframerate(sample_rate)
        wf.writeframes(pcm_bytes)
    buf.seek(0)
    return buf.read()


def synthesize_gemini_audio(
    api_key: str,
    model_name: str,
    spoken_text: str,
    voice_gender: str = "Female",
    speed_option: str = "Normal",
    tone_name: str = "Documentary",
):
    if not api_key:
        raise ValueError("Google API Key is missing.")

    tone_cfg = TONE_PROFILES.get(tone_name, TONE_PROFILES["General"])
    voice_name = GEMINI_VOICE_MAP.get(voice_gender, GEMINI_VOICE_MAP["Female"]).get(tone_name, "Aoede")
    pace_note = "Read slowly and deliberately." if speed_option == "Slow" else "Read at a steady, natural pace."

    prompt_payload = (
        f"{tone_cfg['direction']} {pace_note}\n"
        f"Read the following script aloud naturally without adding intro or outro remarks:\n\n"
        f"{spoken_text}"
    )

    candidate_models = [model_name] + [m for m in GEMINI_AUDIO_MODELS if m != model_name]
    last_err = None

    for m_name in candidate_models:
        url = f"https://generativelanguage.googleapis.com/v1beta/models/{m_name}:generateContent"
        payload = {
            "contents": [
                {
                    "parts": [{"text": prompt_payload}],
                }
            ],
            "generationConfig": {
                "responseModalities": ["AUDIO"],
                "speechConfig": {
                    "voiceConfig": {
                        "prebuiltVoiceConfig": {
                            "voiceName": voice_name,
                        }
                    }
                },
            },
        }
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        }
        resp = requests.post(url, json=payload, headers=headers, timeout=45)
        try:
            data = resp.json()
        except ValueError:
            last_err = f"Non-JSON response from Gemini audio ({m_name}): HTTP {resp.status_code}"
            continue

        if not resp.ok:
            err_msg = ""
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                err_msg = data["error"].get("message") or json.dumps(data["error"])
            last_err = f"Gemini Audio ({m_name}) HTTP {resp.status_code}: {err_msg}"
            continue

        candidates = data.get("candidates") or []
        finish_reason = candidates[0].get("finishReason", "") if candidates else ""
        parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
        for part in parts:
            inline_data = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline_data, dict) and inline_data.get("data"):
                raw_b64 = inline_data["data"]
                mime_type = (inline_data.get("mimeType") or inline_data.get("mime_type") or "audio/wav").lower()
                raw_bytes = base64.b64decode(raw_b64)
                if "pcm" in mime_type or "l16" in mime_type or mime_type == "audio/raw":
                    wav_bytes = _pcm_to_wav_bytes(raw_bytes, sample_rate=24000, channels=1, sample_width=2)
                    return wav_bytes, "audio/wav", "wav", voice_name
                ext = "mp3" if "mp3" in mime_type or "mpeg" in mime_type else "wav"
                return raw_bytes, mime_type, ext, voice_name

        last_err = f"Gemini ({m_name}) returned no inline audio part (finishReason={finish_reason or 'unknown'})."

    raise Exception(last_err or "Gemini audio generation failed.")


async def _edge_synthesize_async(text: str, voice_name: str, rate_str: str, pitch_str: str) -> bytes:
    communicate = edge_tts.Communicate(text=text, voice=voice_name, rate=rate_str, pitch=pitch_str)
    buf = io.BytesIO()
    async for chunk in communicate.stream():
        if chunk.get("type") == "audio" and chunk.get("data"):
            buf.write(chunk["data"])
    buf.seek(0)
    return buf.read()


def _run_edge_tts_sync(text: str, voice_name: str, rate_str: str, pitch_str: str) -> bytes:
    try:
        return asyncio.run(_edge_synthesize_async(text, voice_name, rate_str, pitch_str))
    except RuntimeError:
        loop = asyncio.new_event_loop()
        try:
            return loop.run_until_complete(_edge_synthesize_async(text, voice_name, rate_str, pitch_str))
        finally:
            loop.close()


def synthesize_edge_audio(spoken_text: str, voice_gender: str, speed_option: str, tone_name: str):
    lang_code = detect_tts_lang(spoken_text)
    tone_cfg = TONE_PROFILES.get(tone_name, TONE_PROFILES["General"])
    rate_str = tone_cfg["rate_slow"] if speed_option == "Slow" else tone_cfg["rate_normal"]
    pitch_str = tone_cfg["pitch"]
    edge_voice = EDGE_VOICE_CATALOG.get(lang_code, EDGE_VOICE_CATALOG["en"]).get(voice_gender, {}).get(tone_name)

    if not edge_voice:
        raise Exception("No Edge TTS voice mapped for selection.")

    audio_data = _run_edge_tts_sync(spoken_text, edge_voice, rate_str, pitch_str)
    if not audio_data:
        raise Exception("Edge TTS returned empty audio.")
    return audio_data, "audio/mp3", "mp3", f"Edge TTS ({edge_voice} | {rate_str} | {pitch_str})"


def synthesize_voiceover(
    text: str,
    model_name: str,
    voice_gender: str = "Female",
    speed_option: str = "Normal",
    tone_name: str = "Documentary",
    engine_mode: str = "Auto (Gemini -> Edge TTS)",
    piper_model_path: str = DEFAULT_PIPER_MODEL,
):
    spoken_text = clean_text_for_voiceover(text)
    if not spoken_text:
        raise ValueError("Script text is empty after cleaning.")

    if engine_mode == "Piper TTS (Local Offline)":
        audio_bytes, mime_type, ext, piper_label = synthesize_piper_offline(
            spoken_text=spoken_text,
            model_path=piper_model_path,
            speed_option=speed_option,
            tone_name=tone_name,
        )
        return audio_bytes, mime_type, ext, piper_label, ""

    if engine_mode == "Gemini Audio Only":
        audio_bytes, mime_type, ext, g_voice = synthesize_gemini_audio(
            api_key=GOOGLE_API_KEY,
            model_name=model_name,
            spoken_text=spoken_text,
            voice_gender=voice_gender,
            speed_option=speed_option,
            tone_name=tone_name,
        )
        return audio_bytes, mime_type, ext, f"Gemini Audio ({g_voice})", ""

    gemini_reason = ""
    if engine_mode == "Auto (Gemini -> Edge TTS)" and GOOGLE_API_KEY:
        try:
            audio_bytes, mime_type, ext, g_voice = synthesize_gemini_audio(
                api_key=GOOGLE_API_KEY,
                model_name=model_name,
                spoken_text=spoken_text,
                voice_gender=voice_gender,
                speed_option=speed_option,
                tone_name=tone_name,
            )
            if audio_bytes:
                return audio_bytes, mime_type, ext, f"Gemini Audio ({g_voice})", ""
        except Exception as e:
            gemini_reason = str(e)

    try:
        audio_data, mime_type, ext, edge_label = synthesize_edge_audio(
            spoken_text=spoken_text,
            voice_gender=voice_gender,
            speed_option=speed_option,
            tone_name=tone_name,
        )
        note = f"Fallback used ({gemini_reason})" if gemini_reason else ""
        return audio_data, mime_type, ext, edge_label, note
    except Exception as ee:
        gemini_reason = f"{gemini_reason} | Edge TTS: {ee}".strip(" |")

    lang_code = detect_tts_lang(spoken_text)
    buf = io.BytesIO()
    tts = gTTS(text=spoken_text, lang=lang_code, slow=(speed_option == "Slow"))
    tts.write_to_fp(buf)
    buf.seek(0)
    note = f"Fallback used ({gemini_reason})" if gemini_reason else ""
    return buf.read(), "audio/mp3", "mp3", "gTTS Fallback", note


def generate_gemini_script(api_key: str, model_name: str, prompt_text: str, retries: int = 2) -> str:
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

    last_err = None
    for attempt in range(retries + 1):
        response = requests.post(url, json=payload, headers=headers, timeout=30)
        try:
            data = response.json()
        except ValueError:
            raise Exception(f"Non-JSON response from Google (HTTP {response.status_code}): {response.text[:300]}")

        if not response.ok:
            err_msg = ""
            if isinstance(data, dict) and isinstance(data.get("error"), dict):
                err_msg = data["error"].get("message") or json.dumps(data["error"])
            last_err = f"Google API Error (HTTP {response.status_code}): {err_msg or str(data)[:300]}"
            if response.status_code in (429, 500, 502, 503, 504) and attempt < retries:
                time.sleep(1.5 * (attempt + 1))
                continue
            raise Exception(last_err)

        candidates = data.get("candidates") or []
        parts = (candidates[0].get("content", {}).get("parts") or []) if candidates else []
        texts = [p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")]
        raw_script = "\n".join(texts).strip()
        if not raw_script:
            raise Exception(f"Google returned empty response: {str(data)[:300]}")
        return clean_text_for_voiceover(raw_script)

    raise Exception(last_err or "Failed to generate script.")


def fetch_media_clips(topic_text: str, needed_clips: int):
    v_pexels = []
    if PEXELS_API_KEY:
        pex_headers = {"Authorization": PEXELS_API_KEY}
        pex_res = requests.get(
            "https://api.pexels.com/videos/search",
            params={"query": topic_text, "per_page": needed_clips},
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
        }
        pix_res = requests.get("https://pixabay.com/api/videos/", params=pix_params, timeout=20)
        if pix_res.ok:
            for h in pix_res.json().get("hits", []):
                videos_map = h.get("videos") or {}
                url = (
                    (videos_map.get("medium") or {}).get("url")
                    or (videos_map.get("large") or {}).get("url")
                    or (videos_map.get("small") or {}).get("url")
                    or (videos_map.get("tiny") or {}).get("url")
                )
                if url:
                    v_pixabay.append(url)
        else:
            st.warning(f"⚠️ Pixabay API returned HTTP {pix_res.status_code}: {pix_res.text[:200]}")

    v_coverr = []
    if COVERR_API_KEY:
        cov_params = {
            "query": topic_text,
            "urls": "true",
            "page_size": needed_clips,
            "api_key": COVERR_API_KEY,
        }
        cov_headers = {
            "Authorization": f"Bearer {COVERR_API_KEY}",
            "x-api-key": COVERR_API_KEY,
        }
        cov_res = requests.get("https://api.coverr.co/videos", params=cov_params, headers=cov_headers, timeout=20)
        if cov_res.ok:
            cov_data = cov_res.json()
            hits = cov_data.get("hits") or cov_data.get("videos") or []
            for item in hits:
                urls_obj = item.get("urls") or {}
                url = urls_obj.get("mp4") or urls_obj.get("mp4_preview") or urls_obj.get("mp4_download") or ""
                if url:
                    v_coverr.append(url)
        else:
            st.warning(f"⚠️ Coverr API returned HTTP {cov_res.status_code}: {cov_res.text[:200]}")

    return v_pexels, v_pixabay, v_coverr


def on_clean_script_click(entry_id: int, editor_key: str):
    current_val = st.session_state.get(editor_key, "")
    cleaned_now = clean_text_for_voiceover(current_val)
    st.session_state[editor_key] = cleaned_now
    new_dur = compute_duration_info(cleaned_now)
    update_entry_script(entry_id, cleaned_now, new_dur)


def on_regenerate_script_click(entry_id: int, editor_key: str, topic_text: str, model_name: str, prompt_tpl: str):
    if not GOOGLE_API_KEY:
        st.session_state[f"script_status_err_{entry_id}"] = "Google API Key is missing."
        return
    try:
        final_prompt = build_prompt_from_template(prompt_tpl, topic_text)
        fresh_script = generate_gemini_script(
            api_key=GOOGLE_API_KEY,
            model_name=model_name,
            prompt_text=final_prompt,
        )
        new_dur = compute_duration_info(fresh_script)
        update_entry_script(entry_id, fresh_script, new_dur)
        st.session_state[editor_key] = fresh_script
        st.session_state[f"script_status_ok_{entry_id}"] = "New clean script generated."
    except Exception as e:
        st.session_state[f"script_status_err_{entry_id}"] = str(e)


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
        topic, script, pexels_json, pixabay_json, coverr_json, duration_info, audio_b64, audio_mime, audio_engine = res
        v_pexels = json.loads(pexels_json or "[]")
        v_pixabay = json.loads(pixabay_json or "[]")
        v_coverr = json.loads(coverr_json or "[]")
        active_mime = audio_mime or "audio/mp3"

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

        ok_msg = st.session_state.pop(f"script_status_ok_{current_id}", None)
        err_msg = st.session_state.pop(f"script_status_err_{current_id}", None)
        if ok_msg:
            st.success(ok_msg)
        if err_msg:
            st.error(f"🚨 Error: {err_msg}")

        col_act1, col_act2, col_act3, col_act4 = st.columns(4)
        with col_act1:
            if st.button("💾 Save Script Changes", key=f"save_script_{current_id}"):
                new_dur = compute_duration_info(edited_script)
                update_entry_script(current_id, edited_script, new_dur)
                st.success("Script saved. You can now generate or update the audio.")

        with col_act2:
            st.button(
                "🧹 Strip Stars & Symbols",
                key=f"clean_script_{current_id}",
                on_click=on_clean_script_click,
                args=(current_id, editor_key),
            )

        with col_act3:
            st.button(
                "🔄 Regenerate Script",
                key=f"regen_script_{current_id}",
                on_click=on_regenerate_script_click,
                args=(current_id, editor_key, topic, selected_model, st.session_state["prompt_template"]),
            )

        with col_act4:
            if st.button("✍️ Change Prompt & Search", key=f"change_prompt_go_{current_id}"):
                del st.session_state["view_id"]
                st.rerun()

        st.divider()

        st.subheader("🎙️ Voiceover Studio (Generate & Re-generate Audio)")
        v_col1, v_col2, v_col3, v_col4, v_col5 = st.columns(5)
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
            engine_mode = st.selectbox(
                "Audio Engine Mode:",
                [
                    "Auto (Gemini -> Edge TTS)",
                    "Piper TTS (Local Offline)",
                    "Edge TTS (Fast Neural)",
                    "Gemini Audio Only",
                ],
                key=f"engine_mode_{current_id}",
            )
        with v_col5:
            st.write("")
            st.write("")
            has_existing_audio = bool(audio_b64)
            audio_btn_label = "🔁 Re-generate Audio" if has_existing_audio else "🔊 Generate Audio"
            gen_audio_clicked = st.button(audio_btn_label, key=f"gen_audio_{current_id}")

        piper_model_input = DEFAULT_PIPER_MODEL
        if engine_mode == "Piper TTS (Local Offline)":
            piper_model_input = st.text_input(
                "Piper Local .onnx Model Path (auto-cached in /tmp/voices if missing):",
                value=DEFAULT_PIPER_MODEL,
                key=f"piper_model_{current_id}",
            )

        if gen_audio_clicked:
            text_for_audio = clean_text_for_voiceover(edited_script or "")
            if not text_for_audio:
                st.warning("⚠️ Script text is empty. Add or generate text first.")
            else:
                try:
                    with st.spinner("Synthesizing voiceover..."):
                        audio_bytes, mime_type, ext, engine_used, fallback_note = synthesize_voiceover(
                            text=text_for_audio,
                            model_name=selected_model,
                            voice_gender=voice_gender,
                            speed_option=reading_speed,
                            tone_name=voice_tone,
                            engine_mode=engine_mode,
                            piper_model_path=piper_model_input,
                        )
                        encoded_audio = base64.b64encode(audio_bytes).decode("ascii")
                        new_dur = compute_duration_info(text_for_audio)
                        update_entry_script(current_id, text_for_audio, new_dur)
                        update_entry_audio(current_id, encoded_audio, audio_mime=mime_type, audio_engine=engine_used)
                        audio_b64 = encoded_audio
                        active_mime = mime_type
                        audio_engine = engine_used
                        st.session_state[f"audio_ext_{current_id}"] = ext
                    st.success(f"Engine: {engine_used} ({voice_tone} | {voice_gender} | {reading_speed}).")
                    if fallback_note:
                        st.caption(fallback_note)
                except Exception as e:
                    st.error(f"🚨 Audio Error: {str(e)}")

        if audio_b64:
            try:
                if audio_engine:
                    st.caption(f"Current Audio Engine: {audio_engine}")
                audio_bytes = base64.b64decode(audio_b64.encode("ascii"))
                dl_ext = st.session_state.get(f"audio_ext_{current_id}", "wav" if "wav" in active_mime else "mp3")
                st.audio(audio_bytes, format=active_mime)
                st.download_button(
                    label=f"⬇️ Download Audio ({dl_ext.upper()})",
                    data=audio_bytes,
                    file_name=f"voiceover_{current_id}.{dl_ext}",
                    mime=active_mime,
                    key=f"dl_audio_{current_id}",
                )
            except Exception:
                st.warning("⚠️ Stored audio could not be decoded.")

        st.divider()

        tab1, tab2 = st.tabs(["📊 Side-by-Side Comparison", "📱 Full Vertical View"])

        with tab1:
            col1, col2, col3 = st.columns(3)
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
            with col3:
                st.subheader("🟣 Coverr Results")
                for idx, v in enumerate(v_coverr):
                    st.video(v)
                    st.markdown(f"[⬇️ Download Coverr {idx+1}]({v})")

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

            st.write("---")
            st.markdown("#### Coverr Clips")
            for idx, v in enumerate(v_coverr):
                st.video(v)
                st.write(f"Source: Coverr Clip {idx+1}")

        if st.button("Back to Generator"):
            del st.session_state["view_id"]
            st.rerun()
else:
    topic = st.text_input("Enter video topic:", placeholder="e.g., The future of smart infrastructure or فرعون")

    prompt_box = st.text_area(
        "Script Prompt Template (editable — use {topic} where the topic should be inserted):",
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
                final_prompt = build_prompt_from_template(prompt_box, topic)
                script = generate_gemini_script(
                    api_key=GOOGLE_API_KEY,
                    model_name=selected_model,
                    prompt_text=final_prompt,
                )

                duration_text = compute_duration_info(script)
                word_count = len(script.split())
                est_seconds = max(5, math.ceil(word_count / 2.5))
                needed_clips = min(max(6, math.ceil(est_seconds / 4)), 10)

                status_msg.info("🔍 Step 2 & 3: Fetching clips from Pexels, Pixabay, and Coverr...")
                progress_bar.progress(65)
                v_pexels, v_pixabay, v_coverr = fetch_media_clips(topic, needed_clips)

                new_id = save_to_db(
                    topic,
                    script,
                    v_pexels,
                    v_pixabay,
                    duration_text,
                    coverr_v=v_coverr,
                    audio_b64="",
                    audio_mime="audio/mp3",
                    audio_engine="",
                )
                st.session_state["view_id"] = new_id
                progress_bar.progress(100)
                st.success("✨ Generation Complete!")
                time.sleep(1)
                st.rerun()

            except Exception as e:
                st.error(f"🚨 Error: {str(e)}")
            finally:
                progress_bar.empty()
