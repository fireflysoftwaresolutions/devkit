// devkit's in-page visual checks. The capture driver runs them on the page state it captured, after the screenshot,
// in an isolated world of the page's top frame:
//
//   const {runChecks} = require("./checks.js");
//   const signals = await <call runChecks in the world>(viewportWidth, {spacing, mask, focus: false});
//   … axe, then the detector …
//   const focus = await <call runChecks in the world>(viewportWidth, {mask, focus: "only"});
//
// runChecks is self-contained (its source is sent alone) and writes nothing to the page: no DOM writes, and no scroll
// that lasts (tap-target scrolls to a small control to hit-test it, and back before the page can react).
// The one check that has to act, focus-visible, moves the focus through the first 30 tab stops and then gives the
// focus back to the element that had it, finishes the transitions its focus started, and puts the scroll back. A page
// can still change itself when a control gets the focus (a menu that opens on focus), so the capture driver runs that
// walk last, alone, after axe and the detector have read the page as captured.
//
// `spacing` is the project's spacing scale for off-scale-spacing: a list of px values (from DESIGN.md's tokens), or
// "page" for the five values the page uses most. Without it, off-scale-spacing does not run. `mask` is the request's
// own mask selectors, a list of CSS selectors; the capture's mask rules (capture.cjs's MASK_RULES) are always masked.
// No check looks at a masked element or at anything inside one, so no signal carries its box, selector, or text.
// `deliverable` is true for a file checked before it is handed over (dev visual check <file>), which adds the checks
// of fileChecks(). `focus` is false for every check but focus-visible, "only" for focus-visible alone; without it
// every check runs, focus-visible last.
//
// Each signal is {check, pass, rule[], anchor: {region, selector}, measured, threshold}, with `other` (the second
// element of an overlap, the sibling an overflow crosses, what covers a control, the sibling a near miss almost
// meets), `advice: true` for the phone-size advice, and `text` (the full text of a truncation, at most 120
// characters). A region is [x, y, width, height] in page CSS px. A signal carries no name and no other page text:
// the capture driver takes the anchor's name from the redacted description and redacts `text` before any write.
// a CSS selector that matches the element alone, in devkit's order as capture.cjs writes it: its test id, its id,
// or a path of nth-of-type steps from the nearest ancestor with a unique id (from html when none has one)
function selectorOf(el) {
  const unique = sel => { try { return document.querySelectorAll(sel).length === 1; } catch { return false; } };
  const testid = el.getAttribute("data-testid");
  if (testid !== null && unique(`[data-testid="${CSS.escape(testid)}"]`)) return `[data-testid="${CSS.escape(testid)}"]`;
  if (el.id && unique(`#${CSS.escape(el.id)}`)) return `#${CSS.escape(el.id)}`;
  const steps = [];
  for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
    if (node !== el && node.id && unique(`#${CSS.escape(node.id)}`)) {
      steps.unshift(`#${CSS.escape(node.id)}`);
      break;
    }
    const tag = node.localName;
    const same = node.parentElement ? Array.from(node.parentElement.children).filter(c => c.localName === tag) : [node];
    steps.unshift(same.length > 1 ? `${CSS.escape(tag)}:nth-of-type(${same.indexOf(node) + 1})` : CSS.escape(tag));
  }
  return steps.join(" > ");
}

// What every check uses: the geometry, the selector and the signal it writes, what is masked, and what of the page is
// looked at
function pageTools(opts) {
  const CONTROLS = "a[href], button, input:not([type=hidden]), select, textarea, summary, [role=button], " +
    "[role=link], [role=checkbox], [role=radio], [role=switch], [role=tab], [role=menuitem], [role=option], " +
    "[role=slider], [role=spinbutton], [role=combobox], [role=textbox], [contenteditable=''], [contenteditable=true]";
  const signals = [];
  const styles = new Map();
  const style = el => {
    if (!styles.has(el)) styles.set(el, getComputedStyle(el));
    return styles.get(el);
  };

  // geometry: boxes are {left, top, right, bottom} in page CSS px; regions are rounded [x, y, width, height]
  const page = r => ({left: r.left + scrollX, top: r.top + scrollY, right: r.right + scrollX, bottom: r.bottom + scrollY});
  const region = b => [b.left, b.top, b.right - b.left, b.bottom - b.top].map(Math.round);
  const cross = (a, b) => [Math.min(a.right, b.right) - Math.max(a.left, b.left),
                           Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top)];
  const inside = (a, b) => a.left >= b.left - 1 && a.top >= b.top - 1 && a.right <= b.right + 1 && a.bottom <= b.bottom + 1;

  // an anchor is the element's own border box, as the capture's description stores it
  const anchor = el => ({region: region(page(el.getBoundingClientRect())), selector: selectorOf(el)});
  const signal = (check, pass, rule, el, measured, threshold, extra) =>
    signals.push({check, pass, rule, anchor: anchor(el), measured, threshold, ...extra});

  // what the capture masks: the same rules as capture.cjs's MASK_RULES, and the request's own selectors (the capture
  // driver refuses a selector that is not valid CSS before the checks run, so one that does not parse is left out)
  const MASK_RULES = ['input[type=password i]', '[autocomplete~="current-password" i]', '[autocomplete~="new-password" i]',
    '[autocomplete~="one-time-code" i]', '[autocomplete^="cc-" i]', '[autocomplete*=" cc-" i]', '[data-visual-mask]'];
  const parses = sel => { try { document.querySelector(sel); return true; } catch { return false; } };
  const maskSelector = [...MASK_RULES, ...(Array.isArray(opts.mask) ? opts.mask : [])]
    .filter(sel => typeof sel === "string" && sel.trim() && parses(sel)).join(", ");
  const masked = el => !!el.closest(maskSelector);

  // what the checks look at: rendered elements outside aria-hidden decorations and outside masked elements
  const all = Array.from(document.body ? document.body.querySelectorAll("*") : []);
  const shown = el => el.checkVisibility({opacityProperty: true, visibilityProperty: true}) &&
    el.getClientRects().length > 0;
  const decoration = el => !!el.closest("[aria-hidden=true]");
  // visually hidden: text a screen reader reads that the page clips to nothing, as the screen-reader-only patterns
  // do (clip-path inset(50%), clip rect(0 0 0 0), a box of 1 px or less that clips its overflow). It covers nothing a
  // user sees, so it overlaps nothing.
  const px = (v, size) => v.endsWith("%") ? parseFloat(v) / 100 * size : parseFloat(v);
  const insetCloses = (value, w, h) => {
    const m = /^inset\(([^)]*?)(?:\s+round\b[^)]*)?\)$/.exec(value);
    if (!m) return false;
    const [t, r = t, b = t, l = r] = m[1].trim().split(/\s+/);  // top, right, bottom, left, as the shorthand expands
    return px(t, h) + px(b, h) >= h || px(l, w) + px(r, w) >= w;
  };
  const rectCloses = (value, w, h) => {
    const m = /^rect\(([^)]*)\)$/.exec(value);
    if (!m) return false;
    const [t, r, b, l] = m[1].split(/\s*,\s*|\s+/).map((v, i) => v === "auto" ? [0, w, h, 0][i] : parseFloat(v));
    return r - l <= 0 || b - t <= 0;
  };
  const clipped = new Map();
  const clippedAway = el => {
    if (!el || el === document.documentElement) return false;
    if (clipped.has(el)) return clipped.get(el);
    const cs = style(el), r = el.getBoundingClientRect();
    const away = insetCloses(cs.clipPath, r.width, r.height) ||
      (cs.position === "absolute" || cs.position === "fixed") && rectCloses(cs.clip, r.width, r.height) ||
      cs.overflowX !== "visible" && cs.overflowY !== "visible" && Math.min(r.width, r.height) <= 1 ||
      clippedAway(el.parentElement);
    clipped.set(el, away);
    return away;
  };
  // the elements that clip what `el` shows, itself first when `own`: each with an overflow that is not visible, but
  // those an absolutely positioned element is placed past
  const clipping = (el, own) => {
    const out = [];
    let free = false;
    for (let node = el; node && node !== document.body && node !== document.documentElement; node = node.parentElement) {
      const cs = style(node);
      if (!(free && cs.position === "static")) {
        if ((node !== el || own) && (cs.overflowX !== "visible" || cs.overflowY !== "visible")) out.push(node);
        free = cs.position === "absolute";
      }
    }
    return out;
  };
  const fixed = el => {
    for (let node = el; node && node.nodeType === 1; node = node.parentElement) {
      if (style(node).position === "fixed") return true;
    }
    return false;
  };
  const isControl = el => el.matches(CONTROLS);
  const ownText = el => Array.from(el.childNodes).filter(n => n.nodeType === 3 && n.data.trim());
  // the box of an element's own text: from its first to its last text node, so a block's empty width is left out
  const textBox = nodes => {
    const range = document.createRange();
    range.setStartBefore(nodes[0]);
    range.setEndAfter(nodes[nodes.length - 1]);
    const r = range.getBoundingClientRect();
    return r.width > 0 && r.height > 0 ? page(r) : null;
  };
  // the same text one line box at a time: a wrapped inline element covers its lines, not the box around them
  const lineBoxes = nodes => {
    const range = document.createRange();
    range.setStartBefore(nodes[0]);
    range.setEndAfter(nodes[nodes.length - 1]);
    return Array.from(range.getClientRects()).filter(r => r.width > 0 && r.height > 0).map(page);
  };
  const visible = all.filter(el => shown(el) && !decoration(el) && !masked(el));
  const controls = visible.filter(isControl);
  const texts = new Map(visible.map(el => [el, ownText(el)]).filter(([, nodes]) => nodes.length));
  return {signals, style, page, cross, inside, anchor, signal, masked, all, shown, decoration, clippedAway,
    clipping, fixed, isControl, ownText, textBox, lineBoxes, visible, controls, texts};
}

