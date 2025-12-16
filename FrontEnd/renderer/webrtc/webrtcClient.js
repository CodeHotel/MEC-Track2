export function createWebRtcClient({ offerUrl, log, setStatus }) {
    let pc = null;
    let reconnectTimer = null;
    let isConnecting = false;

    function clearMedia() {
        const v = document.getElementById("video");
        const a = document.getElementById("audio");
        if (v) v.srcObject = null;
        if (a) a.srcObject = null;
    }

    function scheduleReconnect(reason, ms = 7000) {
        log(`WebRTC reconnect in ${ms}ms. Reason: ${reason}`);
        setStatus?.(`Disconnected (${reason}). Reconnecting...`);

        if (pc) {
            try { pc.close(); } catch {}
            pc = null;
        }
        clearMedia();
        isConnecting = false;

        if (reconnectTimer) clearTimeout(reconnectTimer);
        reconnectTimer = setTimeout(start, ms);
    }

    async function start() {
        if (isConnecting) return;
        isConnecting = true;
        if (reconnectTimer) { clearTimeout(reconnectTimer); reconnectTimer = null; }

        try {
            setStatus?.("Connecting (A/V)...");

            pc = new RTCPeerConnection();

            // Receive video
            pc.addTransceiver("video", { direction: "recvonly" });
            // Receive audio (remote -> client)
            pc.addTransceiver("audio", { direction: "recvonly" });

            // Send mic (client -> remote)
            let micStream = null;
            try {
                micStream = await navigator.mediaDevices.getUserMedia({ audio: true, video: false });
                for (const track of micStream.getAudioTracks()) {
                    pc.addTrack(track, micStream);
                }
                log("Mic capture added to PeerConnection");
            } catch (e) {
                log("WARN: could not getUserMedia(audio):", e.message);
            }

            pc.ontrack = (ev) => {
                const kind = ev.track?.kind;
                log("ontrack:", kind);

                if (kind === "video") {
                    const video = document.getElementById("video");
                    if (video) {
                        const stream = ev.streams?.[0] ?? new MediaStream([ev.track]);
                        video.srcObject = stream;
                        video.play().catch(() => {});
                    }
                }

                if (kind === "audio") {
                    const audio = document.getElementById("audio");
                    if (audio) {
                        const stream = ev.streams?.[0] ?? new MediaStream([ev.track]);
                        audio.srcObject = stream;
                        // user gesture might be required depending on OS policy
                        audio.play().catch(() => {});
                    }
                }
            };

            pc.onconnectionstatechange = () => {
                const s = pc.connectionState;
                log("pc state:", s);
                if (s === "failed" || s === "disconnected" || s === "closed") {
                    scheduleReconnect(s);
                }
            };

            const offer = await pc.createOffer();
            await pc.setLocalDescription(offer);

            const res = await fetch(offerUrl, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(pc.localDescription),
            });
            if (!res.ok) throw new Error(`offer HTTP ${res.status}`);

            const answer = await res.json();
            if (!answer?.type || !answer?.sdp) throw new Error("Invalid answer");
            await pc.setRemoteDescription(answer);

            setStatus?.("Connected (A/V)");
            isConnecting = false;
        } catch (e) {
            scheduleReconnect(e.message || String(e));
        }
    }

    function stop() {
        if (reconnectTimer) clearTimeout(reconnectTimer);
        reconnectTimer = null;

        if (pc) {
            try { pc.close(); } catch {}
            pc = null;
        }
        clearMedia();
    }

    return { start, stop };
}
