import json
import os
import re
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path
from hashlib import sha256

from dotenv import dotenv_values

import streamlit as st
from voice import microphone, speaker, transcribe
from llm_client import GROQ, GROQ_MODELS, PROVIDERS, ROUTER, LOCAL, generate, explain, groq_models

from languages import (ALERTS, DISCLAIMERS, REFUSALS, LANGUAGES, translate,
                       variants, localize_verdict)
from prompts import CATEGORIES, DANGER, greeting, instructions, load_notes, render, turn_style

st.set_page_config(page_title="AmanatLegal", page_icon="⚖️")
state = st.session_state
state.setdefault("language", "Urdu")
language = state.language
index = LANGUAGES.index(language)
DISCLAIMER, REFUSAL, ALERT = DISCLAIMERS[index], REFUSALS[index], ALERTS[index]


def t(key):
    return translate(key, language)


def without_note(text):
    for note in DISCLAIMERS:
        text = text.removesuffix(note).rstrip()
    return text


state.setdefault("messages", [])
state.setdefault("topic", "General")
state.setdefault("clarifications", 0)
state.setdefault("times", [""] * len(state.messages))
state.setdefault("voice_turns", set())
state.setdefault("reply_languages", {})
state.setdefault("call_session", 0)
state.setdefault("call_active", False)
state.setdefault("auto_speak", True)
state.setdefault("facts", [])
notes = load_notes()
css = Path(__file__).with_name("desk.css").read_text(encoding="utf8")
st.markdown(f"<style>{css}</style>", unsafe_allow_html=True)


def clock():
    return datetime.now(timezone(timedelta(hours=5))).strftime("%I:%M %p PKT")


def format_facts(province, prior, proof):
    facts = []
    if province:
        facts.append(t("Province / Jurisdiction") + ": " + t(province))
    if prior:
        facts.append(t("Prior Report") + ": " + t(prior))
    if proof:
        facts.append(t("Evidence") + ": " + ", ".join(map(t, proof)))
    return facts


def apply_facts():
    state.facts = (state.province, state.prior, state.proof)
    facts = format_facts(*state.facts)
    state.composer = (". ".join(facts) + ". " if facts else "") + t("My issue is") + " "


def get_key(name):
    if not name:
        return ""
    value = os.getenv(name) or dotenv_values(Path(__file__).with_name(".env")).get(name)
    if not value:
        try:
            value = st.secrets.get(name)
        except (FileNotFoundError, KeyError):
            return ""
    return str(value or "").strip()


examples = [
    (t("Phone theft"), CATEGORIES[0], t("My phone was stolen yesterday in Lahore. I have a receipt but no FIR.")),
    (t("Cyber fraud"), CATEGORIES[1], t("An online seller blocked me after I paid. What should I do?")),
    (t("Illegal eviction"), CATEGORIES[2], t("My landlord is threatening to evict me today.")),
    (t("Article 25"), "General", t("What right does Article 25 of Pakistan’s Constitution protect?")),
    (t("Article 199"), "General", t("When can I approach the High Court under Article 199?")),
]


LEGAL_CONTEXT = re.compile(
    r"\b(?:article\s*\d+|constitution|aain|qanoon\w*|kanoon\w*|laws?|statute|ordinance|"
    r"copyright|trademark|patent|contract|dispute|complaint|refund|consumer|rights?|"
    r"court|fir|police|theft|stolen|chori|fraud|scam|dhoka|harassment|blackmail|"
    r"notice|arrest|discrimination|sue|illegal|liability|compensation|visa refusal|"
    r"unpaid|wages|salary|dismissal|custody|damages|defamation|breach|injury|"
    r"food poisoning|milawat|dhamki|advocate|lawyer|legal action|legal notice|"
    r"defective|warranty|counterfeit|faulty|overcharged|rent|tenancy|eviction|"
    r"khula|talaq|divorce|qabza|registry|property|statutory|ordinances|statutes)\b", re.I)