// overlap: two visible text or control boxes cross by more than 2 px both ways, neither holds the other, and
// neither is fixed or visually hidden; on a control it counts against target spacing (wcag:2.5.8). Text crosses
// line box by line box, so a wrapped inline element crosses nothing beside it on its first or last line
function overlaps(tools) {
  const {page, cross, inside, anchor, signal, all, clippedAway, clipping, fixed, isControl, textBox, lineBoxes,
    controls, texts} = tools;
  // what a scroll box or a clipping box around it leaves of a box: a row scrolled out of its list covers nothing
  const left = (el, b) => {
    let out = b;
    for (const node of clipping(el)) {
      const r = page(node.getBoundingClientRect());
      out = {left: Math.max(out.left, r.left), top: Math.max(out.top, r.top), right: Math.min(out.right, r.right),
             bottom: Math.min(out.bottom, r.bottom)};
    }
    return out.right > out.left && out.bottom > out.top ? out : null;
  };
  const boxes = [];
  for (const el of new Set([...controls, ...texts.keys()])) {
    if (fixed(el) || clippedAway(el)) continue;
    const control = isControl(el);
    const whole = control ? page(el.getBoundingClientRect()) : textBox(texts.get(el));
    const box = whole && left(el, whole);
    if (box) boxes.push({el, box, control, lines: control ? [box] : lineBoxes(texts.get(el)).map(l => left(el, l)).filter(Boolean)});
  }
  boxes.sort((a, b) => a.box.top - b.box.top);
  const order = new Map(all.map((el, i) => [el, i]));
  for (let i = 0; i < boxes.length; i++) {
    for (let j = i + 1; j < boxes.length && boxes[j].box.top < boxes[i].box.bottom; j++) {
      let [a, b] = [boxes[i], boxes[j]];
      if (a.el.contains(b.el) || b.el.contains(a.el) || inside(a.box, b.box) || inside(b.box, a.box)) continue;
      let [w, h] = [0, 0]; // the largest crossing of a line of one with a line of the other
      for (const one of a.lines) {
        for (const other of b.lines) {
          const [cw, ch] = cross(one, other);
          if (cw > 2 && ch > 2 && cw * ch > w * h) [w, h] = [cw, ch];
        }
      }
      if (!w) continue;
      if (b.control && !a.control || b.control === a.control && order.get(b.el) < order.get(a.el)) [a, b] = [b, a];
      signal("overlap", "layout", [a.control ? "wcag:2.5.8" : "nielsen:8"], a.el,
             `${Math.round(w)}×${Math.round(h)} px intersection`, "2 px", {other: anchor(b.el)});
    }
  }
}

