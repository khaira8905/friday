// Injected by friday/recorder.py while the user records a routine in Friday's Chrome.
// Reports clicks and field changes to Python via window.__fridayRecord(step).
// Password / OTP fields are never reported with their value: they become "handoff" steps.
(() => {
  if (window.__fridayRecorderOn) return;
  window.__fridayRecorderOn = true;
  const esc = (s) => CSS.escape(s);
  const unique = (s) => { try { return document.querySelectorAll(s).length === 1; } catch (e) { return false; } };
  const stableId = (id) => id && !/\d{4,}|^[a-f0-9-]{16,}$/i.test(id);

  function cssPath(el) {
    if (stableId(el.id) && unique("#" + esc(el.id))) return "#" + esc(el.id);
    const tag = el.tagName.toLowerCase();
    for (const a of ["name", "aria-label", "placeholder", "title", "data-testid", "href"]) {
      const v = el.getAttribute(a);
      if (v && v.length < 120) {
        const s = `${tag}[${a}="${v.replace(/\\/g, "\\\\").replace(/"/g, '\\"')}"]`;
        if (unique(s)) return s;
      }
    }
    const parts = [];
    let e = el;
    while (e && e.nodeType === 1 && e !== document.body && e.parentElement) {
      if (stableId(e.id)) { parts.unshift("#" + esc(e.id)); break; }
      let p = e.tagName.toLowerCase();
      const same = [...e.parentElement.children].filter((c) => c.tagName === e.tagName);
      if (same.length > 1) p += `:nth-of-type(${same.indexOf(e) + 1})`;
      parts.unshift(p);
      e = e.parentElement;
    }
    return parts.join(" > ");
  }

  function labelOf(el) {
    if (el.id) {
      const l = document.querySelector(`label[for="${esc(el.id)}"]`);
      if (l) return l.innerText.trim().slice(0, 80);
    }
    const wrap = el.closest("label");
    if (wrap) return wrap.innerText.trim().slice(0, 80);
    return (el.getAttribute("aria-label") || el.getAttribute("placeholder") || el.name || "").slice(0, 80);
  }

  const secret = (el) => el.type === "password" || /one-time-code/.test(el.autocomplete || "") ||
    /otp|one.?time|verification.?code|cvv|card.?number/i.test(`${el.name} ${el.id} ${el.placeholder} ${labelOf(el)}`);
  const report = (step) => { try { window.__fridayRecord(step); } catch (e) { /* recorder stopped */ } };
  const TYPING = "input:not([type]), input[type=text], input[type=email], input[type=number], input[type=tel], " +
                 "input[type=search], input[type=url], input[type=date], input[type=password], textarea, select";
  const CLICKABLE = "a, button, input[type=submit], input[type=button], input[type=checkbox], input[type=radio], " +
                    "[role=button], [role=link], [role=tab], [role=menuitem], [role=option], summary, label";

  function reportField(el) {
    if (secret(el)) {
      report({ action: "handoff", instruction: `type your ${labelOf(el) || "password"} on ${location.hostname}` });
    } else if (el.tagName === "SELECT") {
      const opt = el.options[el.selectedIndex];
      report({ action: "select", selector: cssPath(el), value: opt ? opt.text.trim() : el.value, label: labelOf(el) });
    } else {
      report({ action: "fill", selector: cssPath(el), value: el.value, label: labelOf(el) });
    }
  }

  document.addEventListener("click", (ev) => {
    const el = ev.target.closest(CLICKABLE) || ev.target;
    if (el.matches(TYPING)) return;
    report({ action: "click", selector: cssPath(el),
             text: (el.innerText || el.value || el.getAttribute("aria-label") || "").trim().slice(0, 80) });
  }, true);

  document.addEventListener("change", (ev) => {
    if (ev.target.matches && ev.target.matches(TYPING)) reportField(ev.target);
  }, true);

  document.addEventListener("keydown", (ev) => {
    const el = ev.target;
    if (ev.key === "Enter" && el.matches && el.matches("input") && el.matches(TYPING)) {
      reportField(el);                    // value first (change fires after keydown)
      if (!secret(el)) report({ action: "press", selector: cssPath(el), key: "Enter" });
    }
  }, true);
})();