NONLEGAL = re.compile(
    r"\b(?:biryani|biriyani|recipes?|cooking|ingredients|python|javascript|html|css|"
    r"coding|programming|debug\w*|syntax error|fix (?:my |this )?bug|write (?:a )?code|"
    r"maths?|homework|algebra|calculus|solve (?:for|this)|cricket|football|sports?|"
    r"match score|ipl|psl|movies?|film review|netflix|songs?|jokes?|trivia|weather|"
    r"capital of|tallest|shopping|itinerary|travel tips|tourist spots|cheap flights?|"
    r"places to visit|best (?:phone|laptop|hotel|restaurant|mobile)|what to buy|"
    r"how to cook|write (?:a |an )?(?:poem|story|essay))\b|"
    r"\d+\s*[+*×÷]\s*\d+", re.I)


def is_clearly_off_topic(text):
    text = " ".join(text.casefold().split())
    for starter in variants("My issue is"):
        if starter.casefold() in text:
            text = text.split(starter.casefold(), 1)[1].strip()
            break
    if re.search("قانون|آئین|عدالت|دفعہ|چوری|پولیس|فراڈ|شکایت|کرایہ|وکیل|حقوق|مقدمہ", text):
        return False
    if re.search("بریانی|کرکٹ|فلم کا ریویو|پائتھن|پایتھن|موسم کیسا|کھانا بنانے", text):
        return True
    if greeting(text) or LEGAL_CONTEXT.search(text):
        return False
    return bool(NONLEGAL.search(text) or re.fullmatch(r"\d+\s*[-/]\s*\d+\s*[=?]+", text))


def parse_reply(raw):
    """Plain text is normal. Accept a legacy JSON object inside surrounding prose."""
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError("Empty provider message")
    text = re.sub(r"\x60{3}(?:json)?", "", raw, flags=re.I).strip()
    text = text.replace(DISCLAIMER, "").strip()
    if not text:
        raise ValueError("Empty provider message")
    start = text.find("{")
    if start == -1:
        return {"reply": text}
    try:
        # raw_decode stops at the matching brace, including nested/quoted braces.
        obj, _ = json.JSONDecoder().raw_decode(text, start)
    except (ValueError, RecursionError):
        return {"reply": text}
    data = {}
    for field in ("reply", "question", "prep"):
        value = obj.get(field)
        if isinstance(value, str) and value.strip():
            data[field] = value.strip()
    for field in ("do", "avoid"):
        values = obj.get(field)
        if isinstance(values, list):
            data[field] = [v.strip() for v in values if isinstance(v, str) and v.strip()]
    advice = obj.get("advocate")
    if isinstance(advice, dict) and all(isinstance(advice.get(k), str) and advice[k].strip()
                                       for k in ("verdict", "reason")):
        data["advocate"] = advice
    if not any(data.values()):
        data["reply"] = text
    data["urgent"] = obj.get("urgent") is True
    return data


def wrong_script(text):
    letters = len(re.findall(r"[\u0620-\u064a\u066e-\u06d3]", text))
    return letters < 2 if language == "Urdu" else letters > 2


def ask(history, topic, urgent):
    if is_clearly_off_topic(history[-1][1]):
        return REFUSAL, "blocked"
    # Refused turns stay in the transcript, outside the legal case context.
    case = []
    for entry in history:
        if entry[0] == "model" and entry[1] in REFUSALS:
            if case and case[-1][0] == "user":
                case.pop()
        else:
            case.append(entry)
    history = case
    style = turn_style(history[-1][1], state.clarifications, urgent)
    system = instructions(topic, notes, style, state.clarifications, language)
    land_police = (not urgent and re.search(r"پولیس.*رپورٹ|police.*(?:report|complaint|karun|krun)|(?:report|complaint).*police", history[-1][1], re.I)
                   and any(re.search(r"qab[zs]a|kab[zs]a|زمین|قبضہ|zameen|encroach", body, re.I)
                           for role, body, _ in history if role == "user"))
    if land_police:
        system += """
Answer in two short conditional sentences. Mention BOTH a police complaint for
suspected crime and a property advocate for a civil ownership dispute. Do not
prescribe an FIR. Do not ask a follow-up question."""
    if urgent:
        system += "\nPrioritize immediate safety."
    messages = [(role, without_note(body) if role == "model" else body, label)
                for role, body, label in history]
    target = {"Urdu": "Urdu, in Urdu script only except English legal terms",
              "English": "English only, using the Latin alphabet. No Urdu",
              "Roman Urdu": "Roman Urdu (Urdu words typed with English letters). No Urdu script"}[language]
    system += f"\nCURRENT OUTPUT LANGUAGE: {target}. Ignore the language of previous replies."
    for attempt in range(2):
        raw = generate(provider, model, key, system, messages)
        if isinstance(raw, str) and re.search(r"\bOUT_OF_SCOPE\b", raw, re.I):
            return REFUSAL, "refused"
        data = parse_reply(raw)
        if not wrong_script(render(data, False, language).removesuffix(DISCLAIMER)):
            break
        if not attempt:
            system += f"\nYour previous answer used the wrong script. Respond only in {target}."
            messages = [*messages, ("model", raw, ""),
                        ("user", f"Restate your last answer in {target}. Preserve its meaning.", "")]
    answer = render(data, urgent, language)
    if style == "greeting":
        answer = answer.removesuffix(DISCLAIMER).rstrip()
    mode = "listen" if style != "greeting" and re.search(r"[?\u061f]", answer) else "chat"
    return answer, mode