// tap-target, advice at phone widths: a control under 44×44 CSS px; a link inside a sentence is exempt, and a
// control that has a label counts with the label's box. What counts is the area that takes the tap, which can be
// larger than the control's own box (a ::after stretched over its card, a padded overlay), so a small control is
// hit-tested around its center: it passes when a 44×44 square there is all its own. Hit testing reaches the
// window only, so the page scrolls to the control and back within one task: nothing is painted and no scroll event
// of a new place is sent
function tapTargets(tools) {
  const {style, signal, controls} = tools;
  const hitArea = el => {
    const at = [scrollX, scrollY];
    const go = (x, y) => scrollTo({left: x, top: y, behavior: "instant"});
    let r = el.getBoundingClientRect();
    if (r.top + r.height / 2 < 48 || r.top + r.height / 2 > innerHeight - 48) {
      go(at[0], at[1] + r.top + r.height / 2 - innerHeight / 2);
      r = el.getBoundingClientRect();
    }
    try {
      const x = r.left + r.width / 2, y = r.top + r.height / 2;
      const mine = (px, py) => {
        const hit = document.elementFromPoint(px, py);
        return !!hit && (el === hit || el.contains(hit) || Array.from(el.labels || []).some(l => l.contains(hit)));
      };
      if (!mine(x, y)) return null;
      const reach = (dx, dy) => { // px from the center to the edge of what is hit, 44 at most, to a sixteenth
        let near = 0, far = 1;
        while (far <= 44 && mine(x + dx * far, y + dy * far)) near = far++;
        if (near === 44) return 44;
        for (let i = 0; i < 4; i++) {
          const mid = (near + far) / 2;
          if (mine(x + dx * mid, y + dy * mid)) near = mid; else far = mid;
        }
        return far;
      };
      const [left, right, up, down] = [reach(-1, 0), reach(1, 0), reach(0, -1), reach(0, 1)];
      if (left + right < 43.99 || up + down < 43.99) return [left + right, up + down].map(Math.round);
      const x0 = Math.max(x - left, Math.min(x - 22, x + right - 44)), y0 = Math.max(y - up, Math.min(y - 22, y + down - 44));
      const whole = [0.5, 11, 22, 33, 43.5].every(i => [0.5, 11, 22, 33, 43.5].every(j => mine(x0 + i, y0 + j)));
      return whole ? "whole" : null;
    } finally {
      if (scrollX !== at[0] || scrollY !== at[1]) go(...at);
    }
  };
  for (const el of controls) {
    const inSentence = el.localName === "a" && style(el).display === "inline" &&
      Array.from(el.parentElement.childNodes).some(n => n !== el && n.nodeType === 3 && n.data.trim());
    const boxes = [el, ...Array.from(el.labels || [])].map(e => e.getBoundingClientRect());
    if (inSentence || boxes.some(r => r.width >= 43.99 && r.height >= 43.99)) continue;
    const own = [Math.round(boxes[0].width), Math.round(boxes[0].height)], area = hitArea(el);
    if (area === "whole") continue;
    const larger = area && (area[0] > own[0] + 1 || area[1] > own[1] + 1);
    signal("tap-target", "accessibility", ["platform:touch-target-44"], el,
           `${own.join("×")} px` + (larger ? `, ${area.join("×")} px takes the tap` : ""),
           "44×44 px", {advice: true});
  }
}

// near-miss alignment: sibling blocks (in normal flow, not floated) whose start edges differ by 1-3 px, or, when
// both reach the parent's content end (full-width blocks), whose end edges do; the ragged end of blocks sized to
// their content and the edges of blocks centered on one another are left alone. Of two near edges, the one fewer
// siblings share is the one that is off (on a tie, the later one), and the signal names the nearest sibling on
// the shared edge
function blockAlignment(tools) {
  const {style, page, anchor, signal, visible} = tools;
  const BLOCKS = new Set(["block", "flex", "grid", "table", "list-item", "flow-root"]);
  const inFlow = el => {
    const cs = style(el);
    return el.namespaceURI !== "http://www.w3.org/2000/svg" && BLOCKS.has(cs.display) &&
      cs.position !== "absolute" && cs.position !== "fixed" && cs.float === "none";
  };
  const groups = new Map();
  for (const el of visible) {
    if (!el.parentElement || !inFlow(el)) continue;
    const r = el.getBoundingClientRect();
    if (!r.width || !r.height) continue;
    if (!groups.has(el.parentElement)) groups.set(el.parentElement, []);
    groups.get(el.parentElement).push({el, box: page(r)});
  }
  for (const [parent, blocks] of groups) {
    if (blocks.length < 2) continue;
    const ps = style(parent), pb = page(parent.getBoundingClientRect());
    const rtl = ps.direction === "rtl";
    const end = rtl ? pb.left + parent.clientLeft + parseFloat(ps.paddingLeft)
      : pb.left + parent.clientLeft + parent.clientWidth - parseFloat(ps.paddingRight);
    const misses = new Map(); // block -> [[side, px, the sibling it almost meets]]
    for (const [side, start] of [["left", !rtl], ["right", rtl]]) {
      const edge = b => b.box[side];
      const sharing = start ? blocks : blocks.filter(b => Math.abs(edge(b) - end) < 3.5);
      if (sharing.length < 2) continue;
      const count = new Map(), first = new Map();
      sharing.forEach((b, i) => {
        const k = Math.round(edge(b));
        count.set(k, (count.get(k) || 0) + 1);
        if (!first.has(k)) first.set(k, i);
      });
      // a key outranks another when more blocks share it, or as many and it comes first
      const outranks = (a, b) => count.get(a) > count.get(b) || count.get(a) === count.get(b) && first.get(a) < first.get(b);
      sharing.forEach((b, i) => {
        const k = Math.round(edge(b));
        let best = null;
        sharing.forEach((o, j) => {
          const ko = Math.round(edge(o)), d = Math.abs(edge(b) - edge(o));
          if (ko === k || d < 0.5 || d >= 3.5 || !outranks(ko, k)) return;
          if (Math.abs(b.box.left + b.box.right - o.box.left - o.box.right) < 1) return; // centered on one another
          const near = Math.abs(i - j) - (j < i ? 0.5 : 0);
          if (!best || outranks(ko, best.k) || ko === best.k && near < best.near) best = {k: ko, near, o, d};
        });
        if (best) {
          if (!misses.has(b)) misses.set(b, []);
          misses.get(b).push([side, best.d, best.o]);
        }
      });
    }
    for (const b of blocks) {
      const sides = misses.get(b);
      if (!sides) continue;
      signal("near-miss-alignment", "layout", ["ds:near-miss-alignment"], b.el,
             `${sides.map(([side, d]) => `${side} edge ${Math.round(d)} px`).join(" and ")} off`,
             "aligned, or more than 3 px apart", {other: anchor(sides[0][2].el)});
    }
  }
}

// the first 30 tab stops, in the keyboard's order
function tabStops(visible) {
  const FOCUSABLE ="a[href], area[href], button, input:not([type=hidden]), select, textarea, summary, [tabindex], " +
    "[contenteditable]";
  const radioStop = el => {
    if (el.localName !== "input" || el.type !== "radio" || !el.name) return true;
    const group = Array.from(document.getElementsByName(el.name))
      .filter(r => r.localName === "input" && r.type === "radio" && r.form === el.form);
    return (group.find(r => r.checked) || group[0]) === el;
  };
  const stops = visible.filter(el => el.matches(FOCUSABLE) && el.tabIndex >= 0 && !el.matches(":disabled") &&
    !el.closest("[inert]") && !["iframe", "frame", "object", "embed"].includes(el.localName) && radioStop(el));
  return [...stops.filter(el => el.tabIndex > 0).sort((a, b) => a.tabIndex - b.tabIndex),
          ...stops.filter(el => el.tabIndex === 0)].slice(0, 30);
}

// what draws a focus ring, as one string: an outline that shows, each border side that shows, the shadow
function focusLook(el) {
  const ring = cs => {
    const outline = cs.outlineStyle === "none" ? "none"
      : `${cs.outlineStyle} ${cs.outlineWidth} ${cs.outlineColor} ${cs.outlineOffset}`;
    const borders = ["Top", "Right", "Bottom", "Left"].map(s => {
      const kind = cs[`border${s}Style`], width = cs[`border${s}Width`];
      return kind === "none" || kind === "hidden" || parseFloat(width) === 0 ? "none" : `${kind} ${width} ${cs[`border${s}Color`]}`;
    });
    return [outline, ...borders, cs.boxShadow].join(";");
  };
  const parts = [ring(getComputedStyle(el))];
  for (const pseudo of ["::before", "::after"]) {
    const cs = getComputedStyle(el, pseudo);
    parts.push(cs.content === "none" || cs.content === "normal" ? "" : ring(cs));
  }
  if (el.parentElement) parts.push(ring(getComputedStyle(el.parentElement)));
  return parts.join("/");
}

