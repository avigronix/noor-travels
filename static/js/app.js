// Small UI helpers shared by every page. Event delegation only, so everything keeps
// working after hx-boost swaps the <body> (no re-binding needed). No frameworks.

const $ = (sel, root = document) => root.querySelector(sel);
const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

// ---------- global search: "/" focuses, Esc clears, click outside closes (FR-18.1) ----------
document.addEventListener("keydown", (e) => {
  const box = document.getElementById("gsearch");
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName);
  if (box && e.key === "/" && !typing) { e.preventDefault(); box.focus(); }
  if (box && e.key === "Escape" && document.activeElement === box) {
    box.value = "";
    document.getElementById("search-results").innerHTML = "";
    box.blur();
  }
  if (e.key === "Escape" && $("[data-modal]")) closeModal();
  // Enter in the search box opens the first result (FR-18.3)
  if (box && e.key === "Enter" && document.activeElement === box) {
    const first = $("#search-results a");
    if (first) { e.preventDefault(); first.click(); }
  }
});

function closeModal() { const m = document.getElementById("modal"); if (m) m.innerHTML = ""; }

document.addEventListener("click", (e) => {
  if (!e.target.closest("[data-search]")) {
    const results = document.getElementById("search-results");
    if (results) results.innerHTML = "";
  }
  // Filter panel: close when clicking outside it
  $$("details[data-filters][open]").forEach((d) => { if (!d.contains(e.target)) d.removeAttribute("open"); });

  // Pop-up: × button or the dark backdrop
  if (e.target.closest("[data-close-modal]") || e.target.matches("[data-modal]")) closeModal();

  // Filter chip ×: clear that field and re-submit the filter form
  const chip = e.target.closest("[data-clear-filter]");
  if (chip) setFilter(chip.dataset.clearFilter, "");
  const tab = e.target.closest("[data-set-filter]");
  if (tab) setFilter(tab.dataset.setFilter, tab.dataset.value);
  if (e.target.closest("[data-clear-all]")) {
    const form = document.getElementById("filters");
    if (form) {
      $$("select, input:not([type=search])", form).forEach((f) => { if (f.name) f.value = ""; });
      form.dispatchEvent(new Event("change", { bubbles: true }));
    }
  }

  if (e.target.closest("[data-print]")) window.print();

  // Opening WhatsApp: remember it so we can ask "Did you send it?" when the user comes back (FR-11.3)
  const wa = e.target.closest("[data-wa-open]");
  if (wa) { try { sessionStorage.setItem("wa-open", wa.dataset.waOpen); } catch (_) {} }
});

function setFilter(name, value) {
  const form = document.getElementById("filters");
  const field = form && form.elements[name];
  if (field) { field.value = value; field.dispatchEvent(new Event("change", { bubbles: true })); }
}

// Confirm before destructive actions: <button data-confirm="Remove GAMCA Medical details?">
document.addEventListener("htmx:confirm", (e) => {
  const msg = e.detail.elt.dataset && e.detail.elt.dataset.confirm;
  if (!msg) return;
  e.preventDefault();
  if (window.confirm(msg)) e.detail.issueRequest(true);
});
// plain (boosted) forms with a data-confirm submit button
document.addEventListener("submit", (e) => {
  const btn = e.submitter;
  if (btn && btn.dataset.confirm && !btn.hasAttribute("hx-post") && !window.confirm(btn.dataset.confirm)) e.preventDefault();
}, true);

// ---------- "Did you send it?" after coming back from WhatsApp (FR-11.3) ----------
document.addEventListener("visibilitychange", () => {
  if (document.visibilityState !== "visible") return;
  let id = null;
  try { id = sessionStorage.getItem("wa-open"); sessionStorage.removeItem("wa-open"); } catch (_) {}
  if (!id || !window.htmx) return;
  setTimeout(() => {
    if (window.confirm("Did you send the WhatsApp message?")) {
      const inQueue = document.querySelector(`#msg-${id}[data-queue-item]`);
      htmx.ajax("POST", `/app/messages/${id}/sent`, { target: `#msg-${id}`, swap: inQueue ? "delete swap:200ms" : "outerHTML" }).then(() => {
        if (inQueue) setTimeout(nextInQueue, 260);
        const card = document.getElementById(`msgc-${id}`);       // same message drawn again as a phone card
        if (card) card.outerHTML = '<p class="text-sm text-slate-600">✓ Marked sent.</p>';
      }).catch(() => {});
      const row = document.getElementById(`msg-${id}`) || document.getElementById(`msgc-${id}`);
      if (!row) setTimeout(() => location.reload(), 300);
    }
  }, 300);
});

// ---------- registration / edit form (FR-2.2 – 2.8, FR-14.1) ----------
const ALL_PROCESS = ["medical", "skill_test", "mofa", "vfs", "stamping", "contract", "emigration", "ticket"];
const LABELS = { medical: "GAMCA Medical", skill_test: "Skill Test", mofa: "MOFA", vfs: "VFS Appointment", stamping: "Visa stamping",
  contract: "Agreement", emigration: "Emigration", ticket: "Ticket", umrah: "Umrah package", family: "Family visit details" };
let undoState = null, undoTimer = null;

function regForm(el) { return el && el.closest("[data-reg-form]"); }
function sectionOf(form, key) { return $(`[data-section="${key}"]`, form); }
function boxOf(form, key) { return $(`[data-svc="${key}"]`, form); }
function sectionHasData(sec) {
  // a dropdown still on its first option (e.g. "Booked through: Akbar Travels") is not something typed
  return $$("input, select", sec).some((i) => !i.hasAttribute("data-cost") && i.value && i.value !== "Pending"
    && !(i.tagName === "SELECT" && i.selectedIndex === 0));
}

