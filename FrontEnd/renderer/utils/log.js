export function makeLogger() {
    function log(...args) {
        // send to main process console if available
        if (window.electronAPI?.log) {
            try { window.electronAPI.log(...args); } catch {}
        }
        console.log("[renderer]", ...args);

        const statusLogEl = document.getElementById("status-log");
        if (statusLogEl) statusLogEl.textContent = args.map(String).join(" ");
    }

    function setStatus(text) {
        const el = document.getElementById("status");
        if (el) el.textContent = text;
    }

    return { log, setStatus };
}