// focus-visible: each of the first 30 tab stops (positive tabindex first, then document order; one radio button
// per group; not frames, whose focus moves into another document) must show an outline, border, or shadow change
// when it has the focus, on itself, on its ::before or ::after, or on its parent (a :focus-within ring). Each stop is
// measured from rest: the focus leaves the last stop first, and the transitions its focus starts are finished, so
// the change measured is the one the page ends on. Last, the focus goes back where it was, and the scroll too
function focusVisible(tools) {
  const {signal, visible} = tools;
  const running = new Set(document.getAnimations());
  const finish = () => {
    for (const a of document.getAnimations()) {
      if (running.has(a) || !(a instanceof CSSTransition)) continue;
      try { a.finish(); } catch { /* a transition that cannot end: its value stays where it is */ }
    }
  };
  const away = () => {
    const now = document.activeElement;
    if (now && now !== document.body && now !== document.documentElement) now.blur();
  };
  const was = document.activeElement, x = scrollX, y = scrollY;
  try {
    for (const el of tabStops(visible)) {
      away();
      finish();
      const rest = focusLook(el);
      el.focus({preventScroll: true, focusVisible: true});
      if (document.activeElement !== el) continue;
      finish();
      if (focusLook(el) === rest) {
        signal("focus-visible", "accessibility", ["wcag:2.4.7"], el, "no outline, border, or shadow change on focus",
               "a visible focus indicator");
      }
    }
  } finally {
    away();
    if (was && was !== document.body && was !== document.documentElement && was.isConnected) {
      was.focus({preventScroll: true});
    }
    finish();
    if (scrollX !== x || scrollY !== y) scrollTo({left: x, top: y, behavior: "instant"});
  }
}

// how a drawn element is read: its box, whether it paints, and the distances that count
function shapeTools(tools) {
  const {page} = tools;
  const NEAR = 8, SMALL = 16, ICON = 64, REACH = 24, BARE = 12;
  const near = d => Math.abs(d) > 1.05 && Math.abs(d) < NEAR - 0.05; // a box's edge is a rounded number
  const px1 = n => `${+n.toFixed(1)} px`;
  const isSvg = el => el instanceof SVGElement && el.localName !== "svg";
  const clear = c => c === "none" || c === "transparent" || /^rgba\(.*,\s*0\)$|\/\s*0\)$/.test(c); // no alpha: black is seen
  const boxOf = el => page(el.getBoundingClientRect());
  const size = b => [b.right - b.left, b.bottom - b.top];
  const center = b => [(b.left + b.right) / 2, (b.top + b.bottom) / 2];
  const holds = (b, [x, y], by = 0) => x >= b.left + by && x <= b.right - by && y >= b.top + by && y <= b.bottom - by;
  const strokes = cs => !clear(cs.stroke) && parseFloat(cs.strokeWidth) > 0;
  const paintsShape = (el, cs) => !clear(cs.fill) && parseFloat(cs.fillOpacity) > 0 || strokes(cs);
  // an svg that holds a drawing is the sheet it is drawn on, not a box; a small one is an icon
  const isPicture = el => /^(img|video|canvas|iframe)$/.test(el.localName) ||
    el.localName === "svg" && Math.min(...size(boxOf(el))) < ICON;
  const paintsBox = (el, cs) => {
    if (isPicture(el)) return true;
    if (/^(inline|contents|none)$|^table-/.test(cs.display)) return false;
    const sides = ["Top", "Right", "Bottom", "Left"]
      .filter(s => cs[`border${s}Style`] !== "none" && parseFloat(cs[`border${s}Width`]) > 0 && !clear(cs[`border${s}Color`]));
    return !clear(cs.backgroundColor) || cs.backgroundImage !== "none" || cs.boxShadow !== "none" || sides.length > 2;
  };
  const area = b => size(b).reduce((a, n) => a * n, 1);
  return {NEAR, SMALL, ICON, REACH, BARE, near, px1, isSvg, clear, boxOf, size, center, holds, strokes,
    paintsShape, isPicture, paintsBox, area};
}

// what is drawn: the texts with their lines, the boxes, the lines, and the bits (arrowheads, dots, end caps)
function readDrawing(shape, tools) {
  const {SMALL, ICON, isSvg, clear, boxOf, size, paintsShape, paintsBox} = shape;
  const {style, masked, all, shown, clippedAway, ownText, textBox, lineBoxes} = tools;
  const inIcon = el => {
    const svg = el.closest("svg"), r = svg && svg.getBoundingClientRect();
    return !!r && el !== svg && Math.min(r.width, r.height) < ICON;
  };
  const drawn = all.filter(el => shown(el) && !masked(el) && !inIcon(el) && !clippedAway(isSvg(el) ? null : el) &&
    !el.closest("defs, marker, clipPath, mask, pattern, symbol, title, desc, style, script"));
  const texts = [], boxes = [], lines = [], bits = [];
  for (const el of drawn) {
    const cs = style(el), box = boxOf(el), [w, h] = size(box);
    const nodes = ownText(el);
    if (isSvg(el) && el.localName === "text" && el.textContent.trim()) texts.push({el, box, lines: [box], em: parseFloat(cs.fontSize)});
    else if (!isSvg(el) && nodes.length) {
      const rows = lineBoxes(nodes);
      if (rows.length) texts.push({el, box: textBox(nodes), lines: rows, em: parseFloat(cs.fontSize)});
    }
    if (isSvg(el)) {
      if (!(el instanceof SVGGeometryElement) || !paintsShape(el, cs)) continue;
      const closed = /^(rect|circle|ellipse|polygon)$/.test(el.localName) ||
        el.localName === "path" && (/z\s*$/i.test(el.getAttribute("d") || "") || !clear(cs.fill));
      if (closed && Math.min(w, h) >= SMALL) boxes.push({el, box});
      else if (Math.max(w, h) < SMALL) bits.push({el, box});
      else if (!closed) lines.push({el, box});
      else if (Math.min(w, h) < 4) bits.push({el, box});
    } else if (paintsBox(el, cs)) {
      if (Math.min(w, h) >= SMALL) boxes.push({el, box});
      else if (Math.min(w, h) <= 4 && Math.max(w, h) >= SMALL && !nodes.length) lines.push({el, box});
      else bits.push({el, box});
    }
  }
  return {texts, boxes, lines, bits};
}