// which sections should be visible, from the checkboxes + visa type + ECR
function refreshSections(form) {
  const all = $("[data-all-process]", form).checked;
  const type = ($("[data-visa-type]:checked", form) || {}).value;
  const ecr = ($("[data-ecr]:checked", form) || $("select[data-ecr]", form) || {}).value;
  const on = new Set();
  $$("[data-svc]", form).forEach((b) => { if (b.checked) on.add(b.dataset.svc); });
  if (all) ["stamping", "emigration"].forEach((k) => on.add(k));
  // agreement (contract): only for a company sponsor (known once the visa is attached) – common/stages.py auto_services
  // ("keep": no visa yet and the file already has the stage – it stays until the sponsor is known)
  if (type === "work" && (form.dataset.sponsor === "Company" || form.dataset.sponsor === "keep")) on.add("contract"); else on.delete("contract");
  if (ecr !== "ECR") on.delete("emigration");
  // same rule as common/stages.py auto_services: stamping follows VFS, ECR needs emigration before the ticket
  if (type === "work" && on.has("vfs")) on.add("stamping");
  if (type === "work" && ecr === "ECR" && (on.has("stamping") || on.has("ticket"))) on.add("emigration");
  if (type === "umrah" || type === "family") on.add(type);
  $$("input[name=locked_svc]", form).forEach((i) => on.add(i.value));
  $$("[data-section]", form).forEach((s) => { s.hidden = !on.has(s.dataset.section); });
  $$("[data-cost-row]", form).forEach((r) => { r.hidden = !on.has(r.dataset.costRow); });   // costs sit in 3. Package
  // service charge parts follow the services too; a part with an amount stays in view (common/money.py SC_PART_FOR)
  $$("[data-sc-for]", form).forEach((d) => {
    const w = d.dataset.scFor, box = $("input", d);
    d.hidden = !(w === "always" || (w === "nonwork" ? type !== "work" : on.has(w)) || (box && box.value));
  });
  updateTotals(form);
}

function syncAllProcess(form) {
  const allBox = $("[data-all-process]", form);
  allBox.checked = ["medical", "skill_test", "mofa", "vfs", "ticket"].every((k) => boxOf(form, k).checked);  // FR-2.8
}

function showUndo(form, text, restore) {
  const bar = $("[data-undo-bar]", form);
  undoState = restore;
  $("[data-undo-text]", bar).textContent = text;
  bar.hidden = false;
  clearTimeout(undoTimer);
  undoTimer = setTimeout(() => { bar.hidden = true; undoState = null; }, 10000);   // FR-2.5: 10 seconds
}

// a service's fields = its section + its cost line in 3. Package
function fieldsOf(sec) {
  const form = sec && sec.closest("form");
  const row = form && sec.dataset.section ? $$('[data-cost-row="' + sec.dataset.section + '"] input', form) : [];
  return $$("input, select", sec).concat(row);
}
function snapshot(sec) { return fieldsOf(sec).map((i) => [i, i.value]); }
function clearSection(sec) { fieldsOf(sec).forEach((i) => { i.value = i.tagName === "SELECT" ? (i.options[0] || {}).value || "" : ""; }); }

document.addEventListener("change", (e) => {
  const form = regForm(e.target);
  if (!form) return;
  const t = e.target;

  if (t.matches("[data-svc]")) {
    const key = t.dataset.svc, sec = sectionOf(form, key);
    if (!t.checked && sec && sectionHasData(sec)) {
      if (!window.confirm(`Remove ${LABELS[key]} details?`)) { t.checked = true; return; }
      const snap = snapshot(sec);
      clearSection(sec);
      showUndo(form, `${LABELS[key]} removed.`, () => { snap.forEach(([i, v]) => { i.value = v; }); t.checked = true; syncAllProcess(form); refreshSections(form); });
    }
    syncAllProcess(form);
    refreshSections(form);
  }

  if (t.matches("[data-all-process]")) {
    const keys = ALL_PROCESS;
    if (!t.checked) {
      const filled = keys.filter((k) => sectionOf(form, k) && !sectionOf(form, k).hidden && sectionHasData(sectionOf(form, k)));
      if (filled.length && !window.confirm("Remove all services? Details already filled in these sections will be deleted.")) { t.checked = true; return; }
      const snaps = keys.map((k) => [k, sectionOf(form, k) ? snapshot(sectionOf(form, k)) : []]);
      keys.forEach((k) => { if (boxOf(form, k)) boxOf(form, k).checked = false; if (sectionOf(form, k) && filled.includes(k)) clearSection(sectionOf(form, k)); });
      if (filled.length) showUndo(form, "All services removed.", () => {
        snaps.forEach(([k, s]) => s.forEach(([i, v]) => { i.value = v; }));
        keys.forEach((k) => { if (boxOf(form, k)) boxOf(form, k).checked = true; });
        t.checked = true; refreshSections(form);
      });
    } else {
      keys.forEach((k) => { const b = boxOf(form, k); if (b && !b.disabled) b.checked = true; });
    }
    refreshSections(form);
  }

  // visa type pre-ticks its usual services (FR-2.3)
  if (t.matches("[data-visa-type]")) {
    const defaults = JSON.parse(form.dataset.defaults || "{}")[t.value] || [];
    $$("[data-svc]", form).forEach((b) => { if (!b.disabled) b.checked = defaults.includes(b.dataset.svc); });
    syncAllProcess(form);
    refreshSections(form);
  }
  if (t.matches("[data-ecr]")) refreshSections(form);

  if (t.matches("[data-ref-select]")) $("[data-ref-new]", form).hidden = t.value !== "new";
});

