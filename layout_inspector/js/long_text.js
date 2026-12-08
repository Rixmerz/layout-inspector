(factor) => {
/* @inject helpers */

// Stress test for overflow and truncation: repeat every visible text node and
// input placeholder `factor` times. Words are repeated with spaces, so the
// text can still wrap where the CSS lets it and only overflows where it cannot.
const MAX_CHARS = 4000;
const visibleCache = new Map();

function visible(el) {
    if (!visibleCache.has(el)) visibleCache.set(el, el.getClientRects().length > 0);
    return visibleCache.get(el);
}

function repeat(text) {
    const unit = text.trim();
    let out = unit;
    for (let i = 1; i < factor && out.length < MAX_CHARS; i++) out += ' ' + unit;
    return out.length > MAX_CHARS ? out.slice(0, MAX_CHARS) : out;
}

let changed = 0;
const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
const nodes = [];
for (let n = walker.nextNode(); n; n = walker.nextNode()) nodes.push(n);
for (const node of nodes) {
    const parent = node.parentElement;
    if (!parent || LI_SKIP_TAGS.has(parent.tagName.toLowerCase())) continue;
    if (parent.tagName === 'TEXTAREA' || !node.nodeValue.trim() || !visible(parent)) continue;
    // Keep the original leading/trailing whitespace so inline spacing is unchanged.
    const lead = node.nodeValue.match(/^\s*/)[0];
    const trail = node.nodeValue.match(/\s*$/)[0];
    node.nodeValue = lead + repeat(node.nodeValue) + trail;
    changed++;
}
for (const el of document.querySelectorAll('input[placeholder], textarea[placeholder]')) {
    if (!visible(el) || !el.getAttribute('placeholder').trim()) continue;
    el.setAttribute('placeholder', repeat(el.getAttribute('placeholder')));
    changed++;
}
return changed;
}