// each box with the one that holds it, the texts in it, and whether it holds no other; a box no reader sees is taken out
function placeBoxes(shape, {texts, boxes, bits}, tools) {
  const {isSvg, clear, center, holds, strokes, isPicture, area} = shape;
  const {style, inside} = tools;
  // one box drawn twice (a fill and its outline) is one box
  for (let i = boxes.length - 1; i > 0; i--) {
    if (boxes.slice(0, i).some(o => Object.keys(o.box).every(k => Math.abs(o.box[k] - boxes[i].box[k]) < 0.5))) boxes.splice(i, 1);
  }
  for (const b of boxes) {
    const around = boxes.filter(o => o !== b && area(o.box) > area(b.box) && inside(b.box, o.box));
    b.holder = around.sort((x, y) => area(x.box) - area(y.box))[0] || null;
  }
  // a plain fill of the color it lies on (the ground a label clears on its line) shows no edge, so it is no box
  const fill = el => isSvg(el) ? style(el).fill : style(el).backgroundColor;
  const ground = b => !b ? null : clear(fill(b.el)) ? ground(b.holder) : fill(b.el);
  const edgeless = b => {
    const cs = style(b.el);
    const plain = isSvg(b.el) ? !strokes(cs) : cs.backgroundImage === "none" && cs.boxShadow === "none" &&
      !isPicture(b.el) && ["Top", "Right", "Bottom", "Left"].every(s => !(parseFloat(cs[`border${s}Width`]) > 0));
    return plain && !clear(fill(b.el)) && fill(b.el) === ground(b.holder);
  };
  const faint = new Set(boxes.filter(edgeless));
  for (const b of faint) boxes.splice(boxes.indexOf(b), 1);
  for (const b of boxes) while (faint.has(b.holder)) b.holder = b.holder.holder;
  for (const b of boxes) b.leaf = !boxes.some(o => o.holder === b);
  for (const b of boxes) b.texts = texts.filter(t => holds(b.box, center(t.box)));
  // the texts whose innermost box it is, which its size may follow (a badge on its corner is another box)
  for (const b of boxes) {
    b.own = b.texts.filter(t => ![...boxes, ...bits].some(o => o !== b && area(o.box) < area(b.box) && holds(o.box, center(t.box))));
  }
}

// The checks of a file about to be handed over (`dev visual check <file>`, `deliverable`): text that is cut off or
// runs out of its box, boxes of a row or column that almost line up or almost match in size, lines that stop short
// of the box they point at, and slides this state does not show. They measure what is drawn, HTML and SVG alike,
// decorations included, since an arrow is one. "Almost" is more than 1 px and less than 8: under that a reader sees
// no difference, over it the difference reads as meant.
// drawnParts reads what is drawn and what the checks below share; fileChecks runs them, in order
function drawnParts(tools) {
  const shape = shapeTools(tools), drawing = readDrawing(shape, tools);
  placeBoxes(shape, drawing, tools);
  const {isSvg, boxOf, size} = shape;
  const {style, anchor, signal, masked, clipping} = tools;
  const said = b => b.texts.length ? b.texts[0].el.textContent.replace(/\s+/g, " ").trim().slice(0, 60) : undefined;
  const report = (check, el, measured, threshold, text, other) =>
    signal(check, "layout", [`ds:${check}`], el, measured, threshold,
           {...(text ? {text} : {}), ...(other && !masked(other) ? {other: anchor(other)} : {})});

  // a line's box is taller than its letters, so its top and bottom are drawn in by 0.15 em; what is past a box, or
  // outside it whole; and the boxes that clip an element, the window among them when the page does not scroll
  const inked = (line, em) => ({...line, top: line.top + 0.15 * em, bottom: line.bottom - 0.15 * em});
  const past = (l, b) => Math.max(b.left - l.left, l.right - b.right, b.top - l.top, l.bottom - b.bottom);
  const outside = (l, b) => l.right <= b.left || l.left >= b.right || l.bottom <= b.top || l.top >= b.bottom;
  const windowBox = () => {
    const cuts = [document.documentElement, document.body].some(el => el && /hidden|clip/.test(style(el).overflowY));
    return cuts ? {left: scrollX, top: scrollY, right: scrollX + innerWidth, bottom: scrollY + innerHeight} : null;
  };
  const clippers = el => {
    const out = [];
    for (const node of clipping(el, true)) {
      const cs = style(node), b = boxOf(node);
      if (/auto|scroll/.test(cs.overflowX + cs.overflowY)) return out; // the reader can scroll to it
      if (isSvg(node) || !/hidden|clip/.test(cs.overflowX + cs.overflowY)) continue;
      if (cs.textOverflow === "ellipsis" || cs.getPropertyValue("-webkit-line-clamp") !== "none") continue; // truncation's
      if (Math.min(...size(b)) > 1) out.push({el: node, box: b});
    }
    const view = windowBox();
    return view ? [...out, {el: null, box: view}] : out;
  };
  return {...shape, ...drawing, said, report, inked, past, outside, clippers};
}

// clipped-text: text a box, the slide, or the drawing's edge cuts, or that runs out of the box it is written in
function clippedText(parts, tools) {
  const {px1, isSvg, boxOf, size, center, holds, texts, area, report, inked, past, outside, clippers, boxes} = parts;
  const {style} = tools;
  const seenIn = (el, b) => texts.some(t => el.contains(t.el) && t.lines.some(l => !outside(inked(l, t.em), b)));
  for (const t of texts) {
    const ink = t.lines.map(l => inked(l, t.em));
    let worst = null;
    const note = (n, how, by) => { if (n > 1 && (!worst || n > worst.n)) worst = {n, how, by}; };
    for (const c of clippers(t.el)) {
      for (const l of ink) {
        if (!outside(l, c.box)) note(past(l, c.box), "is cut off", c.el);
        // a line lost whole: below or above what shows of the same text; one moved sideways out of a track is not shown
        else if (l.right > c.box.left && l.left < c.box.right && seenIn(t.el.parentElement, c.box)) {
          note(l.bottom - l.top, "is cut off", c.el);
        }
      }
    }
    if (!isSvg(t.el)) {
      for (const l of ink) if (l.left < -1 && l.right > 0) note(-l.left, "is cut off", null);
      // the box it is written in: the nearest ancestor that paints one, unless something in between is placed freely
      for (let node = t.el; node && node !== document.body; node = node.parentElement) {
        const cs = style(node);
        if (/auto|scroll|hidden|clip/.test(cs.overflowX + cs.overflowY)) break;
        if (boxes.some(b => b.el === node)) {
          for (const l of ink) note(past(l, boxOf(node)), "runs out of its box", node);
          break;
        }
        if (/absolute|fixed/.test(cs.position)) break;
      }
    } else {
      const h = size(ink[0])[1];
      const own = boxes.filter(b => isSvg(b.el) && holds(b.box, center(ink[0])) &&
        size(b.box)[1] >= 0.6 * h).sort((a, b) => area(a.box) - area(b.box))[0];
      if (own) note(past(ink[0], own.box), "runs out of its box", own.el);
    }
    if (worst) report("clipped-text", t.el, `${px1(worst.n)} of it ${worst.how}`, "1 px",
                      t.el.textContent.replace(/\s+/g, " ").trim().slice(0, 120), worst.by && worst.by !== t.el ? worst.by : null);
  }
}

