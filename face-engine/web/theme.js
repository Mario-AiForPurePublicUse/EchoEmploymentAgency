/* Follows the appearance Echo was set to (Light or Dark); with nothing set, the system decides. Its own file, so the page needs no inline script. */
try { const t = localStorage.getItem("eea.appearance"); if (t === "light" || t === "dark") document.documentElement.dataset.theme = t; } catch (_) { /* the system's appearance is used */ }
