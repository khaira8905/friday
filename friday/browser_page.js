// Evaluated fresh by friday/browser.py on each call (no global left on the page).
// ({op, ref, sel}) => result.  ops: "snapshot" | "describe" | "text" | "signals" | "requestSubmit" | "tag"
({ op, ref, sel }) => {
  const SEL = 'a[href], button, input:not([type=hidden]), select, textarea, [role=button], [role=link], ' +
              '[role=checkbox], [role=radio], [role=tab], [role=menuitem], [role=option], [contenteditable="true"], summary';
  const visible = (el) => {
    const r = el.getBoundingClientRect();
    const s = getComputedStyle(el);
    return r.width > 0 && r.height > 0 && s.visibility !== "hidden" && s.display !== "none";
  };
  let next = Number(document.documentElement.dataset.fridayNext || 1);
  const tag = (el) => {
    if (!el.dataset.fridayRef) el.dataset.fridayRef = String(next++);
    document.documentElement.dataset.fridayNext = String(next);
    return Number(el.dataset.fridayRef);
  };
  const clean = (s, n) => (s || "").replace(/\s+/g, " ").trim().slice(0, n);
  const labelOf = (el) => {
    if (el.id) {
      const l = document.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (l) return clean(l.innerText, 120);
    }
    const wrap = el.closest("label");
    if (wrap) return clean(wrap.innerText, 120);
    const al = el.getAttribute("aria-label");
    if (al) return clean(al, 120);
    const lb = el.getAttribute("aria-labelledby");
    if (lb) {
      const t = lb.split(/\s+/).map((i) => (document.getElementById(i) || {}).innerText || "").join(" ");
      if (t.trim()) return clean(t, 120);
    }
    const cell = el.closest("td, th, li, p, div");
    const prev = cell && cell.previousElementSibling;
    if (prev && prev.innerText && prev.innerText.length < 100) return clean(prev.innerText, 120);
    return "";
  };
  const info = (el) => {
    const t = el.tagName.toLowerCase();
    const type = (el.getAttribute("type") || "").toLowerCase();
    const o = {
      ref: tag(el), tag: t, type, name: el.getAttribute("name") || "", id: el.id || "",
      label: labelOf(el), placeholder: el.getAttribute("placeholder") || "",
      autocomplete: el.getAttribute("autocomplete") || "",
      text: clean(el.innerText || (t === "input" && ["submit", "button"].includes(type) ? el.value : ""), 100),
      href: t === "a" ? clean(el.href, 200) : "",
    };
    if (["input", "textarea", "select"].includes(t) && !["submit", "button", "image"].includes(type)) {
      o.value = type === "password" ? (el.value ? "••••" : "") : clean(String(el.value), 200);
    }
    if (type === "checkbox" || type === "radio") o.checked = el.checked;
    if (t === "select") o.options = [...el.options].slice(0, 50).map((x) => clean(x.text, 60));
    o.isSubmit = (t === "button" && (type === "submit" || (!type && !!el.form))) ||
                 (t === "input" && (type === "submit" || type === "image"));
    o.inForm = !!(el.form || el.closest("form"));
    return o;
  };
  const find = (r) => document.querySelector(`[data-friday-ref="${Number(r)}"]`);

  if (op === "snapshot") {
    const out = [];
    for (const el of document.querySelectorAll(SEL)) {
      if (!visible(el)) continue;
      out.push(info(el));
      if (out.length >= 250) break;
    }
    return out;
  }
  if (op === "describe") {
    const el = find(ref);
    if (!el) return null;
    const d = info(el);
    const form = el.form || el.closest("form");
    if (form) {
      d.formFields = [...form.elements]
        .filter((f) => f.type !== "hidden" && !["BUTTON", "FIELDSET"].includes(f.tagName) &&
                       !["submit", "button", "image", "reset"].includes(f.type))
        .slice(0, 50).map(info);
    }
    return d;
  }
  if (op === "text") return document.body ? document.body.innerText : "";
  if (op === "signals") {
    const inputs = [...document.querySelectorAll("input")].filter(visible);
    const otpRx = /otp|one.?time|verification.?code|auth.?code|security.?code/i;
    return {
      password: inputs.some((i) => i.type === "password"),
      otp: inputs.some((i) => (i.autocomplete || "").includes("one-time-code") ||
                              otpRx.test(`${i.name} ${i.id} ${i.placeholder} ${labelOf(i)}`)),
      captcha: !!document.querySelector('iframe[src*="recaptcha"], iframe[src*="hcaptcha"], ' +
                                        'iframe[src*="turnstile"], .g-recaptcha, .h-captcha, [data-sitekey]'),
    };
  }
  if (op === "tag") {   // recorded routines: CSS selector -> element ref
    let el = null;
    try { el = document.querySelector(sel); } catch (e) { return null; }
    return el ? tag(el) : null;
  }
  if (op === "requestSubmit") {
    const el = find(ref);
    const form = el && (el.form || el.closest("form"));
    if (!form) return false;
    form.requestSubmit();
    return true;
  }
  return null;
}