// near-miss-alignment and near-miss-size, between neighbors of a row or a column: of the boxes that hold no other
// box, wherever they are, since a reader lines up the box in a band with the one beside the band; and of the
// boxes that do, inside one holder
function nearMisses(parts) {
  const {NEAR, near, px1, size, center, said, report, boxes} = parts;
  const across = {row: ["left", "right", "top", "bottom", 1], column: ["top", "bottom", "left", "right", 0]};
  const groups = new Map();
  for (const b of boxes) {
    const key = b.leaf ? "leaves" : b.holder;
    groups.set(key, [...(groups.get(key) || []), b]);
  }
  // a box as large as its text needs: its size says nothing about its neighbor's
  const hugs = (a, b, dim) => {
    if (!a.own.length || !b.own.length) return false;
    const [ta, tb] = [a, b].map(x => Math.max(...x.own.map(t => (dim ? t.box.bottom : t.box.right))) -
      Math.min(...x.own.map(t => (dim ? t.box.top : t.box.left))));
    const slack = Math.abs((size(a.box)[dim] - ta) - (size(b.box)[dim] - tb));
    return Math.abs(ta - tb) > 1 && slack <= 2 + 0.06 * Math.max(ta, tb);
  };
  // boxes of one kind: about as high in a row, or as wide in a column, and not out of all proportion the other way
  const alike = (a, b, dim) => a.el.localName === b.el.localName && [0, 1].every(i =>
    Math.min(size(a.box)[i], size(b.box)[i]) >= (i === dim ? 0.75 : 0.25) * Math.max(size(a.box)[i], size(b.box)[i]));
  const misses = {align: [], size: []};
  for (const group of groups.values()) {
    for (const [axis, [start, end, one, two, dim]] of Object.entries(across)) {
      for (const a of group) {
        const beside = group.filter(b => b !== a && b.box[start] >= a.box[end] - 1 &&
          Math.min(a.box[two], b.box[two]) - Math.max(a.box[one], b.box[one]) >= 0.5 * Math.min(size(a.box)[dim], size(b.box)[dim]));
        const b = beside.sort((x, y) => x.box[start] - y.box[start])[0];
        if (!b || !alike(a, b, dim)) continue;
        const offs = [b.box[one] - a.box[one], b.box[two] - a.box[two], center(b.box)[dim] - center(a.box)[dim]];
        const off = Math.min(...offs.map(Math.abs));
        if (near(off)) misses.align.push({a, b, axis, off, dim, group});
        [0, 1].forEach(d => {
          const diff = size(b.box)[d] - size(a.box)[d];
          if (near(diff) && Math.abs(size(b.box)[1 - d] - size(a.box)[1 - d]) < NEAR && !hugs(a, b, d)) {
            misses.size.push({a, b, axis, off: Math.abs(diff), dim: d, group});
          }
        });
      }
    }
  }
  // of two boxes, the one fewer of the group agree with is the one that is off (on a tie, the later one)
  const flag = (list, check, agree, say) => {
    const done = new Set();
    for (const m of list) {
      const count = x => m.group.filter(o => o !== x && agree(x, o, m)).length;
      const [bad, good] = count(m.a) < count(m.b) ? [m.a, m.b] : [m.b, m.a];
      if (done.has(bad)) continue;
      done.add(bad);
      report(check, bad.el, say(m), check === "near-miss-size" ? "the same size, or 8 px apart" : "aligned, or 8 px apart",
             said(bad), good.el);
    }
  };
  flag(misses.align, "near-miss-alignment", (x, o, m) => {
    const [one, two] = across[m.axis].slice(2);
    return Math.min(Math.abs(x.box[one] - o.box[one]), Math.abs(x.box[two] - o.box[two]),
                    Math.abs(center(x.box)[m.dim] - center(o.box)[m.dim])) <= 1;
  }, m => `${px1(m.off)} off its ${m.axis}`);
  flag(misses.size, "near-miss-size", (x, o, m) => Math.abs(size(x.box)[m.dim] - size(o.box)[m.dim]) <= 1,
       m => `${px1(m.off)} ${m.dim ? "of height" : "of width"} apart from the next box of its ${m.axis}`);
}

// how far a marker's tip reaches past the end of its line
function markerTip(el, side, scale, style) {
  const id = /url\("?#([^")]+)"?\)/.exec(style(el)[side] || "");
  const m = id && document.getElementById(id[1]);
  if (!m || m.localName !== "marker") return 0;
  const shapes = Array.from(m.querySelectorAll("*")).filter(s => s.getBBox).map(s => s.getBBox());
  if (!shapes.length) return 0;
  const view = m.viewBox.baseVal, unit = m.markerUnits.baseVal === 2 ? parseFloat(style(el).strokeWidth) : 1;
  const k = unit * scale * (view && view.width ? m.markerWidth.baseVal.value / view.width : 1);
  const back = side === "markerStart" && m.getAttribute("orient") !== "auto-start-reverse";
  const ahead = back ? m.refX.baseVal.value - Math.min(...shapes.map(s => s.x))
    : Math.max(...shapes.map(s => s.x + s.width)) - m.refX.baseVal.value;
  return Math.max(0, ahead * k);
}

// both ends of a line: [x, y, its direction there (dx, dy), the marker's reach, how far to look for a box]
function lineEnds({el, box}, parts, {style}) {
  const {NEAR, REACH, isSvg, size, center} = parts;
  if (!isSvg(el)) {
    const [w, h] = size(box), [x, y] = center(box);
    return w > h ? [[box.left, y, -1, 0, 0, NEAR], [box.right, y, 1, 0, 0, NEAR]]
      : [[x, box.top, 0, -1, 0, NEAR], [x, box.bottom, 0, 1, 0, NEAR]];
  }
  const m = el.getScreenCTM(), long = el.getTotalLength();
  if (!m || !(long > 0)) return [];
  const at = n => { const p = el.getPointAtLength(n).matrixTransform(m); return [p.x + scrollX, p.y + scrollY]; };
  const step = Math.min(2, long / 4), scale = Math.hypot(m.a, m.b);
  return [[0, step, "markerStart"], [long, long - step, "markerEnd"]].map(([n, from, side]) => {
    const [x, y] = at(n), [bx, by] = at(from), d = Math.hypot(x - bx, y - by) || 1;
    return [x, y, (x - bx) / d, (y - by) / d, markerTip(el, side, scale, style), REACH];
  });
}