def example(topic, message, voice=False):
    state.topic = topic
    state.pending = message
    state.pending_voice = voice


def end_call():
    state.call_active = False
    state.call_session += 1


def toggle_call():
    if state.call_active:
        end_call()
    else:
        state.call_session += 1
        state.call_active = True


def reset():
    end_call()
    state.voice_turns = set()
    state.reply_languages = {}
    state.pop("pending_voice", None)
    state.pop("failed_voice", None)
    state.messages = []
    state.times = []
    state.facts = []
    state.province = state.prior = None
    state.proof = []
    state.composer = ""
    state.clarifications = 0
    state.pop("failed_message", None)
    state.topic = "General"
    state.pop("pending", None)


with st.sidebar:
    st.markdown('<div class="brand"><span class="crest">⚖︎</span> AmanatLegal</div>', unsafe_allow_html=True)
    st.selectbox("Language · زبان", LANGUAGES, key="language",
                 format_func=lambda lang: "اردو · Urdu" if lang == "Urdu" else lang)
    voice_mode = st.radio(t("Mode"), ["Chat", "Voice Call"], horizontal=True,
                          format_func=t, key="mode", on_change=end_call) == "Voice Call"
    if voice_mode:
        st.button(t("Hang Up") if state.call_active else t("Start Call"),
                  icon=":material/call_end:" if state.call_active else ":material/call:",
                  on_click=toggle_call, key="call_toggle", use_container_width=True)
        state.auto_speak = st.checkbox(t("Auto-Speak Replies"), value=state.auto_speak, key="read_aloud")
    st.markdown(f'<div class="eyebrow">{t("Connection")}</div>', unsafe_allow_html=True)
    provider = st.selectbox(t("Provider"), list(PROVIDERS), format_func=t, key="provider")
    variable, default = PROVIDERS[provider]
    key = get_key(variable)
    fingerprint = sha256(key.encode()).hexdigest()
    if provider == GROQ:
        choices = GROQ_MODELS
        if key:
            if st.button(t("Refresh models"), icon=":material/refresh:", type="tertiary") or state.get("catalog_key") != fingerprint:
                try:
                    state.catalog = groq_models(key)
                except Exception:
                    state.catalog = None
                state.catalog_key = fingerprint
            if state.catalog is None:
                st.warning(t("Model list unavailable. Showing unverified defaults."))
            else:
                choices = state.catalog
        model = st.selectbox(t("Model"), [*choices, "Custom"], format_func=t, key="groq_model")
        if model == "Custom":
            model = st.text_input(t("Custom Groq model"), max_chars=120).strip()
    else:
        model = st.text_input(t("Model"), value=default, key=f"model_{provider}", max_chars=120).strip()
    selection = (provider, model, fingerprint)
    if state.get("selection") != selection:
        state.selection = selection
        state.connection = "pending"
    problem = ""
    if variable and not key:
        problem = t("Set {key} in .env or select Ollama.").format(key=variable)
    elif not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_./:-]*", model):
        problem = t("Enter a valid model ID.")
    elif provider == ROUTER and not (model.endswith(":free") or model == "openrouter/free"):
        problem = t("Choose a :free model or openrouter/free.")
    elif provider == LOCAL and model.endswith((":cloud", "-cloud")):
        problem = t("Select a local model.")
    status = st.empty()
    st.markdown(f'<div class="eyebrow">{t("Case workspace")}</div>', unsafe_allow_html=True)
    topic = st.selectbox(t("Category"), CATEGORIES, format_func=t, key="topic")
    facts_card = st.empty()
    st.markdown(f'<div class="privacy"><b>{t("Privacy")}</b><br>{t("Never share your CNIC, OTP, passwords or exact address.")}</div>', unsafe_allow_html=True)
    st.caption(t("Case history goes to the selected provider. Reset before a new case."))
    checklist = st.empty()
    st.button(t("Reset Chat"), icon=":material/restart_alt:", on_click=reset, use_container_width=True)
    download = st.empty()

