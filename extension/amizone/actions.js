/* Friday for Amizone: the few things Friday may ask for on an Amizone page (Phase 50).
 *
 * Injected with chrome.scripting.executeScript into s.amizone.net tabs only (the host permission allows nothing else).
 * It defines window.__friday in the extension's isolated world:
 *   state()             login page? Cloudflare challenge? CAPTCHA? (Friday never tries to get past either: handoff)
 *   fillLogin(u, p)     types the username and password into the login form only; never the CAPTCHA, never "Log in"
 *   fillFeedback(forms) picks each faculty's ratings and types the comment; never presses Submit, never submits
 *   brief()             the visible text of an assignment page (read-only)
 * Nothing here clicks a submit button, calls form.submit(), uploads a file or reads cookies or storage.
 */
(() => {
  const low = (s) => String(s || "").toLowerCase();
  const RATING_WORDS = { 5: ["5", "excellent", "outstanding", "strongly agree"], 4: ["4", "very good", "agree"],
    3: ["3", "good", "neutral", "satisfactory"], 2: ["2", "average", "fair", "disagree"],
    1: ["1", "poor", "strongly disagree", "unsatisfactory"] };

  function state() {
    const title = low(document.title), body = low(document.body ? document.body.innerText : "").slice(0, 4000);
    const challenge = /just a moment|checking your browser|verify you are human|attention required/.test(title + " " + body)
      || !!document.querySelector("#challenge-form, #cf-challenge-running, .cf-turnstile, iframe[src*='challenges.cloudflare.com']");
    const captcha = !!document.querySelector(".g-recaptcha, iframe[src*='recaptcha'], [name='g-recaptcha-response'], " +
      "img[src*='captcha' i], input[name*='captcha' i], input[id*='captcha' i]");
    const login = !!document.querySelector("input[type=password]");
    return { url: location.origin + location.pathname, challenge, captcha, login };
  }

  function setValue(input, value) {
    const desc = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(input), "value");
    desc.set.call(input, value);
    input.dispatchEvent(new Event("input", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
  }

  function fillLogin(user, pass) {
    const s = state();
    if (s.challenge) return { ok: false, handoff: "challenge", error: "Amizone is showing a human check" };
    if (!s.login) return { ok: false, error: "this isn't Amizone's login page" };
    const texts = [...document.querySelectorAll("input")].filter((e) => !e.type || e.type === "text" || e.type === "email");
    const u = document.querySelector("input[name='_UserName']") ||
      texts.find((e) => /user|login|enrol|email|id/i.test(e.name + " " + e.id) && !/captcha/i.test(e.name + " " + e.id));
    const p = document.querySelector("input[name='_Password']") || document.querySelector("input[type=password]");
    if (!u || !p) return { ok: false, error: "couldn't find the username and password boxes" };
    setValue(u, String(user)); setValue(p, String(pass));
    const cap = document.querySelector("input[name*='captcha' i], input[id*='captcha' i]");
    (cap || p).focus();                                 /* the user types the CAPTCHA and presses Log in */
    return { ok: true, captcha: s.captcha || !!cap };
  }

  function container(name) {
    const want = low(name).trim();
    if (!want) return null;
    const marked = [...document.querySelectorAll("[data-faculty]")].find((e) => low(e.getAttribute("data-faculty")).includes(want));
    if (marked) return marked;
    const heads = [...document.querySelectorAll("h1,h2,h3,h4,h5,legend,label,b,strong,td,th,span,div")]
      .filter((e) => e.children.length < 4 && low(e.textContent).includes(want));
    for (const h of heads) {
      const box = h.closest("form, fieldset, .card, .panel, .feedback, section, table");
      if (box && box.querySelector("input[type=radio], select, textarea")) return box;
    }
    return null;
  }

  function pick(box, rating) {
    const words = RATING_WORDS[Math.max(1, Math.min(5, Math.round(Number(rating) || 0)))] || [];
    let n = 0;
    const groups = new Map();
    for (const r of box.querySelectorAll("input[type=radio]")) {
      if (!r.name) continue;
      if (!groups.has(r.name)) groups.set(r.name, []);
      groups.get(r.name).push(r);
    }
    const label = (r) => low((r.labels && r.labels[0] && r.labels[0].textContent) || r.getAttribute("aria-label") || r.title);
    for (const radios of groups.values()) {
      const hit = radios.find((r) => words.includes(low(r.value).trim()) || words.includes(label(r).trim()))
        || radios.find((r) => words.some((w) => w.length > 1 && label(r).includes(w)));
      if (hit) { hit.checked = true; hit.dispatchEvent(new Event("change", { bubbles: true })); n++; }
    }
    for (const s of box.querySelectorAll("select")) {
      const o = [...s.options].find((x) => words.includes(low(x.value).trim()) || words.includes(low(x.textContent).trim()));
      if (o) { s.value = o.value; s.dispatchEvent(new Event("change", { bubbles: true })); n++; }
    }
    return n;
  }

  function fillFeedback(forms) {
    const s = state();
    if (s.challenge) return { ok: false, handoff: "challenge", error: "Amizone is showing a human check" };
    if (s.login) return { ok: false, logged_out: true, error: "Amizone is asking you to log in first" };
    const results = [];
    for (const f of (Array.isArray(forms) ? forms : []).slice(0, 40)) {
      const box = container(f.faculty);
      if (!box) { results.push({ faculty: String(f.faculty || ""), found: false, questions: 0, comment: false }); continue; }
      const questions = pick(box, f.rating);
      const ta = box.querySelector("textarea");
      if (ta && f.comment) setValue(ta, String(f.comment).slice(0, 1000));
      results.push({ faculty: String(f.faculty || ""), found: true, questions, comment: !!(ta && f.comment) });
    }
    const submit = document.querySelector("button[type=submit], input[type=submit]");
    if (submit) { submit.style.outline = "3px solid #ff9933"; submit.scrollIntoView({ block: "center" }); }
    return { ok: results.some((r) => r.found), results, stopped_before_submit: true };
  }

  function brief() {
    const root = document.getElementById("Div_Partial") || document.querySelector("main") || document.body;
    const clone = root.cloneNode(true);
    for (const e of clone.querySelectorAll("script,style,form,input,select,textarea,iframe,noscript")) e.remove();
    return { ok: true, title: document.title.slice(0, 200), text: clone.innerText.replace(/\s+\n/g, "\n").trim().slice(0, 20000) };
  }

  window.__friday = { state, fillLogin, fillFeedback, brief };
  return true;
})();