// short-connector: from each end of a line, straight on, the first thing drawn within 24 px of an arrowhead, or 12
// of a bare end, is the box it points at. The arrowhead, a marker or a small shape at its end, is part of the line
function shortConnectors(parts, tools) {
  const {px1, holds, strokes, texts, said, report, inked, boxes, lines, bits, BARE} = parts;
  const {style} = tools;
  const local = (el, x, y) => {
    const m = el.getScreenCTM();
    return m && new DOMPoint(x - scrollX, y - scrollY).matrixTransform(m.inverse());
  };
  const onShape = (item, x, y, stroke) => {
    const b = item.box;
    if (x < b.left - 1 || x > b.right + 1 || y < b.top - 1 || y > b.bottom + 1) return false;
    if (!(item.el instanceof SVGGeometryElement)) return holds(b, [x, y]);
    const p = local(item.el, x, y);
    return !!p && (!stroke && item.el.isPointInFill(p) || strokes(style(item.el)) && item.el.isPointInStroke(p));
  };
  for (const line of lines) {
    const both = lineEnds(line, parts, tools);
    both.forEach(([x, y, dx, dy, tip, reach], i) => {
      const far = both[1 - i];
      const around = boxes.filter(b => holds(b.box, [x, y]));
      // it ends on an edge, or inside the box it leads into
      if (around.some(b => !holds(b.box, [x, y], 1.5) || b.leaf && !holds(b.box, far))) return;
      const targets = boxes.filter(b => !around.includes(b));
      let gap = 0, headed = tip > 0;
      for (let n = 0; gap <= (headed ? reach : Math.min(reach, BARE)) && n < reach + 40; n += 0.5) {
        const [px, py] = [x + dx * n, y + dy * n];
        const target = targets.find(b => onShape(b, px, py));
        if (target) {
          if (gap > 1.5) report("short-connector", line.el, `${px1(gap)} short of the box it points at`, "1 px", said(target), target.el);
          return;
        }
        if (n < tip) continue;
        if (bits.some(b => onShape(b, px, py))) {
          headed = true;
          continue;
        }
        if (n > 2 && (texts.some(t => t.lines.some(l => holds(inked(l, t.em), [px, py]))) ||
                      lines.some(l => l !== line && onShape(l, px, py, true)))) return;
        gap += 0.5;
      }
    });
  }
}

// not-shown: slides (or panels) beside the one that shows, hidden or moved out of the window, so nothing here
// looked at them
function notShown(parts, tools) {
  const {isSvg, boxOf, report, outside, clippers} = parts;
  const {all, shown} = tools;
  const cutsOff = el => clippers(el.parentElement || el).some(c => outside(boxOf(el), c.box));
  const showing = el => shown(el) && !cutsOff(el);
  for (const parent of new Set(all.filter(el => !isSvg(el) && !shown(el) || !isSvg(el) && cutsOff(el)).map(el => el.parentElement))) {
    if (!parent || !showing(parent) && parent !== document.body) continue;
    const kin = Array.from(parent.children).filter(el => !isSvg(el) && !/^(script|style|template|link)$/.test(el.localName) &&
      (el.textContent.trim() || el.querySelector("img, svg, canvas, video")));
    const now = kin.find(showing);
    const like = now && kin.filter(el => el.localName === now.localName && (/^(section|article)$/.test(el.localName) ||
      Array.from(el.classList).some(c => now.classList.contains(c))));
    const hidden = like ? like.filter(el => !showing(el)) : [];
    if (hidden.length) report("not-shown", hidden[0], `${hidden.length} of ${like.length}`, "0", undefined, now);
  }
}

function fileChecks(tools) {
  const parts = drawnParts(tools);
  clippedText(parts, tools);
  nearMisses(parts);
  shortConnectors(parts, tools);
  notShown(parts, tools);
}

// page-overflow: the document is wider than the viewport; the anchor is the outermost element that reaches
// furthest past its right edge, or html when none does (a wide margin)
function pageOverflow(vw, tools) {
  const {style, signal, fixed, visible} = tools;
  const pageWidth = document.documentElement.scrollWidth;
  if (pageWidth <= vw) return;
  const right = el => el.getBoundingClientRect().right + scrollX;
  const clipped = el => {
    for (let node = el.parentElement; node && node !== document.body; node = node.parentElement) {
      if (style(node).overflowX !== "visible") return true;
    }
    return false;
  };
  let widest = null, reach = vw + 0.5;
  for (const el of [document.body, ...visible]) {
    if (!el || right(el) <= reach || fixed(el) || clipped(el)) continue;
    if (el.parentElement && el.parentElement !== document.documentElement && right(el.parentElement) > vw + 0.5) continue;
    widest = el;
    reach = right(el);
  }
  signal("page-overflow", "responsive", ["wcag:1.4.10"], widest || document.documentElement, `${pageWidth} px`, `${vw} px`);
}

// element-overflow: content spills more than 1 px out of a box with overflow: visible and over a sibling
function elementOverflow(tools) {
  const {style, page, cross, anchor, signal, visible} = tools;
  const seen = new Set(visible);
  for (const el of visible) {
    const cs = style(el);
    if (el.namespaceURI === "http://www.w3.org/2000/svg") continue; // a shape has no overflow: its scroll size is its frame's
    if (cs.overflowX !== "visible" || cs.overflowY !== "visible" || !el.clientWidth || !el.clientHeight) continue;
    const spillX = el.scrollWidth - el.clientWidth, spillY = el.scrollHeight - el.clientHeight;
    if (spillX <= 1 && spillY <= 1) continue;
    const own = page(el.getBoundingClientRect());
    const left = own.left + el.clientLeft, top = own.top + el.clientTop;
    const spill = {left, top, right: left + el.scrollWidth, bottom: top + el.scrollHeight};
    const crossed = Array.from(el.parentElement.children).find(sib => {
      if (sib === el || !seen.has(sib)) return false;
      const box = page(sib.getBoundingClientRect());
      const [w, h] = cross(spill, box);
      return w > 1 && h > 1;
    });
    if (crossed) {
      signal("element-overflow", "layout", ["nielsen:8"], el, `${Math.max(spillX, spillY)} px past the box`, "1 px",
             {other: anchor(crossed)});
    }
  }
}

// truncation: text cut by an ellipsis or a line clamp, with its full text cut at 120 characters; form controls are
// left out, since their text is a value that never leaves the page
function truncations(tools) {
  const {style, signal, visible} = tools;
  for (const el of visible) {
    if (el.matches("input, textarea, select, [contenteditable]")) continue;
    const cs = style(el);
    const clamp = [cs.getPropertyValue("-webkit-line-clamp"), cs.getPropertyValue("line-clamp")].some(v => v && v !== "none");
    const cutX = cs.textOverflow === "ellipsis" && cs.overflowX !== "visible" && el.scrollWidth > el.clientWidth;
    const cutY = clamp && el.scrollHeight > el.clientHeight;
    const full = cutX || cutY ? Array.from(el.innerText.replace(/\s+/g, " ").trim()) : [];
    if (!full.length) continue;
    signal("truncation", "content", ["nielsen:6"], el,
           `${cutX ? el.scrollWidth - el.clientWidth : el.scrollHeight - el.clientHeight} px cut`, "0 px",
           {text: full.length > 120 ? full.slice(0, 119).join("") + "…" : full.join("")});
  }
}

// min-text-size: text under 12 px; at phone widths, body text under 16 px, as advice
function textSizes(phone, tools) {
  const {style, signal, textBox, texts} = tools;
  const BODY_TEXT = "p, li, dd, dt, td, th, blockquote";
  for (const [el, nodes] of texts) {
    if (!textBox(nodes)) continue;
    const size = parseFloat(style(el).fontSize);
    const small = size < 12, body = phone && size < 16 && !!el.closest(BODY_TEXT);
    if (small || body) {
      signal("min-text-size", "typography", ["ds:min-text-size"], el, `${+size.toFixed(1)} px`,
             small ? "12 px" : "16 px", small ? {} : {advice: true});
    }
  }
}

