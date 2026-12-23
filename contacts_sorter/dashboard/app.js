// Contacts sorter dashboard. Plain JS, no build step, talks only to 127.0.0.1.
(() => {
  const $ = (id) => document.getElementById(id);
  const PALETTE = ["#d1495b", "#e07a5f", "#3d7dd8", "#2a9d8f", "#5b8c5a", "#7b4fc9", "#c9a227", "#b5838d",
                   "#4c78a8", "#e76f51", "#6a994e", "#8d99ae", "#bc4b9b", "#3a8fb7", "#9c6644", "#5e60ce"];
  const reduceMotion = matchMedia("(prefers-reduced-motion: reduce)").matches;
  const params = new URLSearchParams(location.search);
  const slow = Number(params.get("d") || 1);       // ?d=3 slows the animation for screen recording

  let allCats = [], cats = [], catEl = {}, people = {}, labels = {};
  let ann = {}, events = [], evIds = {}, strength = {}, topSet = new Set();
  let changes = null, newSet = new Set(), views = [], mergedParts = {};     // your tags, notes, follow-ups; possible events
  let runId = -1, seq = 0, polling = false, finished = false, queue = [], doneEvent = null, mode = "real";

  // ---------- theme ----------
  const setTheme = (t) => {
    document.documentElement.dataset.theme = t; localStorage.setItem("cs-theme", t);
    $("theme").textContent = t === "dark" ? "\u2600" : "\u263e";
    $("theme").setAttribute("aria-label", t === "dark" ? "Switch to light mode" : "Switch to dark mode");
  };
  setTheme(localStorage.getItem("cs-theme") || (matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"));
  $("theme").onclick = () => setTheme(document.documentElement.dataset.theme === "dark" ? "light" : "dark");

  // ---------- helpers ----------
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function toast(msg) {
    const t = $("toast"); t.textContent = msg; t.classList.add("on");
    clearTimeout(toast.t); toast.t = setTimeout(() => t.classList.remove("on"), 2600);
  }
  function pill(text, cls) { $("pilltext").textContent = text; $("pill").className = "pill " + (cls || ""); }
  async function api(path, body) {
    const r = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || r.statusText);
    return j;
  }
  const srcName = { linkedin: "LinkedIn", google: "Google", phone: "Phone", outlook: "Outlook", telegram: "Telegram", facebook: "Facebook" };
  const PERSONAL = new Set(["google", "phone", "outlook", "telegram", "facebook"]);  // model.PERSONAL_SOURCES
  const srcClass = (p) => p.sources.length > 1 ? "both" : (p.sources[0] === "linkedin" ? "li" : "go");
  const initials = (n) => (n || "?").split(/\s+/).filter(Boolean).slice(0, 2).map((w) => w[0]).join("").toUpperCase();
  const byText = { rules: "rule", claude: "Claude", local: "local AI", you: "you", none: "" };

  // ---------- building the board ----------
  function buildCats() {
    const box = $("cats"); box.textContent = ""; catEl = {};
    cats.forEach((c, i) => {
      const col = el("div", "cat");
      col.style.setProperty("--c", c.key === "unsorted" ? "var(--muted)" : PALETTE[i % PALETTE.length]);
      const h = el("div", "col-h"); h.append(el("span", "", c.label)); const n = el("em", "", "0"); h.append(n);
      const rule = el("div", "rule", c.rule); rule.title = c.rule;
      const list = el("div", "chips"); const empty = el("div", "empty", "Nothing yet");
      col.append(h, rule, list, empty); box.append(col);
      catEl[c.key] = { col, list, n, empty };
    });
  }

  // Rendering model: data lives in plain arrays; the page only ever holds a few hundred
  // chips (the first PAGE of each column and of Incoming), so 15,000 contacts stay fast.
  const PAGE = 40, POOL_PAGE = 60, MAX_FLY = 6;
  let catIds = {}, limit = {}, pool = [], poolSet = new Set(), hay = {}, tally = {};
  let dirty = new Set(), renderTimer = null;

  function makeChip(p) {
    const c = el("div", "chip"); c.dataset.id = p.id;
    const av = el("span", "av " + srcClass(p), initials(p.name));
    const t = el("span", "t"); t.append(el("div", "n", p.name || "(no name)"));
    t.append(el("div", "s", [p.title, p.company, p.job_remembered && p.job_as_of ? "as of " + p.job_as_of.slice(0, 4) : ""].filter(Boolean).join(" · ") || (p.sources.includes("linkedin") ? "LinkedIn" : srcName[p.sources[0]] || "Phone")));
    c.append(av, t);
    c.onclick = () => openDrawer(p.id);
    c.title = p.name;
    const lab = labels[p.id];
    if (lab) {
      const cf = el("span", "cf " + lab.confidence); cf.title = lab.confidence + " confidence"; c.append(cf);
      if (byText[lab.by]) c.append(el("span", "by", byText[lab.by]));
    }
    return c;
  }

  function resetTally() { tally = { labelled: 0, sorted: 0, rules: 0, claude: 0, unsorted: 0 }; }
  function tallyAdd(lab, sign) {
    tally.labelled += sign;
    if (lab.primary === "unsorted") tally.unsorted += sign;
    else { tally.sorted += sign; if (lab.by === "rules") tally.rules += sign; if (lab.by === "claude" || lab.by === "local") tally.claude += sign; }
  }

  function resetBoard(list) {
    people = {}; labels = {}; queue = []; finished = false; doneEvent = null; hay = {};
    // LinkedIn contacts get the professional set, phone contacts the personal set.
    const kinds = new Set();
    for (const p of list) { if (p.sources.includes("linkedin")) kinds.add("linkedin"); if (p.sources.some((x) => PERSONAL.has(x))) kinds.add("phone"); }
    cats = allCats.filter((c) => !c.sources || !kinds.size || c.sources.some((k) => kinds.has(k)));
    $("tagFilter").value = ""; clearFilter();
    catIds = {}; limit = {}; pool = []; poolSet = new Set(); resetTally();
    buildCats(); document.querySelector(".board").classList.remove("solo");
    for (const c of cats) { catIds[c.key] = []; limit[c.key] = PAGE; }
    limit.__pool = POOL_PAGE;
    for (const p of list) {
      people[p.id] = p; pool.push(p.id); poolSet.add(p.id);
      hay[p.id] = [p.name, p.company, p.title].join(" ").toLowerCase();
    }
    dirty = new Set(["__pool", ...Object.keys(catIds)]);
    render(); counts();
  }

  const fmt = (n) => n.toLocaleString();
  function counts() {
    const total = poolSet.size + tally.labelled;
    $("kTotal").textContent = fmt(total);
    $("kSorted").textContent = fmt(tally.sorted);
    $("kPct").textContent = total ? Math.round((100 * tally.sorted) / total) + "% of contacts" : " ";
    $("kRules").textContent = fmt(tally.rules);
    $("kClaude").textContent = fmt(tally.claude);
    $("kUnsorted").textContent = fmt(tally.unsorted);
    $("poolN").textContent = fmt(poolSet.size);
    const pct = total ? (100 * tally.labelled) / total : 0;
    $("bar").style.width = pct + "%";
    $("progText").textContent = total
      ? `${fmt(tally.labelled)} of ${fmt(total)} contacts processed (${Math.floor(pct)}%)`
      : "";
    for (const k in catEl) catEl[k].n.textContent = fmt(catIds[k].length);
  }

  // ---------- filter + render ----------
  // read the filter inputs once per pass, not once per contact (14k contacts x 3 DOM reads per keystroke)
  let F = { q: "", low: false, tag: "" };
  const readFilter = () => { F = { q: $("search").value.trim().toLowerCase(), low: $("lowOnly").checked, tag: $("tagFilter").value }; };
  function matches(id) {
    if (F.q && !hay[id].includes(F.q)) return false;
    if (F.low && (!labels[id] || labels[id].confidence !== "low")) return false;
    if (F.tag && !tagMatch(id, F.tag)) return false;
    return true;
  }

  // remove every option group but keep the first "All" option (length = 1 leaves empty groups)
  const clearFilter = () => { const sel = $("tagFilter"); while (sel.children.length > 1) sel.lastChild.remove(); };
  const today = () => new Date().toISOString().slice(0, 10);
  function tagMatch(id, f) {
    const a = ann[id] || {};
    if (f.startsWith("u:")) return (a.tags || []).includes(f.slice(2));
    if (f.startsWith("e:")) return !!(evIds[f.slice(2)] && evIds[f.slice(2)].has(id));
    if (f === "c:new") return newSet.has(id);
    if (f === "c:changed") return !!(changes && changes.changed[id]);
    if (f === "s:top") return topSet.has(id);
    if (f === "s:any") return !!strength[id];
    if (f === "n:has") return !!a.note;
    if (f === "n:due") return !!a.follow_up && a.follow_up <= today();
    if (f === "n:later") return !!a.follow_up && a.follow_up > today();
    return !!(labels[id] && (labels[id].tags || []).includes(f));
  }

  function fill(list, ids, max, key) {
    // newest first for categories; arrival order for the pool
    list.textContent = "";
    let shown = 0, matched = 0;
    const frag = document.createDocumentFragment();
    for (const id of ids) {
      if (!matches(id)) continue;
      matched++;
      if (shown < max) { frag.append(makeChip(people[id])); shown++; }
    }
    list.append(frag);
    if (matched > shown) {
      const more = el("button", "more", `Show ${fmt(Math.min(PAGE, matched - shown))} more of ${fmt(matched - shown)}`);
      more.onclick = () => { limit[key] += key === "__pool" ? POOL_PAGE : PAGE * 2; dirty.add(key); render(); };
      list.append(more);
    }
    return matched;
  }

  function render() {
    renderTimer = null;
    readFilter();
    for (const k of dirty) {
      if (k === "__pool") {
        const ids = pool.filter((id) => poolSet.has(id));
        pool = ids;                                   // compact once in a while
        fill($("pool"), ids, limit.__pool, "__pool");
      } else if (catEl[k]) {
        const ids = catIds[k];
        const rev = []; for (let i = ids.length - 1; i >= 0; i--) rev.push(ids[i]);
        const n = fill(catEl[k].list, rev, limit[k], k);
        catEl[k].empty.hidden = n > 0 || ids.length > 0;
      }
    }
    dirty.clear();
  }
  function scheduleRender() { if (!renderTimer) renderTimer = setTimeout(render, 180); }

  // ---------- placing + animation ----------
  let flying = 0;
  function fly(id, target) {
    const src = $("pool").querySelector(`.chip[data-id="${CSS.escape(id)}"]`);
    if (!src || reduceMotion || flying >= MAX_FLY) return;
    const from = src.getBoundingClientRect();
    const to = target.list.getBoundingClientRect();
    if (from.bottom < 0 || from.top > innerHeight || to.bottom < 0 || to.top > innerHeight) return;
    const g = src.cloneNode(true); flying++;
    Object.assign(g.style, { left: from.left + "px", top: from.top + "px", width: from.width + "px" });
    g.style.transitionDuration = 0.55 * slow + "s";
    $("fly").append(g); src.classList.add("ghosted");
    requestAnimationFrame(() => requestAnimationFrame(() => {
      g.style.transform = `translate(${to.left + 8 - from.left}px, ${to.top + 4 - from.top}px)`;
      g.style.opacity = "0.4";
    }));
    let ended = false;
    const end = () => { if (ended) return; ended = true; g.remove(); flying--; };
    g.addEventListener("transitionend", end, { once: true });
    setTimeout(end, 900 * slow);
    target.col.classList.add("flash"); clearTimeout(target.t);
    target.t = setTimeout(() => target.col.classList.remove("flash"), 350);
  }

  function place(id, lab, animate) {
    if (!people[id]) return;
    const target = catEl[lab.primary] ? lab.primary : "unsorted";
    const old = labels[id];
    if (old) {
      tallyAdd(old, -1);
      const arr = catIds[catEl[old.primary] ? old.primary : "unsorted"]; const i = arr.lastIndexOf(id);
      if (i >= 0) arr.splice(i, 1);
      dirty.add(catEl[old.primary] ? old.primary : "unsorted");
    }
    if (animate) fly(id, catEl[target]);
    labels[id] = lab; tallyAdd(lab, 1);
    catIds[target].push(id);
    if (poolSet.delete(id)) dirty.add("__pool");
    dirty.add(target);
  }

  setInterval(() => {
    if (!queue.length) {
      if (doneEvent && !finished && !renderTimer) finish(doneEvent);
      return;
    }
    // Large runs: place everything in a few ticks; only a handful of chips actually fly.
    const k = Math.min(queue.length, Math.max(1, Math.ceil(queue.length / (12 * slow))));
    for (let i = 0; i < k; i++) { const [id, lab] = queue.shift(); place(id, lab, true); }
    counts(); scheduleRender();
  }, 90 * slow);

  // filters re-render every column once
  const refilter = () => { for (const k in catIds) { dirty.add(k); limit[k] = PAGE; } dirty.add("__pool"); render(); };
  let searchT = null;
  $("search").oninput = () => { clearTimeout(searchT); searchT = setTimeout(() => { refilter(); bulkUpdate(); }, 150); };
  $("lowOnly").onchange = () => { refilter(); bulkUpdate(); };
  $("tagFilter").onchange = () => { refilter(); bulkUpdate(); };

  // tag filter: seniority, how you know them, function, year connected (built from the labels)
  const SENIORITY = ["Executive", "VP & director", "Manager & lead", "Senior", "Mid-level", "Entry", "No title"];
  const GROUPS = [["seniority", "Seniority (from job title)"], ["how", "How you know them"], ["function", "Function"], ["connected", "Connected on LinkedIn in"]];
  const dmy = (iso) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
  const evTitle = (e) => e.name || (e.start === e.end ? dmy(e.start) : `${dmy(e.start)} to ${dmy(e.end)}`);
  function buildTagFilter() {
    const n = {};
    for (const id in labels) for (const t of labels[id].tags || []) n[t] = (n[t] || 0) + 1;
    const sel = $("tagFilter"), keep = sel.value; clearFilter();
    const group = (title, opts) => {
      if (!opts.length) return;
      const og = document.createElement("optgroup"); og.label = title;
      for (const [v, t] of opts) { const o = el("option", "", t); o.value = v; og.append(o); }
      sel.append(og);
    };
    const ut = {}; let hasNote = 0, due = 0, later = 0;
    for (const id in ann) {
      for (const t of ann[id].tags || []) ut[t] = (ut[t] || 0) + 1;
      if (ann[id].note) hasNote++;
      if (ann[id].follow_up) { if (ann[id].follow_up <= today()) due++; else later++; }
    }
    if (changes) group(`Since your last sort${changes.since ? " (" + changes.since.replace("T", " ") + ")" : ""}`,
      [["c:new", `New (${fmt(changes.new.length)})`], ["c:changed", `Changed job (${fmt(Object.keys(changes.changed).length)})`]]);
    group("Closeness", [["s:top", `Top ${fmt(topSet.size)} (strongest)`], ["s:any", `Any signal (${fmt(Object.keys(strength).length)})`]].filter(() => topSet.size));
    group("Your tags", Object.keys(ut).sort((a, b) => ut[b] - ut[a]).map((t) => ["u:" + t, `${t} (${fmt(ut[t])})`]));
    group("Notes and follow-ups", [["n:due", `Follow-up due (${fmt(due)})`], ["n:later", `Follow-up later (${fmt(later)})`],
                                   ["n:has", `Has a note (${fmt(hasNote)})`]].filter(([v]) => (v === "n:due" ? due : v === "n:later" ? later : hasNote)));
    group("Possible events (bursts of connections)", events.map((e) => ["e:" + e.key, `${evTitle(e)} (${fmt(e.count)})`]));
    for (const [g, title] of GROUPS) {
      let ts = Object.keys(n).filter((t) => t.startsWith(g + ":"));
      if (!ts.length) continue;
      const v = (t) => t.slice(g.length + 1);
      if (g === "seniority") ts.sort((a, b) => SENIORITY.indexOf(v(a)) - SENIORITY.indexOf(v(b)));
      else if (g === "connected") ts.sort().reverse();
      else ts.sort((a, b) => n[b] - n[a]);
      const og = document.createElement("optgroup"); og.label = title;
      for (const t of ts) { const o = el("option", "", `${v(t)} (${fmt(n[t])})`); o.value = t; og.append(o); }
      sel.append(og);
    }
    sel.value = [...sel.options].some((o) => o.value === keep) ? keep : "";
    $("btnEvents").hidden = !events.length;
    $("btnTop").hidden = !topSet.size;
    $("btnMap").hidden = !finished; $("btnSaveView").hidden = !finished;
    $("btnEvents").textContent = `Possible events (${events.length})`;
    bulkUpdate();
  }


  // ---------- run lifecycle ----------
  let sawClaude = false;
  function setPhase(p) {
    if (p === "claude") sawClaude = true;
    const order = ["read", "merge", "rules", "claude", "write"]; const at = order.indexOf(p);
    $("phases").querySelectorAll("span").forEach((s) => {
      const i = order.indexOf(s.dataset.p);
      s.className = i < at ? "done" : i === at ? "on" : "";
    });
  }

  function finish(e, quiet) {
    finished = true; $("btnAccuracy").hidden = false;
    $("phases").querySelectorAll("span").forEach((s) => {
      const off = s.dataset.p === "claude" && !sawClaude;
      s.className = off ? "skip" : "done";
      s.textContent = off ? "AI off" : s.dataset.p === "claude" ? "AI" : s.textContent;
    });
    pill("Done", ""); $("btnNew").hidden = false; $("btnReplay").hidden = false;
    document.querySelector(".board").classList.add("solo");
    $("outPath").textContent = "Files: " + e.out;
    counts(); fillBulkSelects(); buildTagFilter();
    $("viewSwitch").hidden = false;
    if (!quiet) toast(`Sorted ${fmt(tally.sorted)} of ${fmt(tally.labelled)} contacts`);
  }

  function handle(e) {
    if (e.type === "phase") { setPhase(e.phase); pill(e.text, "live"); }
    else if (e.type === "people") { resetBoard(e.people); $("kReview").textContent = e.review; $("kFiles").textContent = (e.files || []).length + " file(s)"; }
    else if (e.type === "labels") { for (const id in e.labels) queue.push([id, e.labels[id]]); }
    else if (e.type === "done") {
      doneEvent = e;
      api("/api/state").then((s) => { mergedParts = s.parts || {}; ann = s.ann || {}; setEvents(s.events); setStrength(s.strength); setChanges(s.changes); setViews(s.views); if (finished) buildTagFilter(); }).catch(() => {});
    }
    else if (e.type === "error") { pill("Stopped", "err"); toast(e.text); showSetup(e.text); }
  }

  async function poll() {
    if (polling) return; polling = true;
    try {
      for (;;) {
        const r = await api("/api/events?since=" + seq);
        if (r.run_id !== runId) { runId = r.run_id; seq = 0; continue; }
        for (const e of r.events) handle(e);
        seq += r.events.length;
        if (!r.running && !r.events.length) break;
        await new Promise((res) => setTimeout(res, 350));
      }
    } catch (err) { pill("Lost connection", "err"); }
    polling = false;
  }

  async function start(body) {
    $("setupErr").textContent = "";
    try {
      const r = await api("/api/sort", body);
      mode = r.mode; $("demoTag").hidden = mode !== "demo";
      setView("contacts"); $("viewSwitch").hidden = true;
      $("setup").hidden = true; $("btnNew").hidden = true; $("btnReplay").hidden = true; $("outPath").textContent = "";
      $("bulk").hidden = true; $("btnEvents").hidden = true; $("btnTop").hidden = true; ann = {}; setEvents([]); setStrength({}); setChanges(null);
      runId = r.run_id; seq = 0; pill("Starting", "live"); sawClaude = false;
      const cp = $("phases").querySelector('[data-p="claude"]'); cp.textContent = "AI"; cp.className = "";
      poll();
    } catch (err) { $("setupErr").textContent = err.message; }
  }

  function showSetup(msg) { setView("contacts"); $("setup").hidden = false; if (msg) $("setupErr").textContent = msg; }

  $("btnStart").onclick = () => start({ inputs: [$("inPath").value], use_claude: $("useClaude").checked,
                                         local_model: $("useLocal").checked ? $("localModel").value : null,
                                         max_send: $("maxSend").value ? Number($("maxSend").value) : null });
  $("useLocal").onchange = () => { if ($("useLocal").checked) $("useClaude").checked = false; };
  $("useClaude").onchange = () => { if ($("useClaude").checked) $("useLocal").checked = false; };
  $("inPath").onkeydown = (e) => { if (e.key === "Enter") $("btnStart").click(); };
  $("btnDemo").onclick = () => start({ demo: true });
  $("btnNew").onclick = () => showSetup();
  $("btnProfileTop").onclick = () => {
    showSetup(); $("profileBox").open = true;
    $("profileBox").scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "start" });
    setTimeout(() => $("pfCurrent").focus({ preventScroll: true }), 300);
  };
  $("btnReplay").onclick = () => {
    const saved = Object.entries(labels); finished = false; doneEvent = { out: $("outPath").textContent.replace("Files: ", "") };
    resetBoard(Object.values(people)); queue = saved; pill("Replaying", "live");
  };


  // ---------- profile form (writes profile.json on this computer) ----------
  const isYears = (t) => /^(19|20)\d{2}\s*-\s*((19|20)\d{2}|now|present)?$/i.test(t);
  const isDomain = (t) => /^@?([a-z0-9-]+\.)+[a-z]{2,}$/i.test(t);
  const lines = (id) => $(id).value.split(/\n/).map((l) => l.trim()).filter(Boolean);
  const parts = (l) => l.split(",").map((t) => t.trim()).filter(Boolean);
  function org(line, current) {
    const ts = parts(line), names = ts.filter((t) => !isDomain(t) && !isYears(t));
    return { name: names[0] || "", aliases: names.slice(1), domains: ts.filter(isDomain).map((d) => d.replace(/^@/, "")),
             years: ts.find(isYears) || "", current };
  }
  const yrs = (y) => (y ? (y.endsWith("-") ? y + "now" : y) : "");
  const orgLine = (e) => [e.name, ...(e.aliases || []), ...(e.domains || []), yrs(e.years)].filter(Boolean).join(", ");
  function fillProfile(pr) {
    const emp = pr.employers || [];
    $("pfCurrent").value = emp.filter((e) => e.current).map(orgLine)[0] || "";
    $("pfPast").value = emp.filter((e) => !e.current).map(orgLine).join("\n");
    $("pfSchools").value = (pr.schools || []).map((s) => [s.name, ...(s.aliases || []), yrs(s.years)].filter(Boolean).join(", ")).join("\n");
    const kr = pr.keyword_rules || [];
    $("pfClients").value = kr.filter((r) => r.from === "clients").flatMap((r) => r.words).join("\n");
    const label = (k) => (cats.find((c) => c.key === k) || { label: k }).label;
    $("pfRules").value = kr.filter((r) => r.from !== "clients").map((r) => `${label(r.category)}: ${r.words.join(", ")}`).join("\n");
    $("pfRegion").value = pr.region || "IN";
  }
  function readProfile() {
    const employers = [];
    if ($("pfCurrent").value.trim()) employers.push(org($("pfCurrent").value, true));
    lines("pfPast").forEach((l) => employers.push(org(l, false)));
    const schools = lines("pfSchools").map((l) => {
      const ts = parts(l), names = ts.filter((t) => !isYears(t));
      return { name: names[0] || "", aliases: names.slice(1), years: ts.find(isYears) || "" };
    });
    const keyword_rules = [];
    const clients = lines("pfClients");
    if (clients.length) keyword_rules.push({ category: "clients_partners", words: clients, from: "clients" });
    for (const l of lines("pfRules")) {
      const i = l.indexOf(":");
      if (i < 1) throw new Error(`"${l}" needs a category, a colon, then words. Example: Investors: Peak Fund`);
      keyword_rules.push({ category: l.slice(0, i).trim(), words: parts(l.slice(i + 1)), from: "rules" });
    }
    return { region: $("pfRegion").value.trim() || "IN", employers, schools, keyword_rules };
  }
  function profileState(exists, pr) {
    const n = (pr.employers || []).length + (pr.schools || []).length + (pr.keyword_rules || []).length;
    $("profState").textContent = exists && n ? `saved: ${(pr.employers || []).length} employers, ${(pr.schools || []).length} schools, ${(pr.keyword_rules || []).length} rule lines. Stays on this computer.`
      : "helps the rules sort more people. Optional, and it stays on this computer.";
  }
  $("btnProfile").onclick = async () => {
    $("profErr").textContent = ""; $("profMsg").textContent = "";
    try {
      const r = await api("/api/profile", { profile: readProfile() });
      fillProfile(r.profile); profileState(true, r.profile);
      $("profMsg").textContent = "Saved to " + r.path + ". It is used from the next sort.";
    } catch (err) { $("profErr").textContent = err.message; }
  };


  // ---------- bulk triage: act on everything the filters show ----------
  function bulkIds() {
    readFilter();
    const from = $("bulkFrom").value, out = [];
    for (const k in catIds) {
      if (from && k !== from) continue;
      for (const id of catIds[k]) if (matches(id)) out.push(id);
    }
    return out;
  }
  function bulkUpdate() {
    if (!finished) { $("bulk").hidden = true; return; }
    $("bulk").hidden = false;
    const n = bulkIds().length;
    $("bulkN").textContent = `${fmt(n)} contact${n === 1 ? "" : "s"} shown by your filters`;
    $("btnBulkMove").disabled = $("btnBulkTag").disabled = !n;
    disarm();
  }
  function fillBulkSelects() {
    const from = $("bulkFrom"), to = $("bulkTo"), keep = from.value; from.length = 0; to.length = 0;
    const all = el("option", "", "all columns"); all.value = ""; from.append(all);
    const pick = el("option", "", "Move to\u2026"); pick.value = ""; to.append(pick);
    for (const c of cats) {
      const o = el("option", "", c.label); o.value = c.key; from.append(o);
      const o2 = el("option", "", "Move to " + c.label); o2.value = c.key; to.append(o2);
    }
    from.value = keep;
  }
  // big actions need a second click instead of a browser dialog
  let armed = null;
  function disarm() { if (armed) { armed.btn.textContent = armed.text; armed.btn.classList.remove("warn"); clearTimeout(armed.t); armed = null; } }
  function confirmClick(btn, n, verb) {
    if (n <= 25 || (armed && armed.btn === btn)) { disarm(); return true; }
    disarm();
    armed = { btn, text: btn.textContent, t: setTimeout(disarm, 5000) };
    btn.textContent = `${verb} ${fmt(n)}? Click again`; btn.classList.add("warn");
    return false;
  }
  $("bulkFrom").onchange = bulkUpdate;
  $("btnBulkMove").onclick = async () => {
    const ids = bulkIds(), to = $("bulkTo").value;
    if (!to) { $("bulkTo").focus(); return toast("Choose a category to move them to"); }
    if (!ids.length || !confirmClick($("btnBulkMove"), ids.length, "Move")) return;
    try {
      const res = await api("/api/move_many", { person_ids: ids, category: to }); setStrength(res.strength, true);
      for (const id of ids) place(id, { ...labels[id], primary: to, confidence: "high", by: "you", evidence: "moved by you" }, false);
      counts(); render(); buildTagFilter();
      toast(`Moved ${fmt(ids.length)} to ${cats.find((c) => c.key === to).label}`);
    } catch (err) { toast(err.message); }
  };
  async function addTags(ids, tag, remove) {
    const res = await api("/api/tag", { person_ids: ids, add: remove ? [] : [tag], remove: remove ? [tag] : [] });
    setStrength(res.strength, true);
    for (const id of ids) {
      const a = ann[id] || (ann[id] = {}); const t = (a.tags || []).filter((x) => x !== tag);
      if (!remove) t.push(tag);
      a.tags = t;
    }
    buildTagFilter();
  }
  $("btnBulkTag").onclick = async () => {
    const ids = bulkIds(), tag = $("bulkTag").value.trim();
    if (!tag) { $("bulkTag").focus(); return toast("Type a tag first"); }
    if (!ids.length || !confirmClick($("btnBulkTag"), ids.length, "Tag")) return;
    try { await addTags(ids, tag); $("bulkTag").value = ""; toast(`Tagged ${fmt(ids.length)} with "${tag}"`); }
    catch (err) { toast(err.message); }
  };
  $("bulkTag").onkeydown = (e) => { if (e.key === "Enter") $("btnBulkTag").click(); };


  // ---------- change tracking ----------
  function setChanges(c) { changes = c || null; newSet = new Set(c ? c.new : []); }

  // ---------- saved views ----------
  function setViews(list) {
    views = list || []; const sel = $("views"), keep = sel.value; sel.length = 1;
    views.forEach((v, i) => { const o = el("option", "", v.name); o.value = String(i); sel.append(o); });
    sel.value = keep && views[Number(keep)] ? keep : ""; $("btnDelView").hidden = !sel.value;
  }
  function applyView(v) {
    $("search").value = v.search || ""; $("lowOnly").checked = !!v.low;
    if (v.tag && ![...$("tagFilter").options].some((o) => o.value === v.tag)) toast("That view's filter has no contacts in this sort");
    $("tagFilter").value = v.tag || ""; if ($("tagFilter").value !== (v.tag || "")) $("tagFilter").value = "";
    $("bulkFrom").value = v.from || ""; refilter(); bulkUpdate();
  }
  $("views").onchange = () => { const v = views[Number($("views").value)]; $("btnDelView").hidden = !v; if (v) applyView(v); };
  $("btnSaveView").onclick = () => { $("saveViewBox").hidden = false; $("btnSaveView").hidden = true; $("viewName").focus(); };
  async function storeViews(list, msg) {
    try { const r = await api("/api/views", { views: list }); setViews(r.views); toast(msg); }
    catch (err) { toast(err.message); }
  }
  $("btnViewOk").onclick = async () => {
    const name = $("viewName").value.trim(); if (!name) return $("viewName").focus();
    const v = { name, search: $("search").value.trim(), tag: $("tagFilter").value, low: $("lowOnly").checked, from: $("bulkFrom").value };
    await storeViews([...views.filter((x) => x.name !== name), v], `Saved view "${name}"`);
    $("views").value = String(views.findIndex((x) => x.name === name)); $("btnDelView").hidden = false;
    $("viewName").value = ""; $("saveViewBox").hidden = true; $("btnSaveView").hidden = false;
  };
  $("viewName").onkeydown = (e) => { if (e.key === "Enter") $("btnViewOk").click(); if (e.key === "Escape") { $("saveViewBox").hidden = true; $("btnSaveView").hidden = false; } };
  $("btnDelView").onclick = () => {
    const i = Number($("views").value); if (!views[i]) return;
    const name = views[i].name; $("views").value = "";
    storeViews(views.filter((_, j) => j !== i), `Deleted view "${name}"`);
  };

  // ---------- network map ----------
  function openMap() {
    const b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", "Network map"));
    b.append(el("div", "meta", "Where your network is deep or thin. Click a bar to show those contacts on the board."));
    const box = el("div", "map");
    const section = (title, entries, onPick) => {
      if (!entries.length) return;
      box.append(el("h3", "", title));
      const max = Math.max(...entries.map((e) => e[1]));
      for (const [label, n, val] of entries) {
        const r = el("button", "mrow"), bar = el("span", "mbar"), fillEl = document.createElement("i");
        fillEl.style.width = Math.max(2, (100 * n) / max) + "%"; bar.append(fillEl);
        r.append(el("span", "", label), bar, el("em", "", fmt(n)));
        r.title = `${label}: ${fmt(n)}`;
        r.onclick = () => { onPick(val); closeDrawer(); };
        box.append(r);
      }
    };
    const count = (fn) => { const m = {}; for (const id in labels) { const k = fn(id); if (k) m[k] = (m[k] || 0) + 1; } return m; };
    const pickTag = (t) => { $("search").value = ""; $("tagFilter").value = t; $("bulkFrom").value = ""; refilter(); bulkUpdate(); };
    const co = count((id) => (people[id].company || "").trim());
    section("Top companies", Object.entries(co).sort((a, b) => b[1] - a[1]).slice(0, 15).map(([k, n]) => [k, n, k]),
      (k) => { $("tagFilter").value = ""; $("search").value = k; $("bulkFrom").value = ""; refilter(); bulkUpdate(); });
    const ca = count((id) => labels[id].primary);
    section("Categories", cats.filter((c) => ca[c.key]).map((c) => [c.label, ca[c.key], c.key]),
      (k) => { $("search").value = ""; $("tagFilter").value = ""; $("bulkFrom").value = k; refilter(); bulkUpdate();
               catEl[k] && catEl[k].col.scrollIntoView({ behavior: reduceMotion ? "auto" : "smooth", block: "center" }); });
    const tagCount = (prefix) => count((id) => (labels[id].tags || []).find((t) => t.startsWith(prefix)));
    const sen = tagCount("seniority:");
    section("Seniority (from job title)", SENIORITY.filter((v) => sen["seniority:" + v]).map((v) => [v, sen["seniority:" + v], "seniority:" + v]), pickTag);
    const fn = tagCount("function:");
    section("Function", Object.entries(fn).sort((a, b) => b[1] - a[1]).map(([k, n]) => [k.slice(9), n, k]), pickTag);
    const yr = tagCount("connected:");
    section("Connected on LinkedIn, by year", Object.keys(yr).sort().reverse().map((k) => [k.slice(10), yr[k], k]), pickTag);
    b.append(box);
    $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false");
  }
  $("btnMap").onclick = openMap;

  // ---------- relationship strength ----------
  function rankTop() {
    const ids = Object.keys(strength).filter((id) => people[id] && !((ann[id] || {}).rel || {}).exclude);
    ids.sort((a, b) => strength[b][0] - strength[a][0] || (people[a].name || "").localeCompare(people[b].name || ""));
    topSet = new Set(ids.slice(0, 150));
    return ids.slice(0, 150);
  }
  function setStrength(map, merge) {
    if (!merge) strength = {};
    for (const id in map || {}) { if (map[id][0]) strength[id] = map[id]; else delete strength[id]; }
    rankTop();
  }
  function openTop() {
    const b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", "Your strongest 150"));
    b.append(el("div", "meta", "Ranked by closeness: what you marked yourself, else signals on this computer such as being in your phone and on LinkedIn, starred, category, and how recently you connected. A transparent points total, not a prediction. Mark your closest people under Networking. Also written to top_150.csv."));
    rankTop().forEach((id, i) => {
      const p = people[id], row = el("button", "toprow");
      const sc = el("span", "str", String(strength[id][0])); sc.style.setProperty("--s", strength[id][0]);
      const nm = el("span", "nm", p.name || "(no name)");
      nm.append(el("small", "", strength[id][1].slice(0, 2).map((r) => r.replace(/ \(\+\d+\)$/, "")).join(" · ")));
      row.append(el("span", "rk", String(i + 1)), sc, nm);
      row.onclick = () => openDrawer(id);
      b.append(row);
    });
    $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false");
  }
  $("btnTop").onclick = openTop;

  // ---------- possible events ----------
  function setEvents(list) {
    events = list || []; evIds = {};
    for (const e of events) evIds[e.key] = new Set(e.ids);
  }
  function openEvents() {
    const b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", "Possible events"));
    b.append(el("div", "meta", "Days when you connected with many more people than usual, often a conference, meetup or offsite. A hint, not proof: name it and choose who gets the tag."));
    for (const e of events) {
      const c = el("div", "evc");
      c.append(el("b", "", evTitle(e)));
      const when = e.start === e.end ? dmy(e.start) : `${dmy(e.start)} to ${dmy(e.end)}`;
      c.append(el("div", "hint", `${fmt(e.count)} connections${e.name ? " · " + when : ""}`));
      if (e.bulk) c.append(el("div", "hint bulkwarn", "So many in one day usually means a contact import, not an event."));
      if (e.calendar && !e.name) c.append(el("div", "hint", `Your calendar has "${e.calendar}" around then.`));
      const row = el("div", "inl"), inp = el("input"); inp.maxLength = 40;
      inp.placeholder = "Name it, e.g. Web Summit 2025"; inp.value = e.name || e.calendar || "";
      const tagAll = el("button", "btn solid", `Tag all ${fmt(e.count)}`);
      row.append(inp, tagAll); c.append(row);
      const r2 = el("div", "row2"), show = el("button", "btn ghost", "Show them on the board");
      r2.append(show); c.append(r2);
      show.onclick = () => { $("tagFilter").value = "e:" + e.key; refilter(); bulkUpdate(); closeDrawer(); };
      tagAll.onclick = async () => {
        const name = inp.value.trim();
        if (!name) { inp.focus(); return toast("Type a name first"); }
        try {
          const res = await api("/api/event", { key: e.key, name }); setStrength(res.strength, true);
          for (const id of e.ids) { const a = ann[id] || (ann[id] = {}); a.tags = [...new Set([...(a.tags || []), name])]; }
          e.name = name; buildTagFilter(); openEvents();
          toast(`Tagged ${fmt(e.count)} with "${name}". Untag anyone you did not meet there from their card.`);
        } catch (err) { toast(err.message); }
      };
      b.append(c);
    }
    $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false");
  }
  $("btnEvents").onclick = openEvents;

  // ---------- drawer ----------
  function openDrawer(id) {
    const p = people[id], lab = labels[id], b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", p.name || "(no name)"));
    b.append(el("div", "meta", [p.title, p.company].filter(Boolean).join(" at ") || "No job on record"));
    if (p.job_as_of) b.append(el("p", "local", p.job_remembered ? `Job as of ${dmy(p.job_as_of)}, kept from an earlier LinkedIn export. They may have moved since.` : `Job as of ${dmy(p.job_as_of)} or later, from your LinkedIn export.`));
    if (lab) {
      const cat = cats.find((c) => c.key === lab.primary);
      const dl = el("dl");
      const row = (k, v) => { dl.append(el("dt", "", k)); const d = el("dd"); d.append(v); dl.append(d); };
      row("Category", document.createTextNode(cat ? cat.label : lab.primary));
      row("Confidence", document.createTextNode(lab.confidence));
      row("Decided by", document.createTextNode({ rules: "Rule", claude: "Claude", local: "Local AI model (on this computer)", you: "You", none: "Nothing to go on" }[lab.by] || lab.by));
      row("Evidence", el("div", "ev", lab.evidence || "None. Unsorted means there was not enough to go on."));
      if (lab.tags && lab.tags.length) { const t = el("div"); lab.tags.forEach((x) => t.append(el("span", "tagl", x))); row("Tags", t); }
      b.append(dl);
    }
    const dl2 = el("dl");
    const row2 = (k, v) => { if (v) { dl2.append(el("dt", "", k)); dl2.append(el("dd", "", v)); } };
    row2("Sources", p.sources.join(" + "));
    row2("Email", (p.emails || []).join(", "));
    row2("Phone", (p.phones || []).join(", "));
    row2("LinkedIn", (p.urls || []).find((u) => u.includes("linkedin.com")) || "");
    b.append(dl2);
    b.append(el("p", "local", "Email, phone and LinkedIn are shown here on your computer only. Claude never receives them."));
    const ps = (p.members || []).filter((m) => mergedParts[m]);
    if (finished && ps.length > 1) {
      b.append(el("h3", "", `Merged from ${ps.length} contacts`));
      for (const m of ps) {
        const [src, nm, job] = mergedParts[m], r = el("div", "inl part");
        r.append(el("span", "", `${srcName[src] || src}: ${nm || "(no name)"}${job ? " · " + job : ""}`));
        const x = el("button", "btn ghost", "Not the same person: separate");
        x.onclick = async () => {
          try { await api("/api/separate", { person_id: id, member: m }); await reloadSorted(); closeDrawer(); toast("Separated. They stay apart in future sorts."); }
          catch (err) { toast(err.message); }
        };
        r.append(x); b.append(r);
      }
    }
    if (changes && changes.changed[id]) b.insertBefore(el("div", "chg", "Job change since your last sort: " + changes.changed[id]), b.children[2] || null);
    else if (newSet.has(id)) b.insertBefore(el("div", "chg", "New since your last sort"), b.children[2] || null);
    if (finished) {
      const st = strength[id] || [0, []];
      const h = el("h3", "", "Closeness "); const sc = el("span", "str", String(st[0])); sc.style.setProperty("--s", st[0]);
      h.append(sc, " " + BAND(st[0])); b.append(h);
      if (st[1].length) { const ul = el("ul", "why"); st[1].forEach((r) => ul.append(el("li", "", r))); b.append(ul); }
      else b.append(el("p", "local", "No signals yet. Mark how close you are below."));
      b.append(window.CS.knowledge(id, relOf(id)));
      b.append(bookkeeping(id));
    }
    if (lab && finished) {
      const sel = el("select"); sel.setAttribute("aria-label", "Move to");
      cats.forEach((c) => { const o = el("option", "", c.label); o.value = c.key; o.selected = c.key === lab.primary; sel.append(o); });
      const lbl = el("div", "local", "Move to another category (remembered for next time):");
      lbl.style.margin = "14px 0 6px";
      b.append(lbl, sel);
      sel.onchange = async () => {
        try {
          const res = await api("/api/move", { person_id: id, category: sel.value }); setStrength(res.strength, true);
          place(id, { ...lab, primary: sel.value, confidence: "high", by: "you", evidence: "moved by you" }, false);
          counts(); render();
          toast(`${p.name} moved to ${cats.find((c) => c.key === sel.value).label}`);
          openDrawer(id);
        } catch (err) { toast(err.message); }
      };
    }
    $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false");
  }
  function bookkeeping(id) {
    const box = el("div"), a = ann[id] || {};
    box.append(el("h3", "", "Your tags"));
    const list = el("div", "utags");
    for (const t of a.tags || []) {
      const chip = el("span", "utag", t), x = el("button", "", "\u00d7");
      x.setAttribute("aria-label", `Remove tag ${t}`);
      x.onclick = async () => { try { await addTags([id], t, true); openDrawer(id); } catch (err) { toast(err.message); } };
      chip.append(x); list.append(chip);
    }
    if (!(a.tags || []).length) list.append(el("span", "local", "None yet. Examples: Mentor, Met at Web Summit 2025, Follow up Q1."));
    const row = el("div", "inl"), inp = el("input"), add = el("button", "btn", "Add");
    inp.placeholder = "Add a tag"; inp.maxLength = 40; inp.setAttribute("aria-label", "Add a tag");
    add.onclick = async () => {
      const t = inp.value.trim(); if (!t) return inp.focus();
      try { await addTags([id], t); openDrawer(id); } catch (err) { toast(err.message); }
    };
    inp.onkeydown = (e) => { if (e.key === "Enter") add.click(); };
    row.append(inp, add); box.append(list, row);

    box.append(el("h3", "", "Note"));
    const ta = el("textarea"); ta.rows = 4; ta.maxLength = 2000; ta.value = a.note || "";
    ta.placeholder = "How you met, what you talked about, what you promised";
    const fu = el("input"); fu.type = "date"; fu.value = a.follow_up || ""; fu.setAttribute("aria-label", "Follow up by");
    const save = el("button", "btn solid", "Save note");
    const r = el("div", "inl"); r.style.marginTop = "6px"; r.style.alignItems = "center";
    r.append(el("span", "local", "Follow up by"), fu, save);
    save.onclick = async () => {
      try {
        const res = await api("/api/note", { person_id: id, text: ta.value, follow_up: fu.value });
        ann[id] = { ...(ann[id] || {}), note: res.ann.note || "", follow_up: res.ann.follow_up || "" };
        setStrength(res.strength, true);
        buildTagFilter(); toast("Note saved on this computer");
      } catch (err) { toast(err.message); }
    };
    box.append(ta, r, el("p", "local", "Tags and notes are saved in data/annotations.json on this computer, included in sorted.csv and the vCards, and never sent to Claude."));
    return box;
  }
  const closeDrawer = () => { $("drawer").classList.remove("open"); $("drawer").setAttribute("aria-hidden", "true"); };
  $("drawerClose").onclick = closeDrawer;
  addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });

  // ---------- contacts or networking ----------
  function setView(v) {
    const net = v === "net";
    $("net").hidden = !net;
    for (const id of ["kpis", "tools"]) $(id).hidden = net;
    document.querySelector(".board").hidden = net;
    if (net) { $("bulk").hidden = true; $("setup").hidden = true; } else bulkUpdate();
    $("viewNet").setAttribute("aria-pressed", String(net)); $("viewContacts").setAttribute("aria-pressed", String(!net));
  }
  $("viewContacts").onclick = () => { setView("contacts"); refilter(); };
  $("viewNet").onclick = () => { closeDrawer(); setView("net"); window.CS.openNetworking(); };
  const BAND = (s) => (s >= 70 ? "strong" : s >= 45 ? "medium" : s >= 25 ? "weak" : "cold");      // strength.band
  const relOf = (id) => (ann[id] || {}).rel || {};
  window.CS = {
    $, el, api, toast, fmt, openDrawer, setStrength, closeDrawer, showDrawer: () => showDrawer(), people: () => people,
    setRel: (m) => { for (const id in m) ann[id] = { ...(ann[id] || {}), rel: m[id] }; rankTop(); },
    rows: () => Object.values(people).map((p) => { const s = (strength[p.id] || [0])[0]; return { ...p, closeness: s, band: BAND(s), rel: relOf(p.id) }; }),
  };

  // ---------- a finished sort, from the server (page load, or after a merge) ----------
  function loadSorted(s) {
    resetBoard(s.people);
    mergedParts = s.parts || {};
    ann = s.ann || {}; setEvents(s.events); setStrength(s.strength); setChanges(s.changes); setViews(s.views);
    for (const id in s.labels) place(id, s.labels[id], false);
    sawClaude = Object.values(s.labels).some((l) => l.by === "claude" || l.by === "local");   // so a reload does not say "Claude off"
    counts(); render();
    $("kReview").textContent = s.review;
    finish({ out: s.out || "" }, true);
    $("setup").hidden = true;
  }
  async function reloadSorted() { loadSorted(await api("/api/state")); }

  // ---------- possible duplicates ----------
  function personBox(p) {
    const box = el("div", "dupside");
    box.append(el("b", "", p.name || "(no name)"));
    box.append(el("div", "hint", [p.title, p.company].filter(Boolean).join(" at ") || "No job on record"));
    const dl = el("dl");
    const row = (k, v) => { if (v) { dl.append(el("dt", "", k)); dl.append(el("dd", "", v)); } };
    row("From", p.sources.map((x) => srcName[x] || x).join(" + "));
    row("Email", (p.emails || []).join(", "));
    row("Phone", (p.phones || []).join(", "));
    row("LinkedIn", (p.urls || []).find((u) => u.includes("linkedin.com")) || "");
    box.append(dl);
    return box;
  }
  async function openDuplicates() {
    const b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", "Possible duplicates"));
    let r;
    try { r = await api("/api/review"); } catch (err) { b.append(el("p", "err", err.message)); return showDrawer(); }
    b.append(el("div", "meta", "Only exact matches with compatible names were merged on their own. These look alike but were left apart. Your answer is remembered for every future sort, and nothing is sent anywhere."));
    if (r.common_names) b.append(el("p", "local", `${fmt(r.common_names)} names are shared by more than 4 people and are not suggested.`));
    if (!r.items.length) b.append(el("p", "local", "Nothing to review."));
    for (const it of r.items.slice(0, 60)) {
      const c = el("div", "evc dup");
      c.append(el("div", "hint", it.reason));
      const sides = el("div", "dupsides"); it.people.forEach((p) => sides.append(personBox(p))); c.append(sides);
      const row = el("div", "row2");
      const same = el("button", "btn solid", "Same person: merge"), diff = el("button", "btn", "Different people");
      const answer = async (verdict) => {
        same.disabled = diff.disabled = true;
        try {
          const res = await api("/api/merge", { key: it.key, verdict });
          await reloadSorted(); openDuplicates();
          toast(verdict === "same" ? `Merged. ${fmt(res.review)} left to review.` : "Kept apart. It will not be suggested again.");
        } catch (err) { same.disabled = diff.disabled = false; toast(err.message); }
      };
      same.onclick = () => answer("same"); diff.onclick = () => answer("different");
      row.append(same, diff); c.append(row); b.append(c);
    }
    if (r.items.length > 60) b.append(el("p", "local", `Showing 60 of ${fmt(r.items.length)}. Answer these and the next ones appear.`));
    showDrawer();
  }
  $("kReviewBox").onclick = () => { if (finished) openDuplicates(); };

  // ---------- accuracy scorecard ----------
  const pctx = (v) => (v === null || v === undefined) ? "n/a" : Math.round(v * 100) + "%";
  const VERDICT = { meets: "Meets target", below: "Below target", unclear: "Not sure yet", too_few: "Too few labels" };
  const SHORT = { meets: "Meets", below: "Below", unclear: "Unsure", too_few: "Too few" };
  async function openAccuracy() {
    const b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", "How accurate is the sorting?"));
    let g;
    try { g = await api("/api/gold"); } catch (err) { b.append(el("p", "err", err.message)); return showDrawer(); }
    b.append(el("div", "meta", "You label a sample of contacts yourself, without seeing the category they were given, and the sorter is scored against your answers. Every category gets up to 10 to check (all of it if smaller) before the rest is spread by size, so small categories are measured too. Labels stay in data/gold.json on this computer, never move anyone, and are never sent anywhere."));
    const row = el("div", "row2");
    if (g.left) { const go = el("button", "btn solid", `Label ${fmt(g.left)} contacts`); go.onclick = labelNext; row.append(go); }
    const add = el("button", g.left ? "btn" : "btn solid", g.labelled ? "Add 100 more to label" : "Pick 200 contacts to label");
    add.onclick = async () => {
      try { const r = await api("/api/gold/sample", { n: g.labelled ? 100 : 200 }); toast(`${fmt(r.added)} added`); labelNext(); }
      catch (err) { toast(err.message); }
    };
    row.append(add); b.append(row);
    const sc = g.scorecard;
    if (!sc.labelled) { b.append(el("p", "local", "No labels yet. About 200 takes 15 to 20 minutes with the number keys.")); return showDrawer(); }
    const o = sc.overall;
    if (o) {
      const k = el("div", "evc");
      k.append(el("b", "", `${pctx(o.estimate)} of sorted contacts are in the right category`));
      k.append(el("div", "hint", `95% range ${pctx(o.lo)} to ${pctx(o.hi)}, from ${fmt(o.n)} labels, target ${pctx(sc.target)}: ${VERDICT[o.verdict]}. Each category's result is weighted by its size${o.share_covered < 1 ? `; categories with no labels yet (${pctx(1 - o.share_covered)} of sorted contacts) are left out` : ""}.`));
      b.append(k);
    }
    const t = el("table", "score"), hd = el("tr");
    ["Category", "Size", "Checked", "Right", "95% range", `vs ${pctx(sc.target)}`].forEach((h) => hd.append(el("th", "", h)));
    t.append(hd);
    for (const x of sc.categories) {
      const tr = el("tr", "v-" + x.verdict);
      [x.label, fmt(x.size), fmt(x.n), pctx(x.precision), x.n ? `${pctx(x.lo)}-${pctx(x.hi)}` : "", SHORT[x.verdict]].forEach((v) => tr.append(el("td", "", v)));
      const more = el("button", "btn ghost", "+10"); more.title = "Label 10 more from this category to narrow its range";
      more.onclick = async () => { try { const r = await api("/api/gold/sample", { n: 10, category: x.key }); toast(r.added ? `${r.added} added` : "No more left in this category"); if (r.added) labelNext(); } catch (err) { toast(err.message); } };
      tr.lastChild.append(" ", more);
      t.append(tr);
    }
    b.append(t);
    const u = sc.unsorted;
    if (u.n) b.append(el("p", "local", `Unsorted: you could place ${fmt(u.could_sort)} of ${fmt(u.n)} checked (${pctx(u.rate)}). That is the share the sorter misses.`));
    for (const d of sc.deciders) b.append(el("p", "local", `Decided by ${byText[d.by] || d.by}: ${pctx(d.precision)} right of ${fmt(d.n)} (range ${pctx(d.lo)} to ${pctx(d.hi)}).`));
    if (sc.confusions.length) {
      b.append(el("h3", "", "Most common mistakes"));
      const ul = el("ul", "why"); sc.confusions.forEach((c) => ul.append(el("li", "", `Filed as ${c.given}, should be ${c.should_be}: ${c.n}`))); b.append(ul);
    }
    if (sc.cant_tell) b.append(el("p", "local", `${fmt(sc.cant_tell)} marked "can't tell" are not scored.`));
    showDrawer();
  }
  const skipped = new Set();
  async function labelNext() {
    const b = $("drawerBody"); b.textContent = "";
    let g;
    try { g = await api("/api/gold"); } catch (err) { toast(err.message); return; }
    const p = g.items.find((x) => !skipped.has(x.id));
    if (!p) { toast(g.left ? "Only skipped contacts are left" : "All labelled"); skipped.clear(); return openAccuracy(); }
    b.append(el("div", "meta", `${fmt(g.labelled)} labelled, ${fmt(g.left)} to go. Which category is right for this person? Keys 1 to 9, 0 for can't tell, S to skip.`));
    b.append(personBox(p));
    const grid = el("div", "goldgrid"), keys = {};
    const send = async (v) => {
      document.onkeydown = null;
      try { await api("/api/gold/label", { person_id: p.id, gold: v }); labelNext(); } catch (err) { toast(err.message); }
    };
    p.choices.forEach((k, i) => {
      const c = allCats.find((x) => x.key === k); const btn = el("button", "btn", (i < 9 ? `${i + 1}  ` : "") + c.label);
      btn.title = c.rule || ""; btn.onclick = () => send(k); grid.append(btn);
      if (i < 9) keys[String(i + 1)] = k;
    });
    const ct = el("button", "btn ghost", "0  Can't tell"); ct.onclick = () => send("cant_tell");
    const sk = el("button", "btn ghost", "S  Skip for now");
    sk.onclick = () => { document.onkeydown = null; skipped.add(p.id); labelNext(); };
    const done = el("button", "btn ghost", "See the scorecard"); done.onclick = () => { document.onkeydown = null; openAccuracy(); };
    b.append(grid); const r2 = el("div", "row2"); r2.append(ct, sk, done); b.append(r2);
    document.onkeydown = (e) => {
      if (!$("drawer").classList.contains("open") || e.target.tagName === "INPUT" || e.target.tagName === "TEXTAREA") return;
      if (keys[e.key]) send(keys[e.key]); else if (e.key === "0") send("cant_tell"); else if (e.key.toLowerCase() === "s") sk.click();
    };
    showDrawer();
  }
  $("btnAccuracy").onclick = openAccuracy;
  const showDrawer = () => { $("drawer").classList.add("open"); $("drawer").setAttribute("aria-hidden", "false"); };

  // ---------- boot ----------
  (async () => {
    const s = await api("/api/state");
    allCats = cats = s.categories; mode = s.mode; $("demoTag").hidden = mode !== "demo";
    $("claudeOpt").hidden = !s.claude_allowed;
    const lms = s.local_models || [];
    $("localOpt").hidden = !lms.length; $("localHint").hidden = !!lms.length;
    $("capOpt").hidden = !(lms.length || s.claude_allowed);
    $("localModel").textContent = "";
    for (const m of lms) { const o = el("option", "", m); o.value = m; $("localModel").append(o); }
    $("claudeOff").hidden = !!s.claude_allowed;
    buildCats();
    api("/api/profile").then((r) => {
      fillProfile(r.profile); profileState(r.exists, r.profile);
      if (!r.exists) $("profileBox").open = true;      // first time: show the form, not a closed box
    }).catch(() => {});
    if (s.inputs && s.inputs.length && mode === "real") $("inPath").value = s.inputs[0];
    if (s.running) { $("setup").hidden = true; runId = -1; poll(); return; }
    runId = s.run_id;
    if (s.people.length) { loadSorted(s); return; }
    if (params.get("demo") === "1") start({ demo: true });
  })().catch((e) => pill("Server not reachable", "err"));
})();