document.addEventListener("input", (e) => {
  const form = regForm(e.target);
  if (form && (e.target.matches("[data-cost], [data-service-charge], [data-sc-part]"))) updateTotals(form);
});

document.addEventListener("click", (e) => {
  const reset = e.target.closest("[data-reset-section]");
  if (reset) {
    const form = regForm(reset), sec = sectionOf(form, reset.dataset.resetSection);
    if (sectionHasData(sec) && window.confirm(`Reset ${LABELS[reset.dataset.resetSection]}? The details in this section will be deleted.`)) {  // FR-2.7
      const snap = snapshot(sec);
      clearSection(sec);
      showUndo(form, `${LABELS[reset.dataset.resetSection]} reset.`, () => snap.forEach(([i, v]) => { i.value = v; }));
      updateTotals(form);
    }
  }
  if (e.target.closest("[data-undo]") && undoState) {
    undoState(); undoState = null;
    regForm(e.target).querySelector("[data-undo-bar]").hidden = true;
  }
});

const inr = (n) => "₹" + Math.round(n).toLocaleString("en-IN");
const numOf = (v) => Number(String(v || "").replace(/[^\d.]/g, "")) || 0;

function updateTotals(form) {
  let costs = 0;
  const keys = Array.from(new Set($$("[data-cost-row]:not([hidden])", form).map((r) => r.dataset.costRow)));
  keys.forEach((k) => {
    const sell = $("input[name='" + k + ".sell']", form), cost = $("input[name='" + k + ".cost']", form);
    costs += numOf(sell && sell.value ? sell.value : cost ? cost.value : 0);
  });
  // service charge = sum of its parts (Visa stamping, GAMCA fees, Skill test, Emigration, Others)
  const parts = $$("[data-sc-part]", form);
  const sc = parts.length ? parts.reduce((s, i) => s + numOf(i.value), 0) : numOf(($("[data-service-charge]", form) || {}).value);
  const gst = Number(form.dataset.gst || 0), cap = Number(form.dataset.cap || 0);
  const c = $("[data-costs]", form), t = $("[data-total]", form), w = $("[data-cap-warn]", form);
  const st = $("[data-sc-total]", form);
  if (st) st.textContent = inr(sc) + (gst ? " + GST " + gst + "% = " + inr(sc + (sc * gst) / 100) : "");
  if (c) c.textContent = inr(costs);
  if (t) t.textContent = inr(sc + (sc * gst) / 100 + costs);
  if (w) w.hidden = !(cap && sc > cap);
}

// first paint of a form (full load and after hx-boost swaps)
function initPage(root) {
  $$("[data-reg-form]", root).forEach((f) => refreshSections(f));
  $$("[data-ticket-form]", root).forEach((f) => ticketTotals(f));
}
document.addEventListener("DOMContentLoaded", () => initPage(document));
document.addEventListener("htmx:load", (e) => initPage(e.detail.elt));

// ---------- ticket desk: margin preview + passenger "use this customer" (FR-7.1, 7.3) ----------
function ticketTotals(form) {
  const cost = numOf(($("[name=cost_price]", form) || {}).value), sell = numOf(($("[name=selling_price]", form) || {}).value);
  const m = $("[data-margin]", form);
  if (m) m.textContent = inr(sell - cost);
}
document.addEventListener("input", (e) => { const f = e.target.closest("[data-ticket-form]"); if (f) ticketTotals(f); });
document.addEventListener("click", (e) => {
  const use = e.target.closest("[data-use-customer]");
  if (!use) return;
  const row = use.closest("[data-passenger]");
  if (!row) return;
  $("input[name=pax_customer_id]", row).value = use.dataset.useCustomer;
  $("[data-pax-linked]", row).textContent = `Linked to ${use.dataset.name} (existing customer)`;
  const first = $("input[name=pax_first]", row), last = $("input[name=pax_last]", row);
  if (first && !first.value) first.value = use.dataset.first || use.dataset.name;
  if (last && !last.value) last.value = use.dataset.last || "";
  use.closest("[id^=pax-lookup]").innerHTML = "";
});

// remove a passenger / flight row added with "+ Add"
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-remove-row]");
  if (btn) btn.closest(btn.dataset.removeRow).remove();
});

// recent search chip → put it back in the box and search again (FR-18.4)
document.addEventListener("click", (e) => {
  const chip = e.target.closest("[data-recent-search]");
  if (!chip) return;
  const box = document.getElementById("gsearch");
  box.value = chip.dataset.recentSearch;
  box.focus();
  box.dispatchEvent(new Event("input", { bubbles: true }));
});

// tabs that load a panel with htmx (dashboard Today / Tomorrow): move the highlight
document.addEventListener("click", (e) => {
  const tab = e.target.closest("[role=tab][hx-get]");
  if (!tab) return;
  tab.closest("[role=tablist]").querySelectorAll("[role=tab]").forEach((t) => t.setAttribute("aria-selected", t === tab ? "true" : "false"));
});

// ---------- app shell: "More" drawer, "New" sheet, header menus (phone + laptop) ----------
function openLayer(el) {
  if (!el) return;
  el.hidden = false;
  requestAnimationFrame(() => el.setAttribute("data-open", ""));
  document.documentElement.style.overflow = "hidden";
}
function closeLayers() {
  $$("[data-drawer], [data-sheet]").forEach((el) => {
    if (el.hidden) return;
    el.removeAttribute("data-open");
    setTimeout(() => { el.hidden = true; }, 200);
  });
  document.documentElement.style.overflow = "";
  $$("details[data-menu][open]").forEach((d) => d.removeAttribute("open"));
}
document.addEventListener("click", (e) => {
  if (e.target.closest("[data-open-drawer]")) { openLayer($("[data-drawer]")); return; }
  const sheet = e.target.closest("[data-open-sheet]");
  if (sheet) { openLayer($(`[data-sheet="${sheet.dataset.openSheet}"]`)); return; }
  if (e.target.closest("[data-close-overlay]")) closeLayers();
  $$("details[data-menu][open]").forEach((d) => { if (!d.contains(e.target)) d.removeAttribute("open"); });
});
document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeLayers(); });
// navigating away (hx-boost swaps the body) must never leave the page scroll-locked
document.addEventListener("htmx:beforeRequest", (e) => { if (e.detail.boosted) closeLayers(); });