// layout-shift: the cumulative layout shift of the load and the steps over 0.1: the largest session window of
// shifts (each less than 1 s after the last, the window at most 5 s, none right after input), anchored on the
// element that moved the most in its largest shift
function layoutShift(tools) {
  const {signal, masked} = tools;
  if (!PerformanceObserver.supportedEntryTypes.includes("layout-shift")) return;
  const observer = new PerformanceObserver(() => {});
  observer.observe({type: "layout-shift", buffered: true});
  const shifts = observer.takeRecords().filter(e => !e.hadRecentInput);
  observer.disconnect();
  let cls = 0, worst = null, sum = 0, start = -Infinity, last = -Infinity, top = null;
  for (const e of shifts) {
    if (e.startTime - last >= 1000 || e.startTime - start >= 5000) [sum, start, top] = [0, e.startTime, null];
    sum += e.value;
    last = e.startTime;
    if (!top || e.value > top.value) top = e;
    if (sum > cls) [cls, worst] = [sum, top];
  }
  if (cls <= 0.1) return;
  const area = s => s.currentRect.width * s.currentRect.height;
  const element = s => s.node.nodeType === 1 ? s.node : s.node.parentElement;
  const moved = worst.sources.filter(s => s.node && s.node.isConnected && element(s) && !masked(element(s)))
    .sort((a, b) => area(b) - area(a))[0];
  signal("layout-shift", "states", ["nielsen:1"], moved ? element(moved) : document.documentElement,
         cls.toFixed(3), "0.1");
}

// broken-image: an image whose load ended without a picture; decode() rejecting confirms it
async function brokenImages(tools) {
  const {signal, visible} = tools;
  for (const img of visible.filter(el => el.localName === "img")) {
    if (!img.complete || img.naturalWidth > 0 || !img.getAttribute("src") && !img.getAttribute("srcset")) continue;
    try {
      await img.decode();
    } catch {
      signal("broken-image", "content", ["nielsen:9"], img, "0 px natural width", "a decoded picture");
    }
  }
}

// offscreen: a control wholly outside the page sideways, or covered by another element at its center point; the
// center is tested only inside the viewport, where hit testing reaches
function offscreen(tools) {
  const {page, anchor, signal, masked, controls} = tools;
  const pageWidth = document.documentElement.scrollWidth;
  for (const el of controls) {
    const r = el.getBoundingClientRect(), box = page(r);
    if (box.right <= 0 || box.left >= pageWidth) {
      const off = box.right <= 0 ? -box.right : box.left - pageWidth;
      signal("offscreen", "responsive", ["nielsen:7"], el, `${Math.round(off)} px outside the page`, "0 px");
      continue;
    }
    const x = r.left + r.width / 2, y = r.top + r.height / 2;
    if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) continue;
    const hit = document.elementFromPoint(x, y);
    if (!hit || hit === el || el.contains(hit) || hit.contains(el)) continue;
    if (Array.from(el.labels || []).some(label => label.contains(hit))) continue;
    signal("offscreen", "responsive", ["nielsen:7"], el, "covered at its center", "uncovered",
           masked(hit) ? {} : {other: anchor(hit)});
  }
}

// off-scale spacing: a margin, padding, or gap whose length is not on the project's scale. The values are the
// computed ones (CSS Typed OM), so an auto margin, a percentage, and a calc() are no step on any scale; a negative
// margin is measured by its size. The scale is the one given (DESIGN.md's tokens), or the five values the page uses
// most; lengths are compared to the half pixel
function spacingScale(spacing, tools) {
  const {signal, visible} = tools;
  const SPACING = ["margin-top", "margin-right", "margin-bottom", "margin-left", "padding-top", "padding-right",
                   "padding-bottom", "padding-left", "row-gap", "column-gap"];
  const step = v => Math.round(Math.abs(v) * 2) / 2;
  const used = [], uses = new Map();
  for (const el of visible) {
    const computed = el.computedStyleMap();
    const lengths = [];
    for (const prop of SPACING) {
      const v = computed.get(prop);
      if (!(v instanceof CSSUnitValue) || v.unit !== "px" || v.value === 0) continue;
      lengths.push([prop, v.value]);
      uses.set(step(v.value), (uses.get(step(v.value)) || 0) + 1);
    }
    if (lengths.length) used.push([el, lengths]);
  }
  const scale = (Array.isArray(spacing)
    ? spacing.map(Number).filter(v => Number.isFinite(v) && v !== 0).map(step)
    : Array.from(uses).sort((a, b) => b[1] - a[1] || a[0] - b[0]).slice(0, 5).map(([v]) => v)).sort((a, b) => a - b);
  if (!scale.length) return;
  const on = new Set(scale);
  for (const [el, lengths] of used) {
    const off = lengths.filter(([, v]) => !on.has(step(v)));
    if (!off.length) continue;
    signal("off-scale-spacing", "spacing", ["ds:off-scale-spacing"], el,
           off.map(([prop, v]) => `${prop} ${+v.toFixed(1)} px`).join(", "), `on the scale: ${scale.join(", ")} px`);
  }
}

// The checks, in the order their signals are given
async function runChecks(viewportWidth, options) {
  const vw = Number(viewportWidth) || window.innerWidth;
  const phone = vw < 768;
  const opts = options && typeof options === "object" ? options : {};
  const tools = pageTools(opts);
  if (opts.focus !== "only") {
    overlaps(tools);
    pageOverflow(vw, tools);
    elementOverflow(tools);
    truncations(tools);
    if (phone) tapTargets(tools);
    textSizes(phone, tools);
    layoutShift(tools);
    await brokenImages(tools);
    offscreen(tools);
    blockAlignment(tools);
    if (Array.isArray(opts.spacing) || opts.spacing === "page") spacingScale(opts.spacing, tools);
    if (opts.deliverable) fileChecks(tools);
  }
  if (opts.focus !== false) focusVisible(tools);
  return tools.signals;
}

// The source sent to the page: one function that holds the ones above and runs runChecks, so it stands alone there. It
// is what String(runChecks) gives, which is how a caller sends it. Each check is a function of its own because the
// security scan reads one function at a time, within a fixed time
const PARTS = [selectorOf, pageTools, overlaps, tapTargets, blockAlignment, tabStops, focusLook, focusVisible,
  shapeTools, readDrawing, placeBoxes, drawnParts, clippedText, nearMisses, markerTip, lineEnds, shortConnectors,
  notShown, fileChecks, pageOverflow, elementOverflow, truncations, textSizes, layoutShift, brokenImages,
  offscreen, spacingScale, runChecks];
const script = {
  toString: () => ["async function (viewportWidth, options) {", ...PARTS.map(String),
                   "return runChecks(viewportWidth, options);", "}"].join("\n"),
};

if (typeof module === "object" && module.exports) module.exports = {runChecks: script};
