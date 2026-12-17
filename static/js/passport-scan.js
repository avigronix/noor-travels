// Passport scan – loaded by app.js on the first "Scan passport" click, so normal pages never download it.
// The photo is read here in the browser with Tesseract (static/vendor/tesseract, Apache-2.0; "eng" for the printed
// page, "ocrb" – an MRZ model by Shreeshrii/tessdata_ocrb, Apache-2.0 – for the two <<< lines): nothing is uploaded,
// the server does no work. The OCR worker is ended after each scan, which frees its memory (≈100–200 MB).
// Photo page: the two machine-readable lines (MRZ) give name, passport no., birth and expiry dates, each confirmed by
// its check digit; issue date and place come from the printed page. Address page: father, address, PIN, ECR.
(function () {
  "use strict";
  const $ = (s, r) => (r || document).querySelector(s);
  const $$ = (s, r) => Array.from((r || document).querySelectorAll(s));

  // Passport offices (RPOs) and Gulf missions – used only when the "Place of issue" label itself is not readable
  const OFFICES = ["AHMEDABAD", "AMRITSAR", "BANGALORE", "BENGALURU", "BAREILLY", "BHOPAL", "BHUBANESWAR", "CHANDIGARH",
    "CHENNAI", "COCHIN", "DEHRADUN", "DELHI", "GHAZIABAD", "GOA", "PANAJI", "GUWAHATI", "HYDERABAD", "JAIPUR", "JALANDHAR",
    "JAMMU", "KOLKATA", "KOZHIKODE", "LUCKNOW", "MADURAI", "MALAPPURAM", "MUMBAI", "NAGPUR", "PATNA", "PUNE", "RAIPUR",
    "RANCHI", "SHIMLA", "SRINAGAR", "SURAT", "THANE", "TRICHY", "TRIVANDRUM", "THIRUVANANTHAPURAM", "VISAKHAPATNAM",
    "VIJAYAWADA", "RIYADH", "JEDDAH", "DUBAI", "ABU DHABI", "KUWAIT", "DOHA", "MUSCAT", "MANAMA"];
  const MRZ_CHARS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789<";

  let dlg = null, scope = null, worker = null, mrzWorker = null, lib = null, gen = 0, queue = Promise.resolve(), pending = 0;
  let side = "front";                         // which page the progress messages belong to
  const thumbs = {};                          // object URLs of the two previews (revoked on reset)

  // ---------- small helpers ----------
  function loadLib() {
    if (window.Tesseract) return Promise.resolve();
    if (lib) return lib;
    lib = new Promise((ok, fail) => {
      const s = document.createElement("script");
      s.src = dlg.dataset.lib;
      s.onload = ok;
      s.onerror = () => { lib = null; fail(new Error("load")); };
      document.head.appendChild(s);
    });
    return lib;
  }
  const base = () => new URL(dlg.dataset.lib.split("?")[0].replace(/[^/]+$/, ""), location.href).href;
  function status(which, text, tone) {
    const p = $(`[data-pp-status="${which}"]`, dlg);
    if (!p) return;
    p.textContent = text || "";
    p.className = "text-xs min-h-4 " + (tone === "ok" ? "text-green-700 font-semibold" : tone === "bad" ? "text-red-700" : "text-slate-500");
  }
  const field = (k) => $(`[data-pp-key="${k}"]`, dlg);
  function put(k, v, flag) {
    const el = field(k);
    if (!el || !v) return;
    el.value = v;
    const f = $(`[data-pp-flag="${k}"]`, dlg);
    if (f) {
      f.textContent = flag === "ok" ? "✓ checked" : flag === "check" ? "please check" : "";
      f.className = "text-[11px] font-semibold empty:hidden " + (flag === "ok" ? "text-green-700" : "text-amber-700");
    }
    $("[data-pp-fill]", dlg).disabled = false;
  }

  function makeWorker(l) {
    const b = base();
    return window.Tesseract.createWorker(l, 1, {
      workerPath: b + "worker.min.js", corePath: b, langPath: b.replace(/\/$/, ""),
      logger: (m) => {
        if (m.status === "recognizing text") status(side, "Reading… " + Math.round((m.progress || 0) * 100) + "%");
        else if (/loading (language|tesseract core)/.test(m.status || "")) status(side, "Getting the reader ready (first time takes longer)…");
      },
    });
  }
  async function getWorker(my) {
    if (worker) return worker;
    await loadLib();
    const w = await makeWorker("eng");
    if (my !== gen) { w.terminate(); throw new Error("stale"); }   // dialog was reset / closed meanwhile
    worker = w;
    return w;
  }
  async function endWorker() {
    const ws = [worker, mrzWorker];
    worker = mrzWorker = null;
    for (const w of ws) if (w) { try { await w.terminate(); } catch (_) {} }
  }

  // ---------- images ----------
  async function loadImage(file) {
    const url = URL.createObjectURL(file);
    const img = new Image();
    img.src = url;
    try { await img.decode(); } finally { URL.revokeObjectURL(url); }
    return img;
  }
  // Grey canvas, long side about 2000 px (big phone photos are slow and no better; small ones are enlarged),
  // turned by `turn` (0/90/180/270) plus `tilt` degrees to straighten a slightly skewed photo.
  function toCanvas(img, turn, tilt) {
    const w = img.naturalWidth, h = img.naturalHeight, big = Math.max(w, h);
    const k = big > 2000 ? 2000 / big : big < 1300 ? 1600 / big : 1;
    const cw = w * k, ch = h * k, a = ((turn + (tilt || 0)) * Math.PI) / 180;
    const c = document.createElement("canvas");
    c.width = Math.round(Math.abs(cw * Math.cos(a)) + Math.abs(ch * Math.sin(a)));
    c.height = Math.round(Math.abs(cw * Math.sin(a)) + Math.abs(ch * Math.cos(a)));
    const g = c.getContext("2d");
    g.fillStyle = "#fff";
    g.fillRect(0, 0, c.width, c.height);
    g.filter = "grayscale(1) contrast(1.15)";
    g.translate(c.width / 2, c.height / 2);
    g.rotate(a);
    g.drawImage(img, -cw / 2, -ch / 2, cw, ch);
    return c;
  }
  const freeCanvas = (c) => { if (c) { c.width = 0; c.height = 0; } };
  // Even out the light: divide each pixel by a heavy blur of the image (shadow / glare / table → white, letters stay dark)
  function flatten(c, radius) {
    const g = c.getContext("2d"), bg = document.createElement("canvas");
    bg.width = c.width; bg.height = c.height;
    const bgc = bg.getContext("2d");
    bgc.filter = `blur(${Math.round(radius)}px)`;
    bgc.drawImage(c, 0, 0);
    const sd = g.getImageData(0, 0, c.width, c.height), bd = bgc.getImageData(0, 0, c.width, c.height).data, px = sd.data;
    for (let i = 0; i < px.length; i += 4) { const v = Math.min(255, (255 * px[i]) / Math.max(1, bd[i])); px[i] = px[i + 1] = px[i + 2] = v; }
    g.putImageData(sd, 0, 0);
    freeCanvas(bg);
    return c;
  }
  // a reading is the right way up only when its lines run across (sideways text can come back as "vertical" lines)
  const across = (lines) => {
    const b = lines.filter((l) => l.bbox && l.text.length >= 4);
    return b.length > 0 && b.filter((l) => l.bbox.x1 - l.bbox.x0 > 1.5 * (l.bbox.y1 - l.bbox.y0)).length >= b.length * 0.6;
  };
  const pageFlat = (c) => flatten(c, Math.max(c.width, c.height) / 20);
  // Cut a horizontal strip and enlarge it (scale). `flat` evens out the light: each pixel is divided by a heavy blur of
  // the strip, so shadows, glare and a table showing beside the passport all turn white and only the letters stay dark.
  // `binary` then makes it pure black / white (Otsu).
  function stripOf(c, top, bottom, scale, flat, binary) {
    const h = bottom - top, s = document.createElement("canvas");
    s.width = Math.round(c.width * scale);
    s.height = Math.round(h * scale);
    const g = s.getContext("2d");
    g.imageSmoothingQuality = "high";
    g.drawImage(c, 0, top, c.width, h, 0, 0, s.width, s.height);
    if (flat) flatten(s, flat);
    if (binary) {
      const d = g.getImageData(0, 0, s.width, s.height), px = d.data, hist = new Array(256).fill(0);
      for (let i = 0; i < px.length; i += 4) hist[px[i]]++;
      const n = px.length / 4;
      let sum = 0, sumB = 0, wB = 0, best = 0, t = 128;
      for (let i = 0; i < 256; i++) sum += i * hist[i];
      for (let i = 0; i < 256; i++) {
        wB += hist[i];
        if (!wB || wB === n) continue;
        sumB += i * hist[i];
        const mB = sumB / wB, mF = (sum - sumB) / (n - wB), between = wB * (n - wB) * (mB - mF) ** 2;
        if (between > best) { best = between; t = i; }
      }
      for (let i = 0; i < px.length; i += 4) { const v = px[i] > t ? 255 : 0; px[i] = px[i + 1] = px[i + 2] = v; }
      g.putImageData(d, 0, 0);
    }
    return s;
  }
  // Skew of the text in degrees (Tesseract finds the lines only – no reading, about 0.3 s)
  const NO_OUTPUT = { text: false, blocks: false, layoutBlocks: false, hocr: false, tsv: false, box: false, unlv: false, osd: false, pdf: false, imageColor: false, imageGrey: false, imageBinary: false, debug: false };
  async function skewOf(w, c, min) {
    try {
      const { data } = await w.recognize(c, { rotateAuto: true }, NO_OUTPUT);
      const deg = ((data.rotateRadians || 0) * 180) / Math.PI;
      return Math.abs(deg) >= min && Math.abs(deg) <= 25 ? deg : 0;
    } catch (_) { return 0; }
  }
  function rotated(c, deg) {
    const a = (deg * Math.PI) / 180, r = document.createElement("canvas");
    r.width = Math.round(Math.abs(c.width * Math.cos(a)) + Math.abs(c.height * Math.sin(a)));
    r.height = Math.round(Math.abs(c.width * Math.sin(a)) + Math.abs(c.height * Math.cos(a)));
    const g = r.getContext("2d");
    g.fillStyle = "#fff";
    g.fillRect(0, 0, r.width, r.height);
    g.translate(r.width / 2, r.height / 2);
    g.rotate(a);
    g.drawImage(c, -c.width / 2, -c.height / 2);
    return r;
  }

  // Text lines, top to bottom (the auto layout mode returns columns first, which mixes up the order)
  function linesOf(data) {
    let out = data.lines && data.lines.length ? data.lines : [];
    if (!out.length) (data.blocks || []).forEach((b) => (b.paragraphs || []).forEach((p) => (p.lines || []).forEach((l) => out.push(l))));
    if (!out.length) out = (data.text || "").split("\n").map((t) => ({ text: t, bbox: null }));
    out = out.map((l) => ({ text: (l.text || "").replace(/\n/g, " ").trim(), bbox: l.bbox, conf: l.confidence || 0 })).filter((l) => l.text);
    if (out.every((l) => l.bbox)) out.sort((a, b) => (a.bbox.y0 + a.bbox.y1) - (b.bbox.y0 + b.bbox.y1));
    return out;
  }

  // ---------- MRZ (ICAO 9303, passport = 2 lines × 44) ----------
  const cleanMrz = (t) => t.toUpperCase().replace(/«/g, "<<").replace(/[‹〈(\[{]/g, "<").replace(/[^A-Z0-9<]/g, "");
  const looksMrz = (t) => {
    const s = cleanMrz(t);
    return s.length >= 22 && ((s.match(/</g) || []).length >= 3 || (/^P[<KCLS][A-Z]{3}/.test(s) && s.includes("<")) || /\d{6}[0-9OD][MF<]\d{6}/.test(s));
  };
  const DIGIT = { O: "0", Q: "0", D: "0", U: "0", I: "1", L: "1", T: "1", Z: "2", S: "5", G: "6", B: "8" };
  const digits = (s) => s.replace(/[A-Z]/g, (c) => DIGIT[c] || c);
  const LETTER = { 0: "O", 1: "I", 5: "S", 8: "B", 2: "Z", 6: "G" };
  const letters = (s) => s.replace(/[0-9]/g, (c) => LETTER[c] || c);
  function check(s) {
    let sum = 0;
    for (let i = 0; i < s.length; i++) {
      const c = s[i];
      const v = c === "<" ? 0 : /\d/.test(c) ? +c : c.charCodeAt(0) - 55;
      sum += v * [7, 3, 1][i % 3];
    }
    return String(sum % 10);
  }
  function mrzDate(s, birth) {
    if (!/^\d{6}$/.test(s)) return "";
    const yy = +s.slice(0, 2), mm = +s.slice(2, 4), dd = +s.slice(4, 6);
    if (mm < 1 || mm > 12 || dd < 1 || dd > 31) return "";
    const now = new Date().getFullYear() % 100;
    const year = birth ? (yy > now ? 1900 + yy : 2000 + yy) : 2000 + yy;
    return `${year}-${String(mm).padStart(2, "0")}-${String(dd).padStart(2, "0")}`;
  }

  function parseMrz(texts) {
    const r = {};
    const lines = texts.map(cleanMrz).filter((s) => s.length >= 20);
    // line 2: number(9), check, nationality, birth, check, sex, expiry, check. Found from the nationality onwards, so
    // an extra or lost character in the number part (common on phone photos) is fixed with the number's check digit.
    const N = "[0-9OQDUILTZSGB]";
    const R2 = new RegExp(`([A-Z0-9<]{3})(${N}{6})(${N})([MFX<])(${N}{6})(${N})`);
    let l2 = "";
    for (const s of lines) {
      const m = s.match(R2);
      if (!m || m.index < 8 || !/^[A-Z<]{3}$/.test(letters(m[1]))) continue;
      l2 = s;
      const pre = s.slice(Math.max(0, m.index - 11), m.index);
      const cands = [];
      if (pre.length >= 10) cands.push(pre.slice(-10));
      if (pre.length >= 11) for (let i = 0; i < 11; i++) cands.push(pre.slice(0, i) + pre.slice(i + 1));
      cands.push(pre.slice(-9) + "<");                     // one character lost
      let best = "", ok = false;
      for (const c of cands) {
        const raw = c.slice(0, 9), cd = digits(c[9]);
        for (const t of [raw, letters(raw[0]) + digits(raw.slice(1, 8)) + raw[8], digits(raw)]) {
          if (check(t) === cd && /^[A-Z][0-9]{7}<?$|^[A-Z0-9]{6,9}<*$/.test(t)) { best = t; ok = true; break; }
        }
        if (ok) break;
      }
      if (!best && cands.length) { const raw = cands[0].slice(0, 9); best = letters(raw[0]) + digits(raw.slice(1)); }
      r.passport_no = best.replace(/</g, "");
      r.passport_ok = ok;
      const dob = digits(m[2]), exp = digits(m[5]);
      r.dob = mrzDate(dob, true); r.dob_ok = !!r.dob && check(dob) === digits(m[3]);
      r.expiry = mrzDate(exp, false); r.expiry_ok = !!r.expiry && check(exp) === digits(m[6]);
      r.sex = m[4].replace("<", "");
      break;
    }
    // line 1: P<IND SURNAME<<GIVEN<NAMES<<<  (the start is sometimes cut or misread: then found from "IND")
    for (const s of lines) {
      if (s === l2 || R2.test(s) || !s.includes("<")) continue;
      const m1 = s.match(/^P.?([A-Z]{3})/) || s.match(/^.{0,4}?(IND)/);
      if (!m1) continue;
      let n = letters(s.slice(m1.index + m1[0].length));
      n = n.replace(/<[<KCLE]*$/, "");                 // filler at the end (OCR sometimes reads < as K / C / L)
      const i = n.indexOf("<<");
      const tidy = (x) => x.replace(/<+/g, " ").replace(/\s+/g, " ").trim().split(" ").filter((p, j, all) => p.length > 1 || all.length === 1).join(" ");
      if (i >= 0) { r.surname = tidy(n.slice(0, i)); r.given = tidy(n.slice(i + 2)); }
      else r.given = tidy(n);
      r.names_clean = /^P<[A-Z]{3}[A-Z<]+$/.test(s) && !/[KCLE]{4,}/.test(s.replace(/<+$/, ""));
      if (r.given || r.surname) break;
    }
    return r;
  }
  // An MRZ name word with OCR junk around it ("SIMRANCLLLL", "KIMRAN") → the word printed on the page ("IMRAN")
  function cleanName(name, viz) {
    return (name || "").split(" ").map((t) => {
      if (!t || viz.has(t)) return t;
      const inside = [...viz].filter((v) => v.length >= 3 && t.includes(v)).sort((a, b) => b.length - a.length)[0];
      if (inside) return inside;
      return t.replace(/[<KCLSE]{3,}.*$/, "");
    }).filter((t) => t.length >= 2).join(" ");
  }
  const mrzScore = (x) => (x.passport_ok ? 1 : 0) + (x.dob_ok ? 1 : 0) + (x.expiry_ok ? 1 : 0) + (x.given || x.surname ? 0.5 : 0) + (x.names_clean ? 0.25 : 0);

  // ---------- printed page helpers ----------
  const isLabel = (t) => /surname|given|name\(s\)|date of|place of|nationality|sex|type|code|passport no|father|guardian|mother|spouse|address|old passport|file no|republic/i.test(t);
  function valueOf(t) {
    if (isLabel(t) || (t.match(/</g) || []).length >= 3 || looksMrz(t)) return "";
    t = t.replace(/</g, " ");
    const words = t.split(/\s+/).map((w) => w.replace(/^[^A-Z0-9]+|[^A-Z0-9,.]+$/g, "")).filter((w) => /^[A-Z0-9][A-Z0-9,.:/-]*$/.test(w));
    while (words.length && !/[A-Z]/.test(words[0])) words.shift();                 // numbers alone at the ends are noise;
    while (words.length && !/[A-Z]/.test(words[words.length - 1])) words.pop();     // inside a line they stay (H NO 12 WARD 4)
    while (words.length > 1 && words[words.length - 1].replace(/\W/g, "").length <= 3 && !/,$/.test(words[words.length - 2])) {
      // a short capital "word" at the end is usually noise from the Hindi text beside it (… "HEE TR")
      if (words.slice(0, -1).join("").length >= 4 && !/^(PIN|VPO|TEH|DIST|PO|PS)/.test(words[words.length - 1])) words.pop(); else break;
    }
    const v = words.join(" ").replace(/\s*,\s*/g, ", ").replace(/^[\s,.:/-]+|[\s,.:/-]+$/g, "").trim();
    return v.replace(/[^A-Z]/g, "").length >= 3 ? v : "";
  }
  const nameOf = (v) => letters(v || "").replace(/[^A-Z ]/g, "").replace(/\s+/g, " ").trim();
  // a person's name: 1–4 words of letters only, each 2+ letters
  const nameLike = (v) => !!v && /^[A-Z]{2,}( [A-Z]{2,}){0,3}$/.test(v) && !/EMIGRATION|CHECK|REQUIRED|REPUBLIC|INDIA$/.test(v);
  function after(lines, re, many) {
    const i = lines.findIndex((l) => re.test(l));
    if (i < 0) return many ? [] : "";
    const out = [];
    for (let j = i + 1; j < lines.length && j <= i + 5; j++) {
      if (isLabel(lines[j]) && !valueOf(lines[j])) break;
      const v = valueOf(lines[j]);
      if (v) { if (!many) return v; out.push(v); }
    }
    return many ? out : "";
  }
  const iso = (d, m, y) => `${y}-${m}-${d}`;
  function addYears(isoDate, n, days) {
    const d = new Date(isoDate + "T00:00:00Z");
    d.setUTCFullYear(d.getUTCFullYear() + n);
    d.setUTCDate(d.getUTCDate() + days);
    return d.toISOString().slice(0, 10);
  }
  const title = (s) => s.toLowerCase().replace(/\b[a-z]/g, (c) => c.toUpperCase());
  function near(a, b) {                                   // at most one letter wrong / missing / extra
    if (Math.abs(a.length - b.length) > 1) return false;
    let i = 0, j = 0, edits = 0;
    while (i < a.length && j < b.length) {
      if (a[i] === b[j]) { i++; j++; continue; }
      if (++edits > 1) return false;
      if (a.length > b.length) i++; else if (a.length < b.length) j++; else { i++; j++; }
    }
    return edits + (a.length - i) + (b.length - j) <= 1;
  }
  const officeIn = (v) => {
    if (!v) return "";
    const words = v.replace(/[^A-Z ]/g, " ").split(/\s+/).filter(Boolean), padded = " " + words.join(" ") + " ";
    return OFFICES.find((o) => padded.includes(" " + o + " ")) || OFFICES.find((o) => o.length >= 5 && !o.includes(" ") && words.some((w) => near(w, o))) || "";
  };

  function readFront(texts, r) {
    const all = texts.join("\n");
    // printed dates: the one that is not birth / expiry is the issue date
    const dates = [...all.matchAll(/(\d{2})\s?[/.-]\s?(\d{2})\s?[/.-]\s?((?:19|20)\d{2})/g)].map((m) => iso(m[1], m[2], m[3]));
    const sorted = [...new Set(dates)].sort();
    if (!r.dob && sorted.length) { r.dob = sorted[0]; r.dates_guess = true; }
    if (!r.expiry && sorted.length >= 2) { r.expiry = sorted[sorted.length - 1]; r.dates_guess = true; }
    const others = dates.filter((d) => d !== r.dob && d !== r.expiry && (!r.expiry || d < r.expiry) && (!r.dob || d > r.dob) && !isNaN(Date.parse(d)) && +d.slice(5, 7) <= 12);
    const aim = r.expiry ? addYears(r.expiry, -10, 1) : "";      // adult passports run 10 years less a day
    // a printed date that differs from that by one or two misread digits ("22/67/2019") is taken as that date
    const sameish = (d) => { const a = d.replace(/\D/g, ""), b = aim.replace(/\D/g, ""); let k = 0; for (let i = 0; i < 8; i++) k += a[i] === b[i]; return k >= 6; };
    if (!others.includes(aim) && aim && dates.some((d) => d !== r.dob && d !== r.expiry && sameish(d))) { r.issue = aim; r.issue_guess = true; }
    else if (others.length) {
      r.issue = aim && others.includes(aim) ? aim : others[others.length - 1];
      r.issue_ok = !!aim && r.issue === aim;
    } else if (aim && r.dob && aim > addYears(r.dob, 18, 0)) {
      r.issue = aim;
      r.issue_guess = true;
    }
    // place of issue: a passport-office name under its label, else one standing on its own line (the last one wins:
    // place of issue is printed after place of birth)
    let place = officeIn(after(texts, /place\s*of\s*issue/i));
    if (!place) for (const t of texts) { const v = valueOf(t); const hit = v && !v.includes(",") && officeIn(v); if (hit) place = hit; }
    r.place = place ? title(place) : "";
    if (!r.surname && !r.given) {
      const s = nameOf(after(texts, /surname/i)), g = nameOf(after(texts, /given/i));
      r.surname = nameLike(s) ? s : ""; r.given = nameLike(g) ? g : ""; r.names_guess = true;
    }
    if (!r.passport_no) { const m = all.match(/\b([A-Z][0-9]{7})\b/); if (m) r.passport_no = m[1]; }
    return r;
  }

  function readBack(texts) {
    const r = {}, all = texts.join("\n");
    if (/EMIGRAT|CHECK\s*REQUIR/i.test(all)) r.ecr = "ECR";
    const pinM = all.match(/PIN\s*[:;.,-]?\s*([1-9]\d{5})/i) || all.match(/(?:^|[^\d])([1-9]\d{5})(?!\d)/m);
    if (pinM) r.pin = pinM[1];
    const pinAt = pinM ? texts.findIndex((t) => t.includes(pinM[1])) : -1;
    // father: the name under its label; without a readable label, the first name line from the top
    const f = nameOf(after(texts, /father|guardian|legal\s*gu/i));
    if (nameLike(f)) r.father = f;
    else {
      const stop = pinAt < 0 ? texts.length : pinAt;
      const v = texts.slice(0, stop).map((t) => nameOf(valueOf(t))).find(nameLike);
      if (v) { r.father = v; r.father_guess = true; }
    }
    // address: the lines under "Address" up to the PIN line (the part before "PIN" is kept)
    const ai = texts.findIndex((t) => /address/i.test(t));
    const parts = [];
    if (ai >= 0) for (let j = ai + 1; j < texts.length && parts.length < 4; j++) {
      const t = texts[j];
      if (/PIN\s*[:;.,-]?\s*\d/i.test(t) || j === pinAt) { const head = valueOf(t.split(/PIN/i)[0] || ""); if (head) parts.push(head); break; }
      if (isLabel(t) && !valueOf(t)) break;
      const v = valueOf(t);
      if (v && !/EMIGRAT/.test(v)) parts.push(v);
    }
    if (!parts.length && pinAt > 0) {
      // label not read: the lines between the names (father, mother, spouse) and the PIN line
      const fi = r.father ? texts.findIndex((t) => nameOf(valueOf(t)) === r.father) : -1;
      let from = fi;
      const spouse = texts.some((t) => /spouse/i.test(t)) ? 2 : 1;      // a spouse name line only when its label was read
      for (let j = fi + 1, n = 0; fi >= 0 && j < pinAt && n < spouse; j++) {   // mother, then maybe spouse
        const v = nameOf(valueOf(texts[j]));
        if (!v) continue;
        if (nameLike(v) && v.split(" ").length <= 3 && !/\./.test(valueOf(texts[j]))) { from = j; n++; } else break;
      }
      for (let j = from + 1; j < pinAt && parts.length < 4; j++) {
        const v = valueOf(texts[j]);
        if (v && !/EMIGRAT/.test(v)) parts.push(v);
      }
      const head = valueOf((texts[pinAt] || "").split(/PIN/i)[0] || "");
      if (head && !/^\d/.test(head)) parts.push(head);
    }
    r.address = parts.join(", ").replace(/\s*,\s*/g, ", ").replace(/,\s*,/g, ",");
    return r;
  }

  // ---------- one scan ----------
  async function scan(which, file) {
    const my = gen;
    side = which;
    let canvas = null, img = null;
    try {
      status(which, "Starting the reader…");
      img = await loadImage(file);
      const w = await getWorker(my);
      if (my !== gen) return;
      if (which === "back") {
        let lines = [];
        await w.setParameters({ tessedit_char_whitelist: "", tessedit_pageseg_mode: "3" });   // auto layout reads names best here
        for (const turn of [0, 90, 270, 180]) {
          freeCanvas(canvas);
          canvas = toCanvas(img, turn, 0);
          if (turn) status(which, "Turning the photo…");
          const tilt = await skewOf(w, canvas, 1.5);
          if (tilt) { freeCanvas(canvas); canvas = toCanvas(img, turn, tilt); }
          const flatCopy = pageFlat(stripOf(canvas, 0, canvas.height, 1, 0, false));   // keep the original for the ECR line
          const { data } = await w.recognize(flatCopy);
          freeCanvas(flatCopy);
          if (my !== gen) return;
          lines = linesOf(data);
          const txt = lines.map((l) => l.text).join(" ");
          if (across(lines) && /PIN\s*[:;.,-]?\s*\d{6}|EMIGRAT|Address|Father/i.test(txt)) break;
        }
        const b = readBack(lines.map((l) => l.text));
        if (!b.ecr) {
          // the big bold "EMIGRATION CHECK REQUIRED" fades when the light is evened out: read the photo once more as it is
          const looks = [canvas, stripOf(canvas, 0, Math.round(canvas.height * 0.35), 1, 0, false)];   // whole page, then its top
          for (const c of looks) {
            const t = await w.recognize(c);
            if (my !== gen) return;
            if (/EMIGRAT|CHECK\s*REQUIR/i.test(t.data.text || "")) { b.ecr = "ECR"; break; }
          }
          freeCanvas(looks[1]);
        }
        put("father", b.father, "check");
        put("address", b.address, "check");
        put("pin", b.pin, "");
        put("ecr", b.ecr, "");
        const got = [b.father, b.address, b.pin].filter(Boolean).length;
        status(which, got ? "✓ Read – please check the details" : "Could not read this page – try a clearer photo.", got ? "ok" : "bad");
        return;
      }
      // photo page. 1) straighten, then read the whole page in English; turn the photo if it came out as noise
      let lines = [], mrzLines = [], tilt = 0;
      for (const turn of [0, 90, 270, 180]) {
        freeCanvas(canvas);
        canvas = toCanvas(img, turn, 0);
        if (turn) status(which, "Turning the photo…");
        tilt = await skewOf(w, canvas, 1.5);   // whole page: small skew is fine, and the estimate is rough
        if (tilt) { freeCanvas(canvas); canvas = toCanvas(img, turn, tilt); }
        await w.setParameters({ tessedit_char_whitelist: "", tessedit_pageseg_mode: "6" });
        const { data } = await w.recognize(canvas);
        if (my !== gen) return;
        lines = linesOf(data);
        mrzLines = lines.filter((l) => looksMrz(l.text) && (!l.bbox || l.bbox.y0 > canvas.height * 0.45));
        if (mrzLines.length || data.confidence >= 55) break;
      }
      // 2) read the <<< lines again with the MRZ model, on a few cut-outs until the check digits all agree
      const boxes = mrzLines.map((l) => l.bbox).filter(Boolean);
      const regions = [];
      let lh = canvas.height * 0.045;
      if (boxes.length) {
        const y0 = Math.min(...boxes.map((x) => x.y0)), y1 = Math.max(...boxes.map((x) => x.y1));
        lh = Math.max(...boxes.map((x) => x.y1 - x.y0));
        const extra = boxes.length >= 2 ? 0.9 : 1.9;           // only one line found: the other may be above or below
        regions.push([Math.max(0, y0 - lh * extra), Math.min(canvas.height, y1 + lh * extra)]);
      }
      regions.push([canvas.height * 0.62, canvas.height]);
      const scale = Math.min(3, Math.max(1, 46 / lh));
      status(which, "Reading the <<< lines…");
      mrzWorker = await makeWorker("ocrb");
      if (my !== gen) { endWorker(); return; }
      await mrzWorker.setParameters({ tessedit_char_whitelist: MRZ_CHARS, tessedit_pageseg_mode: "6" });
      // the English reading of the <<< lines is only a fallback: the MRZ model always gets at least one go
      const engMrz = parseMrz(mrzLines.map((l) => l.text));
      let best = {}, names = null;
      const flat = Math.max(12, lh * scale * 0.9);
      const tries = [];
      for (const [t, b] of regions) tries.push([t, b, flat, false, true], [t, b, 0, false, false], [t, b, flat, true, true]);
      for (const [t, b, fl, bin, straighten] of tries) {
        if (mrzScore(best) >= 3 && names && names.names_clean) break;
        // cut the strip out ourselves – tesseract.js's own "rectangle" option misreads strips that stop above the bottom
        let strip = stripOf(canvas, Math.round(t), Math.round(b), scale, fl, bin);
        const lean = straighten ? await skewOf(mrzWorker, strip, 0.5) : 0;   // perspective: the bottom lines lean more than the page
        if (lean) { const turned = rotated(strip, lean); freeCanvas(strip); strip = turned; }
        const res = await mrzWorker.recognize(strip);
        freeCanvas(strip);
        if (my !== gen) return;
        const sharp = linesOf(res.data).map((l) => l.text).filter((x) => cleanMrz(x).length >= 25);
        const r = parseMrz(sharp);
        if ((!!r.passport_ok + !!r.dob_ok + !!r.expiry_ok) > (!!best.passport_ok + !!best.dob_ok + !!best.expiry_ok) || (!best.dob && r.dob)) {
          best = Object.assign({}, r, { given: best.given, surname: best.surname, names_clean: best.names_clean });
        }
        if ((r.given || r.surname) && (!names || (r.names_clean && !names.names_clean))) names = r;
      }
      const mw = mrzWorker;
      mrzWorker = null;
      mw.terminate();
      if (mrzScore(engMrz) > mrzScore(best)) best = Object.assign({}, engMrz, { given: best.given, surname: best.surname, names_clean: best.names_clean });
      if (!names && (engMrz.given || engMrz.surname)) names = engMrz;
      let r = Object.assign({}, best, names ? { given: names.given, surname: names.surname } : { given: "", surname: "" });
      const texts = lines.map((l) => l.text);
      const viz = new Set(texts.filter((t) => !looksMrz(t)).join(" ").split(/[^A-Z]+/).filter((x) => x.length >= 2));
      r.given = cleanName(r.given, viz);
      r.surname = cleanName(r.surname, viz);
      if (!r.surname && !(names && names.names_clean)) {          // start of the <<< line not read: surname from the page
        const s2 = nameOf(after(texts, /surname/i));
        if (nameLike(s2) && s2 !== r.given) r.surname = s2;
      }
      r = readFront(texts, r);
      if (!r || (!r.passport_no && !r.dob)) {
        status(which, "Could not find the passport lines (<<<) – try a straight, sharp photo of the whole page.", "bad");
        return;
      }
      put("given", r.given, r.names_guess ? "check" : "");
      put("surname", r.surname, r.names_guess ? "check" : "");
      put("passport_no", r.passport_no, r.passport_ok ? "ok" : "check");
      put("dob", r.dob, r.dob_ok ? "ok" : "check");
      put("expiry", r.expiry, r.expiry_ok ? "ok" : "check");
      put("issue", r.issue, r.issue_ok ? "" : "check");
      put("place", r.place, "check");
      const okAll = r.passport_ok && r.dob_ok && r.expiry_ok;
      status(which, okAll ? "✓ Read – number and dates confirmed" : "Read – some values need checking (marked)", okAll ? "ok" : "");
    } catch (err) {
      if (my === gen) status(which, "Could not read the photo – " + (err && err.message === "load" ? "check the internet and try again." : "try another photo."), "bad");
    } finally {
      freeCanvas(canvas);
      if (img) img.src = "";
    }
  }

  function enqueue(which, file) {
    const g = gen;
    pending++;
    queue = queue.then(() => scan(which, file)).finally(() => {
      if (g === gen && --pending === 0) endWorker();   // nothing left to read: free the reader's memory now
    });
  }

  // ---------- dialog ----------
  function reset() {
    gen++;
    endWorker();
    pending = 0;
    queue = Promise.resolve();
    $$("[data-pp-key]", dlg).forEach((el) => { el.value = ""; });
    $$("[data-pp-flag]", dlg).forEach((el) => { el.textContent = ""; });
    $$("[data-pp-file]", dlg).forEach((el) => { el.value = ""; });
    $$("[data-pp-drop]", dlg).forEach((d) => { const im = $("[data-pp-thumb]", d); im.hidden = true; im.removeAttribute("src"); $("[data-pp-empty]", d).hidden = false; });
    Object.keys(thumbs).forEach((k) => { URL.revokeObjectURL(thumbs[k]); delete thumbs[k]; });
    status("front", ""); status("back", "");
    $("[data-pp-fill]", dlg).disabled = true;
  }

  function setVal(el, v) {
    if (!el || !v) return;
    if (el.type === "radio") {             // ECR / ECNR cards: tick the one that matches
      el = $(`input[name="${el.name}"][value="${v}"]`, el.form || document);
      if (!el) return;
      el.checked = true;
    } else el.value = v;
    el.dispatchEvent(new Event("input", { bubbles: true }));
    el.dispatchEvent(new Event("change", { bubbles: true }));
    el.classList.add("ring-2", "ring-green-400", "bg-green-50");
    setTimeout(() => el.classList.remove("ring-2", "ring-green-400", "bg-green-50"), 2500);
  }
  function fill() {
    const v = {};
    $$("[data-pp-key]", dlg).forEach((el) => { v[el.dataset.ppKey] = el.value.trim(); });
    const up = (s) => (s || "").toUpperCase();
    const pn = up(v.passport_no).replace(/\s+/g, "");
    const q = (n) => $(`[name="${n}"]`, scope);
    if (scope.dataset.ppScope === "pax") {
      setVal(q("pax_first"), up(v.given || v.surname));
      setVal(q("pax_last"), up(v.given ? v.surname || v.father : ""));
      setVal(q("pax_passport"), pn);
      setVal(q("pax_expiry"), v.expiry);
      setVal(q("pax_dob"), v.dob);
      setVal(q("pax_address"), up(v.address));
      setVal(q("pax_pin"), v.pin);
    } else {
      setVal(q("name"), up([v.given, v.surname].filter(Boolean).join(" ")));
      setVal(q("father_name"), up(v.father));
      setVal(q("dob"), v.dob);
      setVal(q("passport_no"), pn);
      setVal(q("passport_expiry"), v.expiry);
      setVal(q("passport_issue"), v.issue);
      setVal(q("passport_place"), v.place ? title(v.place) : "");
      setVal(q("ecr"), v.ecr);
      setVal(q("address"), up(v.address));
      setVal(q("pin"), v.pin);
    }
    close();
  }
  function close() { reset(); if (dlg.open) dlg.close(); }

  function bind() {
    if (dlg.dataset.ppBound) return;
    dlg.dataset.ppBound = "1";
    dlg.addEventListener("change", (e) => {
      const inp = e.target.closest("[data-pp-file]");
      if (!inp || !inp.files || !inp.files[0]) return;
      const file = inp.files[0], which = inp.dataset.ppFile;
      if (!/^image\//.test(file.type)) { status(which, "Please choose a photo (JPG / PNG).", "bad"); return; }
      const drop = inp.closest("[data-pp-drop]"), im = $("[data-pp-thumb]", drop);
      if (thumbs[which]) URL.revokeObjectURL(thumbs[which]);
      thumbs[which] = URL.createObjectURL(file);
      im.src = thumbs[which]; im.hidden = false; $("[data-pp-empty]", drop).hidden = true;
      status(which, "Waiting…");
      enqueue(which, file);
    });
    dlg.addEventListener("click", (e) => {
      if (e.target === dlg || e.target.closest("[data-pp-close]")) close();
      else if (e.target.closest("[data-pp-reset]")) reset();
      else if (e.target.closest("[data-pp-fill]")) fill();
    });
    dlg.addEventListener("cancel", (e) => { e.preventDefault(); close(); });   // Esc
  }

  window.ppScan = {
    open(btn) {
      dlg = document.getElementById("pp-scan");
      scope = btn.closest("[data-pp-scope]");
      if (!dlg || !scope) return;
      bind();
      reset();
      dlg.showModal();
    },
  };
})();