// show / hide password on login
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-toggle-password]");
  if (!btn) return;
  const input = btn.parentElement.querySelector("[data-password]");
  const show = input.type === "password";
  input.type = show ? "text" : "password";
  btn.textContent = show ? "Hide" : "Show";
});

// login: warn when Caps Lock is on while typing the password
document.addEventListener("keyup", (e) => {
  if (!e.target.matches || !e.target.matches("[data-password]") || !e.getModifierState) return;
  const hint = e.target.closest("label") && e.target.closest("label").querySelector("[data-caps]");
  if (hint) hint.hidden = !e.getModifierState("CapsLock");
});

// a form button shows it is working while the request runs (slow networks: no double submits)
document.addEventListener("htmx:beforeRequest", (e) => {
  const form = e.detail.elt.closest && e.detail.elt.closest("form");
  if (form && e.detail.requestConfig && e.detail.requestConfig.verb !== "get") {
    $$("button[type=submit], button:not([type])", form).forEach((b) => { b.dataset.busy = "1"; b.disabled = true; });
  }
});
document.addEventListener("htmx:afterRequest", () => {
  $$("button[data-busy]").forEach((b) => { b.disabled = false; delete b.dataset.busy; });
});

// ---------- collapsible sidebar (laptop): button or "[" key; remembered per browser ----------
const sbMini = () => document.documentElement.classList.contains("sb-mini");
function syncSidebar() {
  const btn = $("[data-sb-toggle]");
  if (!btn) return;
  btn.setAttribute("aria-expanded", String(!sbMini()));
  const label = sbMini() ? "Expand menu" : "Collapse menu";
  btn.setAttribute("aria-label", label);
  btn.title = label + " ([)";
}
function toggleSidebar() {
  const mini = document.documentElement.classList.toggle("sb-mini");
  try { localStorage.setItem("sb-mini", mini ? "1" : "0"); } catch (_) {}
  hideTip();
  syncSidebar();
}
document.addEventListener("click", (e) => { if (e.target.closest("[data-sb-toggle]")) toggleSidebar(); });
document.addEventListener("keydown", (e) => {
  const typing = /^(INPUT|TEXTAREA|SELECT)$/.test(document.activeElement.tagName) || document.activeElement.isContentEditable;
  if (e.key === "[" && !typing && !e.ctrlKey && !e.metaKey && !e.altKey && $("[data-sidebar]")) toggleSidebar();
});
document.addEventListener("DOMContentLoaded", syncSidebar);
document.addEventListener("htmx:load", syncSidebar);

// Tooltip with the label next to each icon while the sidebar is collapsed (fixed, so the scrolling menu cannot clip it)
function hideTip() { const t = document.getElementById("sb-tip"); if (t) t.hidden = true; }
function showTip(el) {
  if (!sbMini() || !window.matchMedia("(min-width: 1024px)").matches) return;
  let t = document.getElementById("sb-tip");
  if (!t) { t = document.createElement("div"); t.id = "sb-tip"; t.className = "sb-tip"; t.setAttribute("role", "tooltip"); document.body.appendChild(t); }
  const r = el.getBoundingClientRect();
  t.textContent = el.dataset.tip;
  t.style.left = r.right + 10 + "px";
  t.style.top = r.top + r.height / 2 + "px";
  t.hidden = false;
}
for (const [on, off] of [["mouseover", "mouseout"], ["focusin", "focusout"]]) {
  document.addEventListener(on, (e) => { const el = e.target.closest("[data-sidebar] [data-tip]"); if (el) showTip(el); });
  document.addEventListener(off, (e) => { if (e.target.closest("[data-sidebar] [data-tip]")) hideTip(); });
}
document.addEventListener("htmx:beforeRequest", hideTip);

// ---------- website: filter the Skill test trade list (Services page) ----------
document.addEventListener("input", (e) => {
  const box = e.target.closest("[data-trade-search]");
  if (!box) return;
  const root = box.closest("[data-trades]");
  const q = box.value.trim().toLowerCase();
  let shown = 0;
  $$("[data-trade-group]", root).forEach((g) => {
    let inGroup = 0;
    $$("[data-trade]", g).forEach((row) => {
      const hit = !q || row.dataset.trade.includes(q);
      row.hidden = !hit;
      if (hit) inGroup++;
    });
    g.hidden = inGroup === 0;
    shown += inGroup;
  });
  const empty = $("[data-trade-empty]", root);
  if (empty) empty.hidden = shown > 0;
});