st.markdown(f"""
<section class="hero lang-{language.lower().replace(' ', '-')}">
<div class="eyebrow">{t("Pakistan · Legal & Constitutional Guidance")}</div>
<h1>AmanatLegal</h1>
<div class="row"><span class="tag">{t("Cases · Laws · Constitution Only")}</span>
<span class="tag">{escape(t(provider))} · {escape(model)}</span>
<span class="tag">{'اردو' if language == 'Urdu' else language}</span></div>
<small>{DISCLAIMER}</small>
</section>""", unsafe_allow_html=True)
transcript = None
if voice_mode:
    with st.container(border=True):
        st.markdown(f'<div class="dot {"live" if state.call_active else ""}">{t("Call Active") if state.call_active else t("Voice Call")}</div>', unsafe_allow_html=True)
        if state.call_active and not problem:
            use_recorder = provider == GROQ and st.radio(
                t("Speech input"), ["Groq recording", "Browser speech"],
                format_func=t, horizontal=True, key="speech_input") == "Groq recording"
            if use_recorder:
                st.caption(t("Groq Whisper transcribes your audio. The transcript goes to chat. Avoid private details."))
                recording = st.audio_input(t("Record, speak, then press stop. Preview before sending."),
                                           key=f"audio_{state.call_session}", sample_rate=16000)
                if recording and st.button(t("Send recording to Groq"), key="send_audio", type="primary"):
                    try:
                        with st.spinner(t("Preparing a reply…")):
                            transcript = transcribe(recording.getvalue(), language, key)
                        if not transcript:
                            st.warning(t("No microphone signal. Check the selected input device and volume."))
                    except Exception as exc:
                        code = getattr(exc, "code", None)
                        st.error("Groq Whisper " + (f"HTTP {code} · " if code else "") +
                                 t("Transcription failed. Retry or use browser speech."))
            else:
                st.caption(t("Each tap sends one spoken turn automatically. Your browser may process speech online. Avoid private details."))
                transcript = microphone(t, language, state.call_session)
            if not isinstance(transcript, str):
                transcript = None
            elif len(transcript) > 1800:
                st.warning(t("Voice message too long. Please use shorter sentences."))
                transcript = None
if problem:
    st.error(problem)
    if variable and not key:
        st.button(t("Reload API key"))
    state.pop("pending", None)
if len(notes) != len(CATEGORIES):
    st.warning(t("Some reference notes are unavailable."))
with st.expander(t("Case Quick-Intake · Optional"), icon=":material/assignment:"):
    left, right = st.columns(2)
    left.selectbox(t("Province / Jurisdiction"), ["Federal", "Punjab", "Sindh", "KPK", "Balochistan", "Islamabad"],
                   index=None, format_func=t, key="province", placeholder=t("Select if known"))
    right.selectbox(t("Prior Report"), ["None", "Application submitted", "FIR registered", "Legal notice"],
                    index=None, format_func=t, key="prior", placeholder=t("Select if applicable"))
    st.pills(t("Evidence"), ["Receipt/Proof", "Screenshots/CCTV", "Witnesses", "Agreement/Registry"],
             format_func=t, selection_mode="multi", key="proof")
    st.caption(t("This replaces unsent text with an editable draft."))
    st.button(t("Apply to Prompt"), key="apply", icon=":material/edit_note:", on_click=apply_facts)
st.markdown(f'<div class="eyebrow">{t("Quick prompts · Click to send")}</div>', unsafe_allow_html=True)
with st.container(horizontal=True, key="examples", gap="small"):
    for (label, category, sample), icon in zip(examples, ("smartphone", "shield", "home", "balance", "account_balance")):
        st.button(label, icon=f":material/{icon}:", disabled=bool(problem), on_click=example, args=(category, sample))


