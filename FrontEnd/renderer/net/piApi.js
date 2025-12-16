export function createPiApi({ pollUrl, log }) {
    let inflight = false;
    let pendingPayload = null;

    async function doPoll(payload) {
        const res = await fetch(pollUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(payload),
        });

        if (!res.ok) {
            const txt = await res.text().catch(() => "");
            throw new Error(`poll HTTP ${res.status}: ${txt || res.statusText}`);
        }
        return await res.json();
    }

    /**
     * Schedule a poll. If a poll is inflight, it keeps only the latest payload.
     */
    async function pollCoalesced(payload, onState) {
        pendingPayload = payload;

        if (inflight) return;
        inflight = true;

        while (pendingPayload) {
            const p = pendingPayload;
            pendingPayload = null;

            try {
                const json = await doPoll(p);
                onState?.(json?.state);
            } catch (e) {
                log?.(`poll failed: ${e.message}`);
                // if failing, don't spin aggressively; drop pending (optional)
                pendingPayload = null;
            }
        }

        inflight = false;
    }

    return { pollCoalesced };
}