// ---------- website: reveal sections as they scroll into view ----------
// Only active when the inline <head> script set <html class="js-reveal"> (website pages, motion allowed).
// Children of [data-reveal-stagger] get a small rising delay so cards come in one after another.
let revealObserver = null;
function initReveal(root) {
  const html = document.documentElement;
  if (!html.classList.contains("js-reveal")) return;
  window.__reveal = true;
  if (!revealObserver) {
    revealObserver = new IntersectionObserver((entries) => {
      entries.forEach((en) => {
        if (en.isIntersecting) { en.target.classList.add("is-in"); revealObserver.unobserve(en.target); }
      });
    }, { rootMargin: "0px 0px -8% 0px", threshold: 0.08 });
  }
  $$("[data-reveal-stagger]", root).forEach((box) => {
    $$(":scope > [data-reveal], :scope > * > [data-reveal]", box).forEach((el, i) => {
      el.style.setProperty("--reveal-delay", Math.min(i, 8) * 90 + "ms");
    });
  });
  $$("[data-reveal]:not(.is-in)", root).forEach((el) => revealObserver.observe(el));
}
document.addEventListener("DOMContentLoaded", () => initReveal(document));
document.addEventListener("htmx:load", (e) => initReveal(e.target));

// ---------- photo uploads (profile + visa): shrink big phone photos, then show a preview ----------
// Phone cameras give 3–15 MB photos; the server takes 5 MB and nginx 6 MB, and slow networks choke on them.
// So the photo is redrawn in the browser at most `data-max-side` px as JPEG before the form is sent.
const PHOTO_LIMIT = 5 * 1024 * 1024;
async function shrinkPhoto(file, maxSide) {
  if (!file.type.startsWith("image/") || !window.createImageBitmap) return file;
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
    if (scale === 1 && file.size <= 900 * 1024) { bmp.close && bmp.close(); return file; }
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    bmp.close && bmp.close();
    const blob = await new Promise((done) => canvas.toBlob(done, "image/jpeg", 0.85));
    if (!blob || blob.size >= file.size) return file;
    return new File([blob], file.name.replace(/\.[^.]+$/, "") + ".jpg", { type: "image/jpeg", lastModified: Date.now() });
  } catch (_) {
    return file;            // e.g. HEIC on a browser that cannot read it – the server explains the error
  }
}
function kb(n) { return n >= 1024 * 1024 ? (n / 1024 / 1024).toFixed(1) + " MB" : Math.round(n / 1024) + " KB"; }

document.addEventListener("change", async (e) => {
  const input = e.target;
  if (!input.matches('input[type="file"][name="photo"]') || !input.files.length) return;
  const box = input.closest("[data-photo-field]") || input.parentElement;
  const note = $("[data-photo-note]", box);
  const form = input.form;
  const buttons = form ? $$('button[type="submit"]', form) : [];
  const original = input.files[0];
  const isPdf = original.type === "application/pdf" || /\.pdf$/i.test(original.name);
  if (note) { note.className = note.className.replace("text-red-700", "text-slate-500"); note.textContent = isPdf ? "Checking PDF…" : "Preparing photo…"; }
  buttons.forEach((b) => (b.disabled = true));

  const file = await shrinkPhoto(original, parseInt(input.dataset.maxSide || "1600", 10));
  if (file !== original && window.DataTransfer) {
    try { const dt = new DataTransfer(); dt.items.add(file); input.files = dt.files; } catch (_) {}
  }
  const sent = input.files[0];
  const saved = $('input[name="photo_saved"]', box);
  if (saved) saved.value = "";              // a new photo replaces the one kept from the last try

  const img = $("[data-photo-preview]", box);
  const pdfTile = $("[data-pdf-preview]", box);         // visa form only: a PDF shows a "PDF" tile instead
  if (pdfTile) pdfTile.hidden = !isPdf;
  if (img && isPdf) img.hidden = true;
  if (img && sent.type.startsWith("image/")) {
    if (img.dataset.blob) URL.revokeObjectURL(img.dataset.blob);
    img.dataset.blob = URL.createObjectURL(sent);
    img.src = img.dataset.blob;
    img.hidden = false;
    const ph = $("[data-photo-placeholder]", box);
    if (ph) ph.hidden = true;
  }
  const label = $("[data-photo-label]", box);
  if (label) label.textContent = isPdf ? "Change" : "Change photo";
  if (note) {
    if (sent.size > PHOTO_LIMIT) {
      note.className = note.className.replace("text-slate-500", "text-red-700");
      note.textContent = "This " + (isPdf ? "PDF" : "photo") + " is " + kb(sent.size) + " – please choose a smaller one (max 5 MB).";
    } else {
      note.textContent = (file !== original ? "Made smaller: " + kb(original.size) + " → " + kb(sent.size) : kb(sent.size)) + " · ready, press Save";
    }
  }
  buttons.forEach((b) => (b.disabled = false));
});

// ---------- simple tabs that switch in the page (dashboard Today / Tomorrow – both lists are already loaded) ----------
document.addEventListener("click", (e) => {
  const tab = e.target.closest("[data-tabs] [data-tab]");
  if (!tab) return;
  const box = tab.closest("section") || document;
  $$("[data-tabs] [data-tab]", box).forEach((t) => t.setAttribute("aria-selected", t === tab ? "true" : "false"));
  $$("[data-tab-panel]", box).forEach((p) => { p.hidden = p.dataset.tabPanel !== tab.dataset.tab; });
});

// ---------- registration: Visa card (work visa only), "+ New visa" shows its boxes ----------
document.addEventListener("change", (e) => {
  const pick = e.target.closest("select[data-visa-pick]");
  if (pick) { const box = $("[data-new-visa]", pick.form); if (box) box.hidden = pick.value !== "new"; }
  const type = e.target.closest("[data-visa-type]");
  if (type && type.form) $$("[data-work-only]", type.form).forEach((s) => { s.hidden = type.value !== "work"; });
  // file number: work visa → file register, others → ticket register (the suggested number follows the type)
  const serial = type && type.form && $("input[data-serial]", type.form);
  if (serial) {
    const next = type.value === "work" ? serial.dataset.nextFile : serial.dataset.nextTicket;
    if (serial.value === serial.dataset.nextFile || serial.value === serial.dataset.nextTicket || !serial.value) serial.value = next;
    const hint = $("[data-serial-hint]", type.form), nx = $("[data-serial-next]", type.form);
    if (hint) hint.textContent = type.value === "work" ? "File register" : "Ticket register";
    if (nx) nx.textContent = next;
  }
});