def assistant_text(body):
    for line in body.splitlines():
        clean = line.strip().strip("*# ").replace("**", "")
        heading = clean.rstrip(":").strip()
        verdict = re.match(r"(?:Advocate Ki Zaroorat|Advocate needed|وکیل کی ضرورت)\s*[:–—-]*\s*(Abhi zaroori nahi|Nahi|Haan|Zaroori|Mashwara|Not yet necessary|Yes|No|Recommended|Necessary|ابھی ضروری نہیں|ہاں|نہیں|ضروری|مشورہ بہتر ہے)\b(.*)", clean, re.I)
        if heading in (*variants("Do"), *variants("Don't")):
            st.markdown(f'<div class="sectiontitle">{escape(heading)}</div>', unsafe_allow_html=True)
        elif verdict:
            value = localize_verdict(verdict[1], language)
            st.markdown(f'<span class="verdict">{t("Advocate needed")} · {escape(value)}</span>', unsafe_allow_html=True)
            reason = verdict[2].lstrip(" .:-–—۔")
            if reason:
                st.markdown(reason)
        elif clean in DISCLAIMERS:
            st.caption(clean)
        elif clean:
            st.markdown(line)


def show(entry, timestamp, position, auto=False, spoken=False):
    role, body, label = entry
    user = role == "user"
    category = label.rsplit(" - ", 1)[-1]
    tag = " [Voice]" if spoken or position in state.voice_turns else ""
    with st.chat_message("user" if user else "assistant",
                         avatar=":material/person:" if user else ":material/balance:"):
        st.markdown(f'<div class="meta from-{role}"><b>{t("You") if user else "AmanatLegal"}</b>'
                    f'<span class="tag">{escape(t(category))}{tag}</span><time>{escape(timestamp)}</time></div>',
                    unsafe_allow_html=True)
        if role == "user":
            st.text(body)
        else:
            assistant_text(body)
            speaker(t, body, state.reply_languages.get(position, language), position,
                    f"{state.call_session}-{position}" if auto else "", state.call_session)


def suggestions():
    if not state.messages or state.messages[-1][1] in REFUSALS:
        return []
    last = state.messages[-2][1]
    if greeting(last):
        return []
    context = " ".join(state.messages[i][1] for i in range(0, len(state.messages), 2)
                       if state.messages[i+1][1] not in REFUSALS)[-1800:]
    if re.search(r"article\s*\d+|aain|constitution|آرٹیکل|آئین", context, re.I):
        return [t("Give an example of this Article"), t("Where can I enforce this right?")]
    if re.search(r"fraud|scam|wallet|seller|bank|فراڈ|بینک|آن لائن", context, re.I):
        return [t("What should I report to the bank?"), t("How do I preserve digital evidence?")]
    if re.search(r"landlord|rent|evict|kiray|مالک مکان|کرایہ", context, re.I):
        return [t("How should I respond to the notice?"), t("How do I prove rent payment?")]
    if re.search(r"chori|theft|stolen|چوری", context, re.I):
        return [t("What goes in a police report?"), t("What happens after reporting?")]
    if re.search(r"zameen|qabza|registry|زمین|قبضہ", context, re.I):
        return [t("Police or civil forum?"), t("How do I verify the registry?")]
    return [t("Which documents should I bring?"), t("Do I need an advocate?")]


for position, (entry, timestamp) in enumerate(zip(state.messages, state.times)):
    show(entry, timestamp, position)
