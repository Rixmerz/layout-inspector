(selectors) => {
/* @inject helpers */

// selector -> hints, for the selectors that expose any.
const out = {};
for (const selector of selectors) {
    try {
        const el = document.querySelector(selector);
        const hints = el && liSourceHints(el);
        if (hints) out[selector] = hints;
    } catch (e) { /* an unusable selector has no hints */ }
}
return out;
}