// ---------- ticket stage: "Booked through" = Other shows a box for the name ----------
document.addEventListener("change", (e) => {
  const sel = e.target.closest("select[name='ticket.supplier']");
  if (!sel) return;
  const scope = sel.closest("[data-section], form") || document;
  const box = $("[data-supplier-other]", scope);
  if (box) box.hidden = sel.value !== "Other";
});

// ---------- passport scan: the reader (static/js/passport-scan.js + OCR library) loads only on the first click ----------
document.addEventListener("click", (e) => {
  const btn = e.target.closest("[data-pp-scan]");
  const dlg = btn && document.getElementById("pp-scan");
  if (!dlg) return;
  if (window.ppScan) { window.ppScan.open(btn); return; }
  btn.disabled = true;
  const s = document.createElement("script");
  s.src = dlg.dataset.src;
  s.onload = () => { btn.disabled = false; if (window.ppScan) window.ppScan.open(btn); };
  s.onerror = () => { btn.disabled = false; s.remove(); alert("Could not load the passport reader – check the internet and try again."); };
  document.head.appendChild(s);
});

// ---------- customer forms: PIN code fills district + state (routes/pincode.py, India Post data, cached) ----------
// The PIN fills the district / state of its own block: a ticket passenger row ([data-address-scope]) or the form.
document.addEventListener("input", async (e) => {
  const input = e.target.closest("input[data-pin]");
  if (!input) return;
  const pin = input.value.replace(/\D/g, "");
  if (pin.length !== 6 || pin === input.dataset.lastPin) return;
  input.dataset.lastPin = pin;
  const scope = input.closest("[data-address-scope]") || input.form;
  const label = input.closest("label");
  const hint = label && $$("span", label).find((s) => s.classList.contains("text-xs"));
  if (hint) { hint.dataset.text = hint.dataset.text || hint.textContent; hint.textContent = "Finding district…"; }
  let data = { found: false };
  try { data = await (await fetch("/app/pincode?pin=" + pin, { headers: { Accept: "application/json" } })).json(); } catch (_) {}
  if (pin !== input.value.replace(/\D/g, "")) return;        // the user typed another PIN meanwhile
  if (!data.found) { if (hint) hint.textContent = "PIN not found – please type district and state."; return; }
  const district = scope && $('input[name$="district"]', scope);
  const state = scope && $('select[name$="state"]', scope);
  if (district) district.value = data.district;
  if (state) {
    let opt = [...state.options].find((o) => o.value.toLowerCase() === data.state.toLowerCase());
    if (!opt) { opt = new Option(data.state, data.state); state.add(opt, state.options[state.options.length - 1]); }
    state.value = opt.value;
  }
  if (hint) hint.textContent = "✓ " + data.district + ", " + data.state + " (from PIN)";
});

// ---------- registration: Profession fills the Skill test trade (with its test code) ----------
document.addEventListener("input", (e) => {
  const prof = e.target.closest("input[data-profession]");
  const form = prof && prof.form;
  if (form) {
    const trade = form.elements["skill_test.trade"];
    const name = prof.value.trim().toLowerCase();
    const match = name && $$("#skill-trades option").find((o) => o.value.toLowerCase().startsWith(name + " – "));
    if (trade && match && (!trade.value || trade.dataset.auto === "1")) {
      trade.value = match.value;
      trade.dataset.auto = "1";               // filled by us – a later profession change may replace it
    }
    return;
  }
  // the user typed in the trade box themself – stop replacing it from the profession
  if (e.target.matches && e.target.matches('input[name="skill_test.trade"]') && e.isTrusted) delete e.target.dataset.auto;
});

// ---------- ticket desk: full airport name under From / To, airline name under Flight no. ----------
// Names come from common/airports.py (JSON in the form). The server does the same lookup when saving.
let airportNames = null, airlineNames = null;
function jsonFrom(id) { try { return JSON.parse(document.getElementById(id).textContent); } catch (_) { return {}; } }
document.addEventListener("input", (e) => {
  const box = e.target.closest("input[data-airport], input[data-flight-no]");
  if (!box) return;
  if (box.matches("[data-airport]")) {
    airportNames = airportNames || jsonFrom("airport-names");
    const t = box.value.trim();
    const head = t.split(/[\s–-]/)[0].toUpperCase();
    let code = airportNames[head] ? head : "";
    if (!code && t.length >= 3) {          // a city name typed instead of the code
      code = Object.keys(airportNames).find((k) => airportNames[k][0].toLowerCase().startsWith(t.toLowerCase())) || "";
    }
    const out = $("[data-airport-name]", box.closest("label"));
    const a = airportNames[code];
    if (out) out.textContent = a ? (code !== head ? code + " · " : "") + a[0] + " – " + a[1] + ", " + a[2] : (t.length >= 3 ? "Not in the list – the code is kept as typed" : "");
  } else {
    airlineNames = airlineNames || jsonFrom("airline-names");
    const s = box.value.toUpperCase().replace(/[^A-Z0-9]/g, "");
    const out = $("[data-airline-name]", box.closest("label"));
    if (out) out.textContent = s.length >= 3 ? (airlineNames[s.slice(0, 2)] || "Airline code " + s.slice(0, 2)) : "";
  }
});