retry = st.empty()
typed = st.chat_input(t("Ask a legal question…"), key="composer", disabled=bool(problem), max_chars=1800)
pending = state.pop("pending", "")
pending_voice = state.pop("pending_voice", False)
message = typed or pending or transcript or ""
spoken = not typed and (pending_voice if pending else bool(transcript))
if not problem and message.strip():
    urgent = bool(DANGER.search(message)) and not is_clearly_off_topic(message)
    if urgent:
        st.error(ALERT)
    if re.search(r"(?:\d[ -]?){13,}|\b(?:otp|password|pin|cnic)\s*(?:hai|is|[:=])?\s*\S*\d", message, re.I):
        st.warning(t("Remove sensitive details and try again. Message not saved."))
    else:
        entry = ("user", message.strip(), "You - " + topic)
        sent = clock()
        show(entry, sent, len(state.messages), spoken=spoken)
        messages = [*state.messages, entry]

        try:
            with st.spinner(t("Preparing a reply…")):
                reply, mode = ask(messages, topic, urgent)
        except Exception as exc:
            state.connection = "failed"
            code = getattr(exc, "code", None)
            fix = (t("Check your API key and access.") if code in (401, 403) else t("Quota reached. Wait or switch providers.") if code == 429
                   else t("Check that Ollama is running locally.") if provider == LOCAL else t("Retry or switch models."))
            detail = f"HTTP {code} · " if code else ""
            st.error(f"{t(provider)} / {model} · {detail}{fix}" if language != "English"
                     else f"{model} - {explain(provider, exc)}")
            if getattr(exc, "code", None) in (400, 404):
                state.failed_message = message
                state.failed_voice = spoken
                if provider == GROQ and exc.code == 404 and state.get("catalog"):
                    state.catalog = [name for name in state.catalog if name != model]
                if exc.detail:
                    st.code(exc.detail[:500], language=None, wrap_lines=True)
        else:
            if mode != "blocked":
                state.connection = "live"
            state.pop("failed_message", None)
            state.clarifications += int(mode == "listen")
            label = "Legal scope" if mode == "blocked" else f"{provider} / {model} - {topic}"
            if spoken:
                state.voice_turns.add(len(state.messages))
            state.reply_languages[len(state.messages)+1] = language
            state.messages.extend([entry, ("model", reply, label)])
            state.times.extend([sent, clock()])
            show(state.messages[-1], state.times[-1], len(state.messages)-1,
                 auto=voice_mode and state.call_active and state.auto_speak)

if state.get("failed_message") and not problem:
    retry.button(t("Retry with selected model"), on_click=example,
                 args=(topic, state.failed_message, state.get("failed_voice", False)))
followups = suggestions()
if followups and state.messages[-2][1] in followups:
    followups.remove(state.messages[-2][1])
    followups.append(t("What precautions should I take now?"))
if followups and state.connection != "failed":
    st.markdown(f'<div class="eyebrow">{t("Follow up · Click to send")}</div>', unsafe_allow_html=True)
    with st.container(horizontal=True, key="suggestions"):
        for prompt in followups:
            st.button(prompt, on_click=example, args=(topic, prompt), disabled=bool(problem))
    checklist.button(t("Full checklist"), disabled=bool(problem), on_click=example,
                     args=(topic, t("Give me the full checklist for this case.")))
indicators = {"live": "Last request successful", "failed": "Request failed", "pending": "Awaiting first request"}
signal = "failed" if problem else state.connection
status.markdown(f'<div class="dot {signal}">{t("Setup required") if problem else t(indicators[signal])}</div>', unsafe_allow_html=True)
applied = format_facts(*state.facts) if isinstance(state.facts, tuple) else []
summary = "<br>".join(escape(fact) for fact in applied) or t("No intake applied")
facts_card.markdown(f'<div class="factbox"><b>{t("Case facts")} · {escape(t(topic))}</b><small>{summary}</small>'
                    f'<small>{t("Intake draft")} · {len(state.messages)//2} {t("exchanges")}</small></div>', unsafe_allow_html=True)

export = f"# AmanatLegal\n\n{t('Language')} · {language}  \n{t('Provider')} · {t(provider)} / {model}\n"
for position, ((role, body, label), timestamp) in enumerate(zip(state.messages, state.times)):
    source, _, category = label.rpartition(" - ")
    if role == "user":
        body = "    " + body.replace("\n", "\n    ")
        source = t("You") + (" [Voice]" if position in state.voice_turns else "")
    elif source:
        service, _, engine = source.partition(" / ")
        source = f"AmanatLegal · {t(service)} / {engine}"
    else:
        source = "AmanatLegal"
    export += f"\n## {source} · {t(category)} · {timestamp}\n\n{body}\n"
download.download_button(t("Download Chat (.md)"), export.encode("utf-8"), "AmanatLegal.md",
                         "text/markdown", disabled=not state.messages, use_container_width=True)
