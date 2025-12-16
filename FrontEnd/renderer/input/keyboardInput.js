export function installPushToTalk({ onChange }) {
    let down = false;

    function set(v) {
        if (down === v) return;
        down = v;
        onChange?.(down);
    }

    window.addEventListener("keydown", (e) => {
        if (e.code === "Space") {
            e.preventDefault();
            set(true);
        }
    });

    window.addEventListener("keyup", (e) => {
        if (e.code === "Space") {
            e.preventDefault();
            set(false);
        }
    });

    // if window loses focus, fail-safe: speaking off
    window.addEventListener("blur", () => set(false));

    return {
        get speaking() { return down; }
    };
}
