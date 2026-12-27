"""Browser controls for AmanatLegal. Only final transcripts reach Python."""
import re
import io
import wave
from array import array
from pathlib import Path

import streamlit as st
import requests

from llm_client import ProviderError

from languages import DISCLAIMERS, variants


control = st.components.v2.component(
    "amanat_voice",
    html='<div><button type="button"></button><span role="status" aria-live="polite"></span></div>',
    css="""
    div {display:flex; align-items:center; gap:10px; flex-wrap:wrap; font:14px "Segoe UI",sans-serif}
    button {background:#EEF6F2; color:#0F5132; border:1px solid #E5DEC9;
            border-radius:22px; padding:7px 14px; font:inherit; font-weight:600; cursor:pointer}
    button:hover, button[data-mic], button[aria-pressed=true] {background:#0F5132;color:white}
    button:focus-visible {outline:3px solid #1B7A6E;outline-offset:2px}
    button:disabled {background:#FBF9F5;color:#52605B;cursor:default}
    span {color:#B45309;line-height:1.6}
    """,
    js=Path(__file__).with_name("voice.js").read_text(encoding="utf8"),
)


def spoken_summary(body):
    lines = []
    verdict = ""
    for line in body.splitlines():
        text = re.sub(r"[*_#\x60]", "", line).strip(" -")
        if not text or text in DISCLAIMERS or text in variants("Safety / Emergency"):
            continue
        if text.casefold().startswith(tuple(x.casefold() for x in variants("Advocate needed"))):
            verdict = text[:140]
        elif text not in (*variants("Do"), *variants("Don't"), *variants("Documents for your lawyer")):
            lines.append(text)
    brief = " ".join(lines[:2])
    brief = " ".join(re.split(r"(?<=[.!?۔؟])\s+", brief)[:2])
    if len(brief) > 270:
        brief = brief[:270].rsplit(" ", 1)[0] + "…"
    return " ".join(filter(None, (brief, verdict)))


def transcribe(audio, language, key):
    with wave.open(io.BytesIO(audio), "rb") as wav:
        samples = array("h", wav.readframes(wav.getnframes()))
        if not samples or max(map(abs, samples)) < 64:
            return ""
    response = requests.post(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        headers={"Authorization": f"Bearer {key}"},
        files={"file": ("voice.wav", audio, "audio/wav")},
        data={"model": "whisper-large-v3-turbo", "temperature": "0",
              "language": "en" if language == "English" else "ur"},
        timeout=(6, 45), allow_redirects=False,
    )
    if response.status_code != 200:
        raise ProviderError(response.status_code)
    return (response.json().get("text") or "").strip()


def microphone(t, language, session):
    result = control(
        key=f"mic_{session}",
        data=dict(kind="mic", lang="en-US" if language == "English" else "ur-PK",
                  network=t("Browser speech service failed. Try Groq recording or type below."),
                  device=t("No microphone signal. Check the selected input device and volume."),
                  ready=t("Tap to speak"), listening=t("Listening · Cancel"),
                  denied=t("Microphone blocked. Allow microphone access or type below."),
                  unsupported=t("Speech input unavailable. Use HTTPS or localhost in a supported browser, or type below."),
                  failed=t("Could not hear you. Tap again or type below.")),
        on_transcript_change=lambda: None,
    )
    return result.transcript


def speaker(t, body, language, turn_id, auto, session):
    control(key=f"speaker_{turn_id}", data=dict(
        kind="speaker", lang="ur-PK" if language == "Urdu" else "en-PK",
        session=session, auto=auto, text=spoken_summary(body),
        ready=t("Speak Reply"), stop=t("Stop audio"),
        failed=t("Audio unavailable. Read the reply or try Speak Reply.")))
