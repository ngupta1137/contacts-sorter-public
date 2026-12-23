// Networking tab. Uses window.CS from app.js. Talks only to 127.0.0.1; it never sends a message.
(() => {
  const { $, el, api, toast, fmt, people, openDrawer, setStrength, setRel, showDrawer } = window.CS;
  const TIERS = [["close", "Close"], ["warm", "Warm"], ["dormant", "Dormant"], ["weak", "Weak"]];
  const TIER_HELP = { close: "You could call them today", warm: "In touch in the last two years", dormant: "Real, but long silent", weak: "Barely know them" };
  const KINDS = { referral: "Referral", "hiring-manager": "Hiring manager", insider: "Insider view", advice: "Advice", connector: "Connector",
                  expert: "Expert", customer: "Customer", investor: "Investor", candidate: "Candidate", reconnect: "Reconnect",
                  introduction: "Ask for an introduction", other: "Something else" };
  const CHANNEL = { linkedin: "LinkedIn", whatsapp: "WhatsApp", text: "Text message", email: "Email" };
  let tab = "closest", pathForm = { target: "", company: "", text: "" }, pathRes = null, focusAsk = null;

  const box = () => $("netBody");
  const monthYear = (iso) => new Date(iso + "T00:00:00").toLocaleDateString(undefined, { month: "short", year: "numeric" });
  const job = (r) => [r.title, r.company].filter(Boolean).join(" at ") || "No job on record";
  const jobLine = (r) => job(r) + (r.job_remembered && r.job_as_of ? ` (as of ${monthYear(r.job_as_of)})` : "");
  const btn = (text, fn, cls) => {
    const b = el("button", "btn " + (cls || ""), text);
    b.onclick = async () => { b.disabled = true; try { await fn(b); } catch (err) { toast(err.message); } b.disabled = false; };
    return b;
  };
  const field = (label, input, small) => { const l = el("label", "nf"); l.append(el("span", "", label)); if (small) l.append(el("small", "", small)); l.append(input); return l; };
  const input = (value, placeholder) => { const i = el("input"); i.type = "text"; i.value = value || ""; i.placeholder = placeholder || ""; i.autocomplete = "off"; return i; };
  const area = (value, rows, placeholder) => { const t = el("textarea"); t.rows = rows; t.value = value || ""; t.placeholder = placeholder || ""; return t; };
  const select = (pairs, value) => { const s = el("select"); for (const [v, t] of pairs) { const o = el("option", "", t); o.value = v; s.append(o); } s.value = value; return s; };
  const bandChip = (r) => { const s = el("span", "band b-" + r.band, `${r.band} ${r.closeness}`); s.title = "Closeness, private to you"; return s; };
  const listOf = (s) => s.split(/[,\n]/).map((x) => x.trim()).filter(Boolean);

  async function relate(ids, changes) {
    const r = await api("/api/net/relate", { person_ids: ids, changes });
    setStrength(r.strength, true); setRel(r.rel);
    return r;
  }

  function personRow(r, extra) {
    const row = el("div", "nrow"), main = el("div", "nmain");
    const nm = el("button", "nlink", r.name || "(no name)"); nm.onclick = () => openDrawer(r.id);
    const top = el("div", "ntop"); top.append(nm, bandChip(r)); main.append(top, el("div", "njob", jobLine(r)));
    row.append(main);
    if (extra) extra(main, row);
    return row;
  }

  function tierButtons(id, tier, after) {
    const g = el("div", "tiers"); g.setAttribute("role", "group"); g.setAttribute("aria-label", "How close are you?");
    for (const [k, t] of TIERS) {
      const b = btn(t, async () => { await relate([id], { tier: tier === k ? "" : k }); await after(); }, tier === k ? "solid" : "");
      b.title = TIER_HELP[k]; b.setAttribute("aria-pressed", String(tier === k)); g.append(b);
    }
    return g;
  }

  // ---------- closest people ----------
  async function closest() {
    const r = await api("/api/net/closest"), b = document.createDocumentFragment();
    b.append(el("p", "nlead", "Mark the 20 to 30 people you know best. Your answer replaces the guess, and every other list here is built on it."));
    const n = r.marked.length, pr = el("div", "nprog"), bar = el("div", "bar"), i = document.createElement("i");
    i.style.width = Math.min(100, (n / 20) * 100) + "%"; bar.append(i); pr.append(bar, el("span", "", `${fmt(n)} marked${n < 20 ? ", aim for 20" : ""}`)); b.append(pr);

    const find = input("", "Find anyone by name"), hits = el("div"); find.setAttribute("aria-label", "Find anyone by name");
    find.oninput = () => {
      hits.textContent = ""; const q = find.value.trim().toLowerCase(); if (q.length < 2) return;
      const all = window.CS.rows().filter((p) => (p.name || "").toLowerCase().includes(q)).slice(0, 8);
      for (const p of all) hits.append(personRow(p, (m) => m.append(tierButtons(p.id, p.rel.tier, show))));
      if (!all.length) hits.append(el("p", "local", "Nobody with that name."));
    };
    b.append(find, hits);

    const cols = el("div", "ncols"), left = el("section", "card ncard"), right = el("section", "card ncard");
    left.append(el("h3", "", "Suggested: people with a job first, strongest signals first"));
    r.suggested.forEach((p) => left.append(personRow(p, (m) => {
      m.append(el("div", "nwhy", p.why.slice(0, 2).map((w) => w.replace(/ \(\+\d+\)$/, "")).join(" · ")), tierButtons(p.id, "", show));
    })));
    if (!r.suggested.length) left.append(el("p", "local", "No signals to suggest anyone from. Find people by name above."));
    right.append(el("h3", "", `Did you really work or study together? (${fmt(r.guesses_total)} guesses)`));
    right.append(el("p", "local", "Guessed from the date you connected. Recruiters and vendors connect during a job too, so it counts little until you confirm it."));
    if (!r.guesses.length) right.append(el("p", "local", "No guesses. Add years to your employers and schools in Your profile, then sort again."));
    r.guesses.slice(0, 15).forEach((p) => right.append(personRow(p, (m) => {
      const g = el("div", "tiers");
      p.guess.slice(0, 3).forEach((o) => g.append(btn(`Yes, at ${o}`, async () => { await relate([p.id], { history: "confirmed", shared: o }); await show(); })));
      g.append(btn("No", async () => { await relate([p.id], { history: "rejected" }); await show(); })); m.append(g);
    })));
    if (r.marked.length) {
      right.append(el("h3", "", "Marked by you"));
      r.marked.forEach((p) => right.append(personRow(p, (m) => m.append(tierButtons(p.id, p.rel.tier, show)))));
    }
    if (r.excluded.length) {
      right.append(el("h3", "", "Left out of networking"));
      r.excluded.forEach((p) => right.append(personRow(p, (m) => m.append(btn("Bring back", async () => { await relate([p.id], { exclude: false }); await show(); })))));
    }
    cols.append(left, right); b.append(cols); return b;
  }

  // ---------- who can help ----------
  function askButton(r, kind, ctx) {
    const b = btn("Draft a message", () => compose(r, kind, ctx));
    if (r.blocked) { b.disabled = true; b.title = r.blocked; b.onclick = null; }
    return b;
  }
  const blockedNote = (m, r) => { if (r.blocked) m.append(el("div", "nstop", r.blocked)); };

  async function who() {
    const r = await api("/api/net/who"), b = document.createDocumentFragment(), g = r.config.goal, set = r.config.targets.length || g.functions.length || g.keywords.length;
    const f = el("details", "card ncard goal"); f.open = !set;
    f.append(el("summary", "", set ? `Goal: ${r.goals[g.type]} · ${fmt(r.config.targets.length)} target companies · change` : "Set your goal and target companies"));
    const type = select(Object.entries(r.goals), g.type), level = select(r.levels.map((x) => [x, x]), g.level);
    const fns = el("div", "fns"), on = new Set(g.functions);
    r.functions.forEach((x) => { const l = el("label", "check"), c = el("input"); c.type = "checkbox"; c.checked = on.has(x); c.onchange = () => (c.checked ? on.add(x) : on.delete(x)); l.append(c, " " + x); fns.append(l); });
    const kw = input(g.keywords.join(", "), "payments, machine learning"), sign = input(r.config.sign_off, "Your first name");
    const targets = area(r.config.targets.map((t) => [t.name, ...t.aliases].join(", ")).join("\n"), 5, "Contoso Retail, Contoso\nOrbitly Cloud");
    const grid = el("div", "ngrid"), fw = el("div", "nf wide"); fw.append(el("span", "", "Functions you care about"), fns);
    grid.append(field("Goal", type), field("Level you are aiming for", level),
      field("Target companies", targets, "One per line, up to 50: name, then other names it goes by"),
      field("Keywords", kw, "Whole words looked for in title, company and what they can offer"), field("Sign messages as", sign), fw);
    const err = el("p", "err");
    f.append(grid, btn("Save goal", async () => {
      err.textContent = "";
      try {
        await api("/api/net/goal", { goal: { type: type.value, level: level.value, functions: [...on], keywords: listOf(kw.value) }, sign_off: sign.value,
          targets: targets.value.split("\n").map((l) => listOf(l)).filter((l) => l.length).map(([name, ...aliases]) => ({ name, aliases })) });
      } catch (e) { err.textContent = e.message; return; }
      await show();
    }, "solid"), err);
    b.append(f);
    if (!set) { b.append(el("p", "nlead", "Set a goal to see who can help. It stays in a file on this computer.")); return b; }

    const skipped = [];
    if (r.no_job) skipped.push(`${fmt(r.no_job)} of ${fmt(r.total)} contacts have no job on record, so they could not be judged`);
    if (r.excluded) skipped.push(`${fmt(r.excluded)} left out by you`);
    if (skipped.length) b.append(el("p", "nskip", skipped.join(". ") + ". Seniority and function are guessed from job titles."));
    if (r.coverage.length) {
      const c = el("section", "card ncard"); c.append(el("h3", "", "Your reach at each target"));
      const wrap = el("div", "twrap"), t = el("table", "score"), h = el("tr"); ["Company", "Reach", "Now", "Before", "Best contact"].forEach((x) => h.append(el("th", "", x))); t.append(h);
      for (const x of r.coverage) {
        const tr = el("tr"); tr.append(el("td", "", x.target)); const st = el("td"); st.append(el("span", "cov c-" + x.status.replace(" ", "-"), x.status)); tr.append(st, el("td", "", fmt(x.now)), el("td", "", fmt(x.before)));
        const td = el("td"); if (x.best) { const l = el("button", "nlink", x.best.name); l.onclick = () => openDrawer(x.best.id); td.append(l, " ", bandChip(x.best)); } else td.append("Try an introduction path"); tr.append(td); t.append(tr);
      }
      wrap.append(t); c.append(wrap, el("p", "local", "Covered: someone you know well. Thin: a medium tie at best. \"Before\" counts only past companies you added on a contact's card.")); b.append(c);
    }
    if (r.check.length) {
      const c = el("section", "card ncard"); c.append(el("h3", "", `Same company? (${fmt(r.check.length)})`), el("p", "local", "Not counted until you answer. Your answer is remembered."));
      r.check.slice(0, 10).forEach((x) => {
        const row = el("div", "nrow"), m = el("div", "nmain"); m.append(el("div", "", `${x.company} (${fmt(x.n)}) and ${x.target}`)); row.append(m);
        const g2 = el("div", "tiers"), say = (v) => async () => { await api("/api/net/company", { target: x.target, company: x.company, verdict: v }); await show(); };
        g2.append(btn("Same", say("same")), btn("Different", say("different"))); row.append(g2); c.append(row);
      });
      b.append(c);
    }
    const cols = el("div", "ncols");
    for (const l of r.lists) {
      const c = el("section", "card ncard"); c.append(el("h3", "", `${l.label} (${fmt(l.total)})`), el("p", "local", "Ask for: " + l.ask));
      const draw = (n) => l.people.slice(0, n).map((p) => personRow(p, (m) => {
        m.append(el("div", "nwhy", `${p.why} · rank ${p.rank} (closeness ${p.closeness}, fit ${p.relevance})`));
        if (p.also.length) m.append(el("div", "nalso", `Also under ${p.also.join(", ")}. Pick one ask.`));
        blockedNote(m, p); m.append(askButton(p, l.kind, { company: p.at }));
      }));
      const holder = el("div"); holder.append(...draw(6)); c.append(holder);
      if (l.people.length > 6) { const more = btn(`Show ${fmt(l.people.length)}`, () => { holder.replaceChildren(...draw(l.people.length)); more.remove(); }, "ghost"); c.append(more); }
      if (!l.people.length) c.append(el("p", "local", l.kind === "referral" ? "Nobody you know at least moderately works at a target. Try an introduction path." : "Nobody yet."));
      cols.append(c);
    }
    b.append(cols); return b;
  }

  // ---------- introduction paths ----------
  async function pathsTab() {
    const b = document.createDocumentFragment(), c = el("section", "card ncard");
    b.append(el("p", "nlead", "Open the person's LinkedIn profile yourself, select their mutual connections, copy, and paste the text here. This app never opens or reads LinkedIn."));
    const t = input(pathForm.target, "Their name"), co = input(pathForm.company, "Their company (optional)"), tx = area(pathForm.text, 7, "Asha Rao\nBen Li\nCara Diaz and 4 other mutual connections");
    const g = el("div", "ngrid"); const w = field("Mutual connections", tx, "Messy text is fine: only names that match your contacts are used"); w.classList.add("wide");
    g.append(field("Who do you want to meet?", t), field("Where do they work?", co), w); c.append(g);
    c.append(btn("Find the best introducer", async () => {
      pathForm = { target: t.value, company: co.value, text: tx.value }; pathRes = await api("/api/net/paths", pathForm); await show();
    }, "solid")); b.append(c);
    const r = pathRes; if (!r) return b;
    const out = el("section", "card ncard"); out.append(el("h3", "", `Who could introduce you to ${r.target}`));
    if (r.direct.length) { out.append(el("p", "ngood", "You may already know them. Write to them directly:")); r.direct.forEach((p) => out.append(personRow(p, (m) => { blockedNote(m, p); m.append(askButton(p, "advice", {})); }))); }
    if (r.weak) out.append(el("p", "nstop", "You do not know any of these people well. A weak introducer rarely helps: a short, honest note straight to the person, or a strong connector, is usually better."));
    if (!r.people.length) out.append(el("p", "local", "None of the pasted names match your contacts."));
    r.people.slice(0, 40).forEach((p) => {
      const row = personRow(p, (m) => {
        m.append(el("div", "nwhy", `Rank ${p.rank}: closeness ${p.closeness}` + (p.why.length ? ", " + p.why.join(", ") : "")));
        if (p.closeness < 45) m.append(el("div", "nalso", "Caution: weak tie"));
        if (p.near) m.append(el("div", "nalso", "The pasted name is close to this one, not identical"));
        if (p.namesakes > 1) {
          const x = el("div", "nalso", `${p.namesakes} of your contacts have this name. `);
          x.append(btn("It is this one", () => out.querySelectorAll(".nrow").forEach((e) => { if (e.dataset.g === p.group && e !== row) e.remove(); else if (e === row) x.remove(); }))); m.append(x);
        }
        blockedNote(m, p); m.append(askButton(p, "introduction", { target: r.target, company: r.company }));
      });
      row.dataset.g = p.group; out.append(row);
    });
    if (r.left_out) out.append(el("p", "local", `${fmt(r.left_out)} left out by you.`));
    if (r.unmatched.length) out.append(el("p", "local", "Not in your contacts (may include job titles or places): " + r.unmatched.join(", ")));
    b.append(out); return b;
  }

  // ---------- composing ----------
  function compose(r, kind, ctx) {
    const p = people()[r.id]; if (!p) return;
    const has = [["linkedin", (p.urls || []).some((u) => /linkedin\.com\/in\//i.test(u))], ["whatsapp", (p.phones || []).some((x) => x.startsWith("+"))],
                 ["text", (p.phones || []).some((x) => x.startsWith("+"))], ["email", (p.emails || []).length]].filter((x) => x[1]).map((x) => [x[0], CHANNEL[x[0]]]);
    const b = $("drawerBody"); b.textContent = "";
    b.append(el("h2", "", `Message to ${p.name}`), el("div", "meta", jobLine(p)));
    if (!has.length) { b.append(el("p", "nstop", "Your contacts hold no LinkedIn profile, number or email for them.")); return showDrawer(); }
    const k = select(Object.entries(KINDS), KINDS[kind] ? kind : "other"), ch = select(has, has[0][0]), why = area("", 3, "One real detail: what you worked on, what they said, why them");
    b.append(field("What is it for?", k), field("Send with", ch), field("Why this person, in your words", why, "The app never makes up a reason. You can also fill it in later."));
    b.append(btn("Make a starting draft", async () => {
      const res = await api("/api/net/ask", { act: "new", person_id: r.id, kind: k.value, channel: ch.value, reason: why.value, ctx });
      window.CS.closeDrawer(); focusAsk = res.id; tab = "outreach"; await show();
    }, "solid"), el("p", "local", "You edit and approve every message. Nothing is ever sent by this app."));
    showDrawer();
  }

  // ---------- outreach ----------
  const SAFE = /^(https:\/\/www\.linkedin\.com\/in\/|https:\/\/wa\.me\/\d+\?|sms:\+\d+\?|mailto:)/;
  const passes = { linkedin: "Opening tells LinkedIn which profile you are viewing. Paste the message there yourself.", whatsapp: "Opening passes their number and this message to WhatsApp.",
                   text: "Opening passes their number and this message to your text app.", email: "Opening passes their address and this message to your email app." };
  function askCard(a, r) {
    const c = el("article", "card ncard ask"); c.id = "ask_" + a.id;
    const step = (act, more) => async () => { await api("/api/net/ask", { act, id: a.id, ...(more || {}) }); await show(); };
    const h = el("div", "ntop");
    if (a.person) { const n = el("button", "nlink", a.name); n.onclick = () => openDrawer(a.person.id); h.append(n, bandChip(a.person)); } else h.append(el("b", "", a.name), el("span", "local", "no longer in your exports"));
    h.append(el("span", "tagl", a.kind_label + (a.follow ? " · follow-up" : ""))); c.append(h);
    if (a.person) c.append(el("div", "njob", jobLine(a.person)));
    const acts = el("div", "nacts");
    if (a.stage === "draft") {
      const t = area(a.text, 8); t.setAttribute("aria-label", "Message"); c.append(t);
      const ch = select((a.channels.length ? a.channels : [a.channel]).map((x) => [x, CHANNEL[x]]), a.channel); ch.setAttribute("aria-label", "Send with");
      a.checks.errors.forEach((x) => c.append(el("div", "nstop", x))); a.checks.warnings.forEach((x) => c.append(el("div", "nalso", x)));
      c.append(el("div", "local", `${a.checks.words} words when last saved`));
      const save = () => api("/api/net/ask", { act: "edit", id: a.id, message: t.value, channel: ch.value });
      acts.append(ch, btn("Approve this wording", async () => {
        await save();
        try { await api("/api/net/ask", { act: "approve", id: a.id, message: t.value }); } catch (err) { focusAsk = a.id; await show(); throw err; }
        await show();
      }, "solid"), btn("Save draft", async () => { await save(); focusAsk = a.id; await show(); }), btn("Discard", step("discard"), "ghost"));
    } else {
      c.append(el("div", "msg", a.text));
      if (a.stage === "queued") {
        acts.append(btn("Copy", async () => { await navigator.clipboard.writeText(a.text); toast("Copied"); }));
        if (SAFE.test(a.link)) { const o = el("a", "btn solid", `Open ${CHANNEL[a.channel]}`); o.href = a.link; if (a.link.startsWith("https:")) { o.target = "_blank"; o.rel = "noopener noreferrer"; } acts.append(o); }
        acts.append(btn("I sent it", step("sent")), btn("Edit", step("edit", { message: a.text, channel: a.channel }), "ghost")); c.append(el("p", "local", passes[a.channel]));
      } else if (a.stage !== "done") {
        c.append(el("div", "local", `Sent ${a.sent}${a.follow ? `, follow-up ${a.follow.sent}` : ""} with ${CHANNEL[a.channel]}`));
        if (a.stage === "follow" || a.stage === "late") acts.append(btn("Draft the one follow-up", async () => { await api("/api/net/ask", { act: "follow_up", id: a.id }); focusAsk = a.id; await show(); }, "solid"));
        for (const k in r.outcomes) acts.append(btn(r.outcomes[k], step("outcome", { outcome: k }), a.stage === "close" && k === "closed" ? "solid" : ""));
        if ((a.follow ? a.follow.sent : a.sent) === r.today) acts.append(btn("Undo: not sent", step("unsend"), "ghost"));
      } else {
        c.append(el("div", "local", `Sent ${a.sent}. ${r.outcomes[a.outcome]} on ${a.closed}.`)); acts.append(btn("Reopen", step("outcome", { outcome: "" }), "ghost"));
      }
    }
    c.append(acts); return c;
  }
  const STAGES = [["queued", "Ready to send"], ["draft", "Drafts to finish"], ["follow", "Follow up now"], ["late", "Follow-up overdue: send one or close"], ["close", "No reply: time to close"],
                  ["last", "Follow-up sent, waiting"], ["waiting", "Waiting for a reply"], ["done", "Finished"]];
  async function outreach() {
    const r = await api("/api/net/outreach"), b = document.createDocumentFragment(), by = {};
    r.asks.forEach((a) => (by[a.stage] = by[a.stage] || []).push(a));
    b.append(el("p", "nlead", "You send every message yourself. Limits: one open ask per person, 60 days before the next unless they replied warmly, one follow-up from day 7, then close."));
    if (!r.asks.length) b.append(el("p", "local", "Nothing here yet. Start from Who can help, Introduction paths or a contact's card."));
    for (const [k, title] of STAGES) {
      if (!by[k]) continue;
      const list = k === "done" ? by[k].slice().reverse() : by[k];
      const sec = el(k === "done" ? "details" : "section"); sec.append(el(k === "done" ? "summary" : "h3", "nsec", `${title} (${fmt(list.length)}${k === "queued" ? ` of ${r.queue_max}` : ""})`));
      const g = el("div", "ncols"); list.slice(0, 100).forEach((a) => g.append(askCard(a, r))); sec.append(g); b.append(sec);
    }
    const s = r.rate, rt = el("section", "card ncard"); rt.append(el("h3", "", "Reply rate by closeness"));
    if (!s.bands.length) rt.append(el("p", "local", `Shown after ${s.need} finished messages, because fewer says nothing. You have ${fmt(s.settled)} finished of ${fmt(s.sent)} sent.`));
    s.bands.forEach((x) => rt.append(el("p", "", `${x.band}: ${x.replied} of ${x.n} replied${x.n < 10 ? " (too few to compare)" : ` (${Math.round((100 * x.replied) / x.n)}%)`}`)));
    b.append(rt); return b;
  }

  // ---------- introductions to offer ----------
  async function intros() {
    const r = await api("/api/net/intros"), b = document.createDocumentFragment();
    b.append(el("p", "nlead", "People you know who could help each other. Neither is named to the other until both say yes."));
    b.append(el("p", "local", r.recorded ? `Matched on words shared between needs and offers you wrote down for ${fmt(r.recorded)} ${r.recorded === 1 ? "person" : "people"}.` : "Open a contact's card and write down what they need or can offer. Matches appear here."));
    const act = (body) => async () => { await api("/api/net/intro", body); await show(); };
    const cols = el("div", "ncols");
    for (const i of r.intros) {
      const c = el("article", "card ncard"); c.append(el("h3", "", `${i.needs.name} and ${i.offers.name}`), el("p", "local", "Topic: " + i.topic));
      for (const [side, kind, label] of [["needs", "intro-offer", "Offer it to"], ["offers", "intro-check", "Then ask"]]) {
        const s = i[side], row = el("div", "nrow"), m = el("div", "nmain"); m.append(el("div", "", `${label} ${s.name}`));
        const open = !i.done && (side === "needs" || i.needs.answer === "yes");
        m.append(el("div", "nwhy", s.answer ? `Said ${s.answer}` : i.asks[kind] ? "Message is under Outreach" : open ? "Not asked yet" : "Locked until the first person says yes")); row.append(m);
        if (open && !s.answer) {
          const g = el("div", "tiers"); if (!i.asks[kind]) g.append(btn("Draft the question", async () => { await api("/api/net/intro", { act: "ask", id: i.id, side }); tab = "outreach"; await show(); }));
          g.append(btn("Said yes", act({ act: "answer", id: i.id, side, yes: true })), btn("Said no", act({ act: "answer", id: i.id, side, yes: false }))); row.append(g);
        }
        c.append(row);
      }
      const acts = el("div", "nacts");
      if (i.text && !i.done) { const t = area(i.text, 9); t.setAttribute("aria-label", "Introduction message"); c.append(t); acts.append(btn("Copy", async () => { if (/\[[^\]\n]{2,}\]/.test(t.value)) return toast("Fill in the [gaps] first"); await navigator.clipboard.writeText(t.value); toast("Copied"); }, "solid"), btn("I introduced them", act({ act: "introduced", id: i.id }))); }
      if (i.done) c.append(el("p", "local", i.done === "introduced" ? "Introduced." : "Declined. Nothing more to do."));
      acts.append(btn("Remove", act({ act: "remove", id: i.id }), "ghost")); c.append(acts); cols.append(c);
    }
    for (const x of r.pairs) {
      const c = el("article", "card ncard"); c.append(el("h3", "", "In common: " + x.topic));
      c.append(personRow(x.needs, (m) => m.append(el("div", "nwhy", "Needs: " + x.needs.text))), personRow(x.offers, (m) => m.append(el("div", "nwhy", "Offers: " + x.offers.text))));
      c.append(btn("Start this introduction", act({ act: "start", key: x.key }), "solid")); cols.append(c);
    }
    b.append(cols); return b;
  }

  // ---------- the part of a contact's card that belongs here ----------
  window.CS.knowledge = (id, rel) => {
    const b = el("div"), again = () => openDrawer(id);
    b.append(el("p", "local", "How close are you? Your answer replaces the score."), tierButtons(id, rel.tier, again));
    const d = el("details", "know"); d.open = !!(rel.needs || rel.offers || rel.past_companies || rel.connector || rel.exclude || rel.shared); d.append(el("summary", "", "What you know about them"));
    const sh = input(rel.shared, "Contoso Retail, 2019"), nd = input(rel.needs, "a cloud architect"), of = input(rel.offers, "pricing advice"), pc = input((rel.past_companies || []).join(", "), "Contoso Retail, Orbitly Cloud");
    const tick = (label, on) => { const l = el("label", "check"), c = el("input"); c.type = "checkbox"; c.checked = !!on; l.append(c, " " + label); return [l, c]; };
    const [cl, cc] = tick("Good at introducing people", rel.connector), [xl, xc] = tick("Leave them out of networking", rel.exclude);
    d.append(field("Where you know each other from", sh, "Only if true: it can appear in a draft"), field("What they need", nd), field("What they can offer", of), field("Past companies", pc, "Comma between them"), cl, xl,
      btn("Save", async () => {
        const history = sh.value.trim() ? "confirmed" : rel.history === "confirmed" ? "" : rel.history || "";
        await relate([id], { shared: sh.value, history, needs: nd.value, offers: of.value, past_companies: listOf(pc.value), connector: cc.checked, exclude: xc.checked });
        toast("Saved on this computer"); if (!$("net").hidden) show(); again();
      }, "solid"), el("p", "local", "Saved in data/relationships.json. Never sent anywhere."));
    b.append(d, btn("Draft a message", () => compose({ id }, "other", { company: "" })));
    return b;
  };

  // ---------- tabs ----------
  const TABS = { closest: ["Closest people", closest], who: ["Who can help", who], paths: ["Introduction paths", pathsTab], outreach: ["Outreach", outreach], intros: ["Introductions to offer", intros] };
  let turn = 0;
  async function show() {
    const me = ++turn, nav = $("netTabs"); nav.textContent = "";
    for (const k in TABS) { const t = el("button", "ntab", TABS[k][0]); t.setAttribute("role", "tab"); t.setAttribute("aria-selected", String(k === tab)); t.onclick = () => { tab = k; show(); scrollTo(0, 0); }; nav.append(t); }
    let frag;
    try { frag = await TABS[tab][1](); } catch (err) { frag = el("p", "err", err.message); }
    if (me !== turn) return;                      // a newer click already took over
    const y = scrollY; box().replaceChildren(frag); scrollTo(0, y);
    if (focusAsk) { const c = $("ask_" + focusAsk); focusAsk = null; if (c) { c.scrollIntoView({ block: "center" }); c.classList.add("hot"); const t = c.querySelector("textarea"); if (t) t.focus({ preventScroll: true }); } }
  }
  window.CS.openNetworking = (t) => { if (t) tab = t; pathRes = null; return show(); };
})();