// ---------- inputs with a suggestion list (Skill test trade): open the list on click, not only on typing ----------
document.addEventListener("click", (e) => {
  const input = e.target.closest("input[data-picker][list]");
  if (input && !input.value && typeof input.showPicker === "function") {
    try { input.showPicker(); } catch (_) {}
  }
});

// ---------- website hero slider: the photo behind the heading changes every 4 s ----------
// Text and buttons stay put; only [data-slide] pictures cross-fade. Photos 2+ load after the page has loaded.
// Keeps running under the mouse (the mouse sits on the big hero most of the time); waits only in a hidden tab.
function initHeroSlider(root) {
  const box = root.querySelector ? root.querySelector("[data-hero-slider]:not([data-ready])") : null;
  if (!box) return;
  box.dataset.ready = "1";
  const slides = $$("[data-slide]", box), dots = $$("[data-hero-dot]"), hero = box.parentElement;
  const label = $("[data-hero-label]"), text = $("[data-hero-text]");
  let now = 0, timer = null;
  const load = (pic) => $$("[data-srcset]", pic).forEach((el) => { el.srcset = el.dataset.srcset; el.removeAttribute("data-srcset"); });
  function show(i) {
    now = (i + slides.length) % slides.length;
    load(slides[now]); load(slides[(now + 1) % slides.length]);           // the next one is ready before its turn
    slides.forEach((s, k) => { s.classList.toggle("opacity-100", k === now); s.classList.toggle("opacity-0", k !== now); });
    dots.forEach((d, k) => {
      const on = k === now, bar = d.firstElementChild;
      d.toggleAttribute("aria-current", on);
      bar.classList.toggle("w-6", on); bar.classList.toggle("bg-brand-orange", on);
      bar.classList.toggle("w-2", !on); bar.classList.toggle("bg-white/50", !on);
    });
    if (label) { label.href = dots[now].dataset.href; text.textContent = dots[now].dataset.label; }
  }
  function start() {
    clearInterval(timer);
    timer = setInterval(() => {
      if (!document.contains(box)) clearInterval(timer);            // left the home page (hx-boost swap)
      else if (!document.hidden) show(now + 1);
    }, 4000);
  }
  dots.forEach((d) => d.addEventListener("click", () => { show(+d.dataset.heroDot); start(); }));
  let x0 = null;                                                         // swipe on phones
  hero.addEventListener("touchstart", (e) => { x0 = e.touches[0].clientX; }, { passive: true });
  hero.addEventListener("touchend", (e) => {
    if (x0 === null) return;
    const dx = e.changedTouches[0].clientX - x0; x0 = null;
    if (Math.abs(dx) > 50) { show(now + (dx < 0 ? 1 : -1)); start(); }
  }, { passive: true });
  const go = () => { load(slides[1]); start(); };
  if (document.readyState === "complete") go(); else window.addEventListener("load", go, { once: true });
}
document.addEventListener("DOMContentLoaded", () => initHeroSlider(document));
document.addEventListener("htmx:load", (e) => initHeroSlider(e.detail.elt));

// ---------- toasts: small "✓ Saved" at the bottom, gone after a few seconds ----------
// From the server: HX-Trigger {"toast": "Saved"} on HTMX answers, or flash() in the session after a redirect
// (rendered as data-flash on #toasts). From JS: toast("text", "error").
function toast(text, tone, action) {
  const box = document.getElementById("toasts");
  if (!box || !text) return;
  const el = document.createElement("div");
  el.setAttribute("role", tone === "error" ? "alert" : "status");
  el.className = "toast " + (tone === "error" ? "toast-error" : "toast-ok");
  el.textContent = (tone === "error" ? "⚠ " : "✓ ") + text;
  if (action) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "toast-btn"; b.textContent = action.label;
    b.addEventListener("click", () => { el.remove(); action.run(); });
    el.appendChild(b);
  }
  box.appendChild(el);
  setTimeout(() => { el.classList.add("toast-out"); setTimeout(() => el.remove(), 300); }, tone === "error" ? 7000 : 3200);
}
document.addEventListener("toast", (e) => toast(e.detail && e.detail.value));
function showFlash() {
  const box = document.getElementById("toasts");
  if (box && box.dataset.flash) { toast(box.dataset.flash); box.dataset.flash = ""; }
}
document.addEventListener("DOMContentLoaded", showFlash);
document.addEventListener("htmx:afterSettle", showFlash);

// ---------- slow or no internet: say so instead of a button that seems to do nothing ----------
if (window.htmx) htmx.config.timeout = 25000;    // a request that hangs on a weak network ends with a message, not forever

// new content swapped into the page fades up (rows, panels, pop-ups) – a class, so it is clickable at once
document.addEventListener("htmx:load", (e) => {
  const el = e.detail.elt;
  if (!el.classList || el.id === "main" || !el.closest("#main, #modal")) return;
  el.classList.add("fx-in");
  el.addEventListener("animationend", () => el.classList.remove("fx-in"), { once: true });
});
function netProblem(e, text) {
  const cfg = e.detail.requestConfig || {};
  const path = (e.detail.pathInfo && e.detail.pathInfo.requestPath) || "";
  if (cfg.verb === "get" && path) {
    // a page or list that did not load: offer to try again
    toast(text, "error", { label: "Retry", run: () => (cfg.boosted ? (location.href = path) : htmx.ajax("GET", path, { source: e.detail.elt, target: cfg.target })) });
  } else {
    toast(text + " Nothing was saved – press the button again.", "error");
  }
}
document.addEventListener("htmx:sendError", (e) => netProblem(e, navigator.onLine === false ? "No internet." : "Could not reach the server – internet slow?"));
document.addEventListener("htmx:timeout", (e) => netProblem(e, "Internet is slow – the server did not answer in time."));
document.addEventListener("htmx:responseError", (e) => {
  const s = e.detail.xhr ? e.detail.xhr.status : 0;
  const text = { 403: "You are not allowed to do this.", 404: "Not found – it may have been deleted.", 413: "File too large (max 5 MB).",
                 401: "Logged out – please log in again." }[s] || "Something went wrong on the server (error " + s + "). Try again.";
  if (s === 401) { location.href = "/login"; return; }
  toast(text, "error");
});
function syncOnline() {
  const bar = document.getElementById("offline-bar");
  if (bar) bar.hidden = navigator.onLine !== false;
}
window.addEventListener("online", () => { syncOnline(); toast("Back online"); });
window.addEventListener("offline", syncOnline);
document.addEventListener("DOMContentLoaded", syncOnline);

