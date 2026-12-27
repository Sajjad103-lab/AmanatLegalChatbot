# AmanatLegal | Pakistan Legal Triage & Guidance Assistant

AmanatLegal supports Urdu, English and Roman Urdu. Run from this directory with Python 3.12.

```powershell
pip install -r requirements.txt
streamlit run app.py
```

Open the local URL printed by Streamlit. If the launcher is missing from PATH, use
`python -m streamlit run app.py`.

## Pick one provider

Run the install command above once. For each option use the same PowerShell window for setup and launch. Stop Streamlit with Ctrl+C before relaunching. You can also add the named variable to .env beside app.py or to .streamlit/secrets.toml as a quoted string and refresh. Environment values take precedence over .env, then Streamlit secrets. Keep keys private.

### Groq (Free Tier) - default

Create a [Groq key](https://console.groq.com/keys) on a free account. The app checks the account model list and prefers openai/gpt-oss-120b. Click Refresh models to check again. Check [Groq free plan limits](https://console.groq.com/docs/rate-limits).

```powershell
$env:GROQ_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'Groq API key' -AsSecureString)).Password
streamlit run app.py
```

After HTTP 400 or 404, switch Model in the sidebar and click Retry with selected model. Try openai/gpt-oss-20b if the default is unavailable. Reset Chat clears the clarification count before a new case.

### OpenRouter (Free Models)

Create an [OpenRouter key](https://openrouter.ai/keys) and select OpenRouter in the sidebar. Use [openai/gpt-oss-20b:free](https://openrouter.ai/openai/gpt-oss-20b:free) or [openrouter/free](https://openrouter.ai/openrouter/free) if the default is unavailable. The latter automatically routes to a free model.

```powershell
$env:OPENROUTER_API_KEY = [System.Net.NetworkCredential]::new('', (Read-Host 'OpenRouter API key' -AsSecureString)).Password
streamlit run app.py
```

### Ollama (Local Free)

[Install and start Ollama](https://ollama.com/download/windows) on the machine running Streamlit. If the service is stopped, run `ollama serve` in a separate terminal. Download the [local model](https://ollama.com/library/llama3.2:3b) once, then select Ollama in the sidebar. No key required.

```powershell
ollama pull llama3.2:3b
streamlit run app.py
```

The app calls http://localhost:11434/api/chat. Use a locally installed model with chat support. Run `ollama list` to see installed names.

### Troubleshooting

Free hosted plans have quotas and model availability can change. Check access and credentials for 401/403. Wait for quota reset or select Ollama for 429.  The app never switches providers automatically or generates template replies. Gemini is optional and only called if selected with GEMINI_API_KEY configured. Existing Gemini account restrictions still apply.

## Using AmanatLegal

Choose **Language · زبان** in the sidebar. Urdu is the default. English and Roman Urdu are available. The selection applies to upcoming answers, interface controls and export metadata. Previous messages stay in their original language. Reset Chat keeps your language and provider settings. The Emerald & Warm Ivory theme uses desk.css and .streamlit/config.toml. Keep languages.py with app.py.

Open Case Quick-Intake to select a jurisdiction, prior report and evidence. Apply to Prompt replaces unsent text with an editable starter. The sidebar summarizes the applied draft, which may differ from your edits. Unsent drafts stay out of the model request. Quick prompts and follow-up buttons send immediately. Reset Chat clears the transcript and intake while keeping the selected provider. Transcript timestamps use Pakistan time.

If a reply uses the wrong script, AmanatLegal asks the same provider to restate it once. This may use one additional request. Script checks cannot always distinguish English from Roman Urdu. Review generated information with a licensed advocate.

Keep desk.css and .streamlit/config.toml with the app. Streamlit 1.69 or later is required for the input and layout controls.

## Voice Call mode

This is an in-browser voice-call simulation. It does not use a PSTN or Twilio phone line, dial a number, reach an advocate or contact emergency services.

1. Open AmanatLegal on localhost or HTTPS in a browser with Web Speech support. Keep voice.py and voice.js alongside app.py. No extra Python audio package is needed.
2. Pick your language, choose **Voice Call** in the sidebar and press **Start Call**. With Groq, the default is **Groq recording**. Press the microphone, allow access, speak, stop, preview and click **Send recording to Groq**. The browser uploads the recording to Streamlit. Sending forwards it to [Groq Whisper](https://console.groq.com/docs/speech-to-text) for transcription and uses the account's audio quota. Check the preview and avoid private details.
3. Alternatively use **Browser speech** (the default for other providers). Tap to speak one short turn and pause. The browser automatically submits the final transcript. If the browser speech service fails, use Groq recording. If the recording itself is silent, check microphone permissions, the selected input device and its volume. The text box remains available.
4. **Auto-Speak Replies** reads a brief summary and any labeled advocate verdict during an active call. **Speak Reply** also works in Chat. Use **Stop audio** to interrupt playback. Check the full card for qualifications and details.
5. **Hang Up** stops the microphone and playback. Already submitted requests may finish. Download Chat includes successful spoken turns marked `[Voice]`. Reset Chat clears the transcript.

Recognition uses Pakistani Urdu for Urdu and Roman Urdu speakers, so a Roman Urdu transcript may appear in Urdu script. Responses follow the selected language. Roman Urdu playback uses an English voice for Latin text. Pronunciation, installed voices, microphone permissions and autoplay depend on your browser and device. If autoplay is blocked, try **Speak Reply**.

In Browser speech mode the app receives only transcripts. Browser speech services may process audio or text online even when the chat provider is local Ollama. The recording option is available only with Groq. Use fictional details and turn off automatic playback in public. Privacy and legal scope checks apply to transcribed text after transcription. Review transcripts for recognition errors.

## Scope tests

Start each case with Reset Chat.

| Message | Expected behavior |
| --- | --- |
| biryani kaise banayein? | Refuse locally in the selected language without a generation request, checklist or disclaimer. |
| Article 199 kya hai? | Explain the constitutional provision in the selected language with the disclaimer. |
| mera bike chori hua | Triage the theft and ask only for relevant missing information. |

Obvious unrelated prompts are filtered locally. Ambiguous requests go through the model's scope instructions. Refused exchanges remain visible in the transcript but are excluded from later model context.

## Two-minute viva

1. **0–30s** Show the privacy warning and click Phone theft. Explain what to preserve and what to avoid.
2. **30–60s** Enter “Police ko report kar di hai. Ab kya sambhalun?” Show history and explain that the selected provider receives previous turns.
3. **60–90s** Reset and click Illegal eviction. Point out the emergency warning before the questions. Show the lawyer checklist and disclaimer.
4. **90–120s** Download the Markdown transcript, reset, then try Cyber fraud. Explain why the assistant cannot promise recovery or give court-ready advice.

## How it works

- app.py owns the Streamlit session, topic, sample cases, UTF-8 export and provider selection. llm_client.py sends the full conversation with provider-specific roles, category and starter notes at temperature 0.2. The requested gemini-2.5-flash ID is [deprecated and may be redirected by Google](https://ai.google.dev/gemini-api/docs/deprecations).
- prompts.py loads laws_notes.txt relative to the script, builds instructions, checks risk keywords and renders ordered sections. Missing or unreadable notes use general steps. Replies use plain text. Legacy JSON responses are unpacked when possible and otherwise displayed as text. API errors are displayed and failed turns are excluded from history. Live status indicates the last successful request.
- laws_notes.txt contains editable starter notes only. Each block has a category title, two actions and one caution separated from other blocks by a blank line.

## Limits and privacy

No statute search, amendment tracking, case verification, representation or emergency dispatch. Local rules vary. Verify with a licensed advocate. Keyword checks can miss danger or flag unrelated text. Model answers can be inaccurate. See [Punjab Police emergency contacts](https://www.punjabpolice.gov.pk/contact_details) and [State Bank consumer protection](https://www.sbp.org.pk/our-operations/consumer-protection).

Use fictional details. The basic filter cannot catch all personal data. Never enter CNIC, passwords, OTPs, account details or exact addresses. The app keeps history in session memory and writes no chat database. Each submission sends the full conversation to the selected provider, including earlier turns from other providers. Reset before switching if you want to avoid this. Reset before changing cases. Reset cannot erase provider records or downloaded files. Protect exported transcripts. This demo has no authentication and should run locally.
