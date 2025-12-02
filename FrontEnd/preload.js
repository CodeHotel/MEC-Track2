//preload.js

const { contextBridge, ipcRenderer } = require("electron");

// Immediately log that preload loaded
try {
    console.log("[preload] starting");
    ipcRenderer.send("renderer-log", ["[preload] loaded"]);
} catch (e) {
    console.error("[preload] error sending initial log:", e);
}

contextBridge.exposeInMainWorld("electronAPI", {
    sendControl: (data) => ipcRenderer.send("control", data),

    log: (...args) => {
        try {
            ipcRenderer.send("renderer-log", args);
        } catch (e) {
            console.error("[preload] error in log():", e);
        }
    }
});