// ---------- date of birth typed as numbers (customer login): 28011999 → 28/01/1999, no calendar ----------
document.addEventListener("input", (e) => {
  const el = e.target;
  if (!el.matches || !el.matches("input[data-dob]")) return;
  const d = el.value.replace(/\D/g, "").slice(0, 8);
  // "/" appears right after the day and the month; while deleting it is not added back (so Backspace never gets stuck)
  const back = (e.inputType || "").startsWith("delete");
  let v = d.slice(0, 2);
  if (d.length > 2 || (d.length === 2 && !back)) v += "/";
  v += d.slice(2, 4);
  if (d.length > 4 || (d.length === 4 && !back)) v += "/";
  el.value = v + d.slice(4);
});

// ---------- a <select data-fill="#box"> puts the chosen option's data-text into the box (festival greeting) ----------
document.addEventListener("change", (e) => {
  const sel = e.target.closest && e.target.closest("select[data-fill]");
  if (!sel) return;
  const box = document.querySelector(sel.dataset.fill), opt = sel.selectedOptions[0];
  if (box && opt && opt.dataset.text) { box.value = opt.dataset.text; box.focus(); }
});

// ---------- after a payment in the pop-up (money-changed) or a date that moves warnings (page-changed):
// the page behind reloads its #main (balance, received, lists, alerts) ----------
["money-changed", "page-changed"].forEach((ev) => document.addEventListener(ev, () => {
  if (!document.getElementById("main")) return;
  htmx.ajax("GET", location.pathname + location.search, { target: "#main", select: "#main", swap: "outerHTML", headers: { "HX-Boosted": "true" } });
}));

// ---------- live badges: WhatsApp to send / new enquiries, every minute while the tab is open ----------
function setBadges(c) {
  $$("[data-badge]").forEach((b) => {
    const n = c[b.dataset.badge];
    if (n === undefined) return;
    if (String(n) !== b.textContent.trim() && n > Number(b.textContent || 0)) {
      b.classList.remove("badge-pop"); void b.offsetWidth; b.classList.add("badge-pop");     // a new one came in
    }
    b.textContent = n; b.hidden = !n;
  });
}
async function pollBadges() {
  if (document.visibilityState !== "visible" || !document.querySelector("[data-badge]")) return;
  try {
    const r = await fetch("/app/nav-counts", { headers: { Accept: "application/json" }, credentials: "same-origin" });
    if (r.ok) setBadges(await r.json());
  } catch (_) { /* offline – the bar already says so */ }
}
setInterval(pollBadges, 60000);
document.addEventListener("visibilitychange", pollBadges);

// ---------- WhatsApp To-send list: a message marked sent / skipped fades away, the next one is ready ----------
function nextInQueue() {
  const next = document.querySelector("[data-queue-item]:not(.htmx-swapping)");
  pollBadges();
  if (!next) {                     // this page is done: bring the next messages (or "All messages sent")
    if (document.getElementById("rows")) htmx.ajax("GET", location.pathname + location.search, { target: "#rows" });
    return;
  }
  $$(".queue-next").forEach((x) => x.classList.remove("queue-next"));
  next.classList.add("queue-next");
  next.scrollIntoView({ block: "nearest", behavior: "smooth" });
  const send = next.querySelector("[data-wa-open]");
  if (send) send.focus({ preventScroll: true });
}
document.addEventListener("htmx:afterRequest", (e) => {
  if (e.detail.successful && e.detail.elt.matches && e.detail.elt.matches("[data-queue-btn]")) setTimeout(nextInQueue, 260);
});

// quick edit on the file page: Esc = Cancel
document.addEventListener("keydown", (e) => {
  if (e.key !== "Escape" || $("[data-modal]")) return;
  const form = (e.target.closest && e.target.closest("[data-inline] form")) || $("[data-inline] form");
  const cancel = form && form.querySelector("[data-inline-cancel]");
  if (cancel) { e.preventDefault(); cancel.click(); }
});

// ---------- installable app (PWA): service worker + "Install NTS app" in the More menu ----------
if ("serviceWorker" in navigator && location.pathname.startsWith("/app")) {
  window.addEventListener("load", () => navigator.serviceWorker.register("/sw.js").catch(() => {}));
}
let installPrompt = null;
window.addEventListener("beforeinstallprompt", (e) => {
  e.preventDefault(); installPrompt = e;
  $$("[data-install]").forEach((b) => { b.hidden = false; });
});
document.addEventListener("click", async (e) => {
  if (!e.target.closest("[data-install]") || !installPrompt) return;
  installPrompt.prompt();
  await installPrompt.userChoice;
  installPrompt = null;
  $$("[data-install]").forEach((b) => { b.hidden = true; });
});
window.addEventListener("appinstalled", () => toast("NTS app installed – open it from the home screen"));
document.addEventListener("htmx:load", () => { if (installPrompt) $$("[data-install]").forEach((b) => { b.hidden = false; }); });
