export default function ({parentElement, data, setTriggerValue}) {
    const button = parentElement.querySelector("button");
    const status = parentElement.querySelector("span");
    const bus = window.amanatVoice ??= {mic: null, audio: null};
    const synth = window.speechSynthesis;
    const idle = () => {
        button.textContent = data.ready;
        button.setAttribute("aria-pressed", "false");
    };
    idle();
    status.textContent = "";
    button.disabled = false;
    if (data.kind === "mic") {
        button.dataset.mic = "true";
        const Recognition = window.SpeechRecognition || window.webkitSpeechRecognition;
        if (!Recognition || !window.isSecureContext) {
            button.disabled = true;
            status.textContent = data.unsupported;
        }
        let rec;
        function cancel() {
            if (bus.mic !== cancel) return;
            bus.mic = null;
            idle();
            rec?.abort();
        }
        button.onclick = () => {
            if (bus.mic === cancel) return cancel();
            bus.audio?.();
            bus.mic?.();
            status.textContent = "";
            try {
                const current = rec = new Recognition();
                bus.mic = cancel;
                const active = () => current === rec && bus.mic === cancel;
                current.lang = data.lang;
                current.continuous = false;
                current.interimResults = false;
                current.onresult = event => {
                    if (!active()) return;
                    const result = event.results[event.resultIndex ?? 0];
                    if (!result?.isFinal) return;
                    const text = result[0].transcript.trim();
                    cancel();
                    if (text) setTriggerValue("transcript", text);
                    else status.textContent = data.failed;
                };
                current.onerror = event => {
                    if (!active()) return;
                    bus.mic = null;
                    idle();
                    const errors = {"not-allowed": data.denied, "service-not-allowed": data.denied,
                        "audio-capture": data.device, "language-not-supported": data.unsupported,
                        "network": data.network, "no-speech": data.failed};
                    status.textContent = (errors[event.error] || data.failed) + " (" + event.error + ")";
                };
                current.onend = () => {
                    if (!active()) return;
                    bus.mic = null;
                    idle();
                    status.textContent = data.failed;
                };
                current.start();
                button.textContent = data.listening;
                button.setAttribute("aria-pressed", "true");
            } catch {
                bus.mic = null;
                idle();
                status.textContent = data.denied;
            }
        };
        return () => { cancel(); bus.audio?.(); };
    }
    if (!synth || !window.SpeechSynthesisUtterance) {
        button.disabled = true;
        status.textContent = data.failed;
        return;
    }
    function stop() {
        if (bus.audio !== stop) return;
        bus.audio = null;
        synth.cancel();
        idle();
    }
    function play() {
        if (bus.audio === stop) return stop();
        bus.mic?.();
        bus.audio?.();
        status.textContent = "";
        const utterance = new SpeechSynthesisUtterance(data.text);
        utterance.lang = data.lang;
        const voices = synth.getVoices();
        const match = voices.find(v => v.lang === data.lang)
            || voices.find(v => v.lang.split(/[-_]/)[0] === data.lang.split("-")[0]);
        if (match) utterance.voice = match;
        if (voices.length && !match) {
            status.textContent = data.failed;
            return;
        }
        bus.audio = stop;
        button.textContent = data.stop;
        button.setAttribute("aria-pressed", "true");
        utterance.onend = utterance.onerror = event => {
            if (bus.audio !== stop) return;
            bus.audio = null;
            idle();
            if (event.type === "error") status.textContent = data.failed;
        };
        try { synth.speak(utterance); }
        catch { stop(); status.textContent = data.failed; }
    }
    button.onclick = play;
    if (data.auto && button.dataset.played !== data.auto) {
        button.dataset.played = data.auto;
        play();
    }
    return stop;
}
