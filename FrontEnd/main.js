//main.js
const { app, BrowserWindow, ipcMain } = require("electron");
const path = require("path");

function createWindow() {
    console.log("[main] createWindow()");

    const win = new BrowserWindow({
        width: 1280,
        height: 720,
        webPreferences: {
            preload: path.join(__dirname, "preload.js"),
            contextIsolation: true,
            nodeIntegration: false,
            sandbox: false
        }
    });

    win.loadFile(path.join(__dirname, "renderer", "index.html"));

    // See when the renderer finished loading
    win.webContents.on("did-finish-load", () => {
        console.log("[main] Renderer did-finish-load");
    });

    // Uncomment if you also want DevTools:
    // win.webContents.openDevTools();
}

// Listen for logs from preload/renderer and print them to terminal
ipcMain.on("renderer-log", (event, args) => {
    console.log("[renderer]", ...args);
});

app.whenReady().then(() => {
    console.log("[main] App ready, creating window");
    createWindow();

    app.on("activate", () => {
        if (BrowserWindow.getAllWindows().length === 0) {
            createWindow();
        }
    });
});

app.on("window-all-closed", () => {
    if (process.platform !== "darwin") {
        console.log("[main] window-all-closed → quitting");
        app.quit();
    }
});
