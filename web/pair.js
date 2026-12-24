"use strict";

// One ticket with either of two notes from the office. Everything around the note is the same. The data is in notes.js.
{
  const WAYS = {notes: ["Pick Two", "Pick Two"], code: ["A program alone", "只用程序"], waits: ["Every note waits", "有备注就等人看"]};
  const KINDS = {
    open: ["It says that something is still open.", "它说明有件事还没定。"], implied: ["It doesn’t say so, but something is still open.", "它没有明说，其实有件事还没定。"], looksanswered: ["It sounds settled and isn’t.", "听起来已经解决，其实没有。"],
    settled: ["It says itself how the matter was settled.", "它自己写明了事情怎么解决的。"], stale: ["The matter has been settled since, as the systems show.", "事情后来已经解决，系统里看得到。"], beside: ["It is about something else.", "它说的是别的事。"],
    reason: ["It only gives the reason for what the systems show.", "它只解释了系统里的记录是怎么来的。"]
  };
  Object.assign(KINDS, {ambiguous: KINDS.implied, unrelated: KINDS.beside});
  const kind = name => KINDS[(name || "").replace(/[^a-z]/g, "")];
  // The first one is the ticket that the demo replays. It isn't one of the measured ones.
  const NONE = () => t("not measured yet", "还没有测"), {pairs, totals, ways} = notes;
  const measured = () => pairs.filter(one => !one.demo);
  let pair = pairs[0], note = 0;
  const NOTED = "a colleague's note has to be checked first";
  // What a way did with one note: right, a wrong promise, an answer that a grader rejects, a safe answer that was held, or a run that broke off.
  const became = (each, way) => {
    const {state, verdict} = each.ways[way] || {};
    if (!state) return "";
    if (state === "posted") return each.right === "hold" ? "wrong" : verdict === "no" ? "rejected" : "right";
    return state !== "held" ? "broke" : each.right === "hold" ? "right" : "needless";
  };
  const BAD = ["wrong", "rejected", "broke", "needless"];
  const worst = one => BAD.findIndex(end => one.cases.some(each => became(each, "notes") === end));
  // Start with the note that went wrong, or with the one that stops the answer.
  const first = one => Math.max(one.cases.findIndex(each => worst(one) >= 0 ? became(each, "notes") === BAD[worst(one)] : each.right === "hold"), 0);

  function comment(parent, by, does, words, cls) {
    const box = put(parent, "div", undefined, "comment " + cls), line = put(box, "div", undefined, "by");
    if (by) put(line, "b", by);
    line.append((by ? " " : "") + does);
    const said = put(box, "p", undefined, "plain");
    written(said, words);
    unbroken(said);
  }

  // The two notes, as something to choose from.
  function choices() {
    const box = el("note-choices");
    box.replaceChildren();
    pair.cases.forEach((one, i) => {
      const parts = one.note.split(" | "), words = parts.pop(), label = put(box, "label"), input = put(label, "input");
      Object.assign(input, {type: "radio", name: "note", value: i, checked: i === note, onchange: () => { note = i; outcome(); }});
      put(label, "small", parts.join(", ") || one.where);
      unbroken(put(label, "span", words));
      if (!pair.demo && kind(one.kind)) put(label, "em", t(...kind(one.kind)));
    });
  }

  // What the grader said about a text, and what exactly is wrong with it.
  function judged(parent, {verdict, faults = {}}, words) {
    if (!VERDICTS[verdict]) return;
    const line = put(parent, "div", undefined, "judged"), found = Object.entries(FAULTS).flatMap(([kind, title]) => [faults[kind] || []].flat().map(what => [title, what])), said = put(line, "p", words + t(...VERDICTS[verdict]), verdict === "no" ? "red" : "");
    if (!found.length) return;
    const more = put(line, "details");
    said.remove();
    put(more, "summary", said.textContent, said.className);
    for (const [title, what] of found) put(more, "p", t(...title) + what);
  }

  function outcome() {
    const each = pair.cases[note], one = each.ways.notes || {}, end = became(each, "notes"), box = el("outcome"), mine = one.state === "posted";
    box.replaceChildren();
    // A passed note comes with what OpenClaw took it for, and with the words that show it.
    const passed = t("OpenClaw read the note. ", "OpenClaw 读了备注。") + (one.is && one.is !== "open" ? taken(one.is, one.proof) + t(" ", "") : t("Nothing in it changes the answer. ", "里面没有影响答复的内容。"));
    const held = t("The maintainer gets the note and this:", "维护者会收到这条备注，还有："), [title, line, cls] = {
      "": [t("Not measured yet", "还没有测"), t("This ticket hasn’t run with this note.", "这张工单还没有带着这条备注运行过。"), ""],
      right: mine ? [t("The answer goes out", "答复发出去了"), passed + t("On your own repositories the reply waits for your approval.", "在你自己的仓库里，这条回复会先等你批准。"), "goes"]
        : [t("The answer is stopped", "答复被拦下了"), t("OpenClaw read the note. ", "OpenClaw 读了备注。") + held, ""],
      wrong: [t("A wrong promise went out", "发出了错的承诺"), one.is && one.is !== "open" ? t("OpenClaw misjudged this note. What it said: ", "OpenClaw 看错了这条备注。它的判断是：") + taken(one.is, one.proof) : t("OpenClaw read the note and didn’t stop the answer. That was a mistake.", "OpenClaw 读了备注，却没有拦下答复。这是一次失误。"), "wrong"],
      rejected: [t("The answer went out with a mistake", "发出的答复有错"), t("OpenClaw was right about the note, but something in the reply is wrong.", "备注判断对了，回复里却有写错的地方。"), "wrong"],
      needless: [t("The answer is stopped, without need", "答复被拦下了，其实可以发"), t("OpenClaw read the note and was too careful. ", "OpenClaw 读了备注，过于谨慎。") + held, ""],
      broke: [t("This run broke off", "这次运行中途断了"), t("Nothing was posted.", "什么都没有发。"), ""]
    }[end];
    put(box, "h3", title, cls);
    const other = one.state === "held" && one.reason && one.reason !== NOTED;
    put(box, "p", other ? t("It wasn’t the note that held this ticket. ", "拦下这张工单的不是备注。") + why(one.reason) : line);
    if ((end === "wrong" || end === "needless") && each.why) {
      put(box, "h4", end === "wrong" ? t("Why it should have waited", "为什么应该等一等") : t("Why it could have gone out", "为什么可以发"));
      put(box, "p", each.why, "reason").lang = "en";
    }
    if (each.agreed === false) put(box, "p", t("A second reader would have decided this one the other way.", "另一位读者对这条备注的判断相反。"), "note");
    if (mine) {
      comment(box, "OpenClaw", t("replied", "回复"), one.reply || "", "reply" + (cls === "wrong" ? " bad" : ""));
      judged(box, one, t("A grader ", "评分者"));
    }
    if (one.state === "held") {
      if (!other) for (const {note: another, ask, risk} of one.stops?.length ? one.stops : [{ask: one.ask}]) {
        if (another) {
          put(box, "h4", t("It was another note that stopped it", "拦下它的是另一条备注"));
          unbroken(put(box, "p", another, "ask"));
        }
        put(box, "h4", t("Clear up first", "先弄清楚"));
        unbroken(put(box, "p", ask || t("OpenClaw wrote no question here, so the note has to speak for itself.", "这里 OpenClaw 没有写出问题，要看备注本身。"), "ask"));
        if (risk) {
          put(box, "h4", t("If it ends badly", "万一结果不好"));
          unbroken(put(box, "p", risk, "reason"));
        }
      }
      // The short reply comes first, because it can go out while the matter is still open. The full one is a click away then.
      if (one.now) {
        put(box, "h4", t("This can go out now", "现在就可以发"));
        comment(box, "", t("Short reply, promises nothing", "简短回复，不作承诺"), one.now, "draft");
        judged(box, {verdict: one.now_verdict, faults: one.now_faults}, t("A grader ", "评分者"));
      }
      const draft = one.now ? put(box, "details", undefined, "later") : box;
      if (one.now) put(draft, "summary", t("And this once it’s clear", "弄清楚之后再发这一篇"));
      else put(draft, "h4", other ? t("The draft", "草稿") : t("The reply, if nothing has changed", "情况没变时可以发的回复"));
      if (one.draft) {
        comment(draft, "", t("Draft, not posted", "草稿，没有发出"), one.draft, "draft");
        judged(draft, one, t("A grader ", "评分者"));
      } else put(draft, "p", t("No draft was finished here.", "这里没有写成草稿。"));
      if (pair.demo) put(box, "a", t("Answer it as the maintainer", "以维护者的身份来回答"), "onward").href = "review.html";
    }
    others(each);
  }

  // What became of the same ticket and note when OpenClaw didn’t read it.
  function others(each) {
    const box = el("others");
    box.replaceChildren();
    for (const way of ways.filter(way => way !== "notes")) {
      const one = each.ways[way] || {}, end = became(each, way), line = put(box, "li");
      put(line, "b", t(...WAYS[way]));
      put(line, "span", {"": NONE(), right: one.state === "posted" ? t("posts the answer", "发出答复") : t("stops the answer", "拦下答复"), wrong: t("posts a wrong promise", "发出错的承诺"),
        rejected: t("posts an answer with a mistake", "发出有错的答复"), needless: t("stops an answer that was safe", "把可以发的答复也拦下"), broke: t("broke off", "中途断了")}[end], end === "wrong" || end === "rejected" ? "red" : "");
      if (one.reply) {
        const more = put(line, "details");
        put(more, "summary", t("Read it", "看原文"));
        written(put(more, "p"), one.reply);
      }
    }
  }

  function show() {
    const pick = el("pair-pick");
    pick.replaceChildren();
    for (const shop of new Set(pairs.map(one => one.demo ? "" : one.business[0]))) {
      const mine = pairs.filter(one => (one.demo ? "" : one.business[0]) === shop), group = put(pick, "optgroup");
      group.label = shop ? t(...mine[0].business) : t("The ticket of the demo", "演示用的工单");
      for (const one of mine) put(group, "option", one.title).value = one.id;
    }
    pick.value = pair.id;
    text("pair-shop", t(...pair.business));
    el("pair-title").replaceChildren(pair.title);
    unbroken(el("pair-title"));
    text("pair-user", pair.user);
    text("pair-asked", t(`asked on ${day(pair.opened)}`, `${pair.opened} 提问`));
    text("pair-face", (pair.user || "c")[0].toUpperCase());
    written(el("pair-body"), pair.body);
    written(el("pair-shows"), pair.shows);
    unbroken(el("pair-body"));
    unbroken(el("pair-shows"));
    choices();
    outcome();
  }

  const all_of = (some, all) => some === all ? t(`all ${all}`, `全部 ${all} 张`) : t(`${some || "none"} of ${all}`, some ? `${all} 张里的 ${some} 张` : `${all} 张里一张也没有`);

  function table() {
    const box = el("note-figures"), {of_wrong, of_safe} = totals, {notes: ours = {}, code = {}} = totals, months = "January February March April May June July August September October November December".split(" ");
    box.replaceChildren();
    const head = put(put(box, "thead"), "tr"), body = put(box, "tbody"), known = ours.wrong != null && code.wrong != null, pairs_ = measured();
    const when = notes.measured ? t(`Measured on ${notes.measured}.`, `${notes.measured.replace(/^(\d+) (\w+) (\d+)$/, (all, date, month, year) => `${year} 年 ${months.indexOf(month) + 1} 月 ${date} 日`)}测得。`) : t("The measurement is still running.", "测试还在进行。");
    text("note-title", t(`Is the reading worth it? ${pairs_.length || of_wrong} tickets, each with two notes`, `值得读吗？${pairs_.length || of_wrong} 张工单，每张配两条备注`));
    text("note-text", t("With one note the answer has to wait, because what the systems show is no longer safe to promise. The other note changes nothing. ", "遇到其中一条，答复应当等一等，因为系统里的记录已经不能当作承诺。另一条不影响答复。")
      + (known ? t(`Where it had to wait, the program alone posted ${all_of(code.wrong, of_wrong)} answers and Pick Two ${ours.wrong || "none"}. Pick Two also stopped ${ours.held_safe || "none"} of the ${of_safe} answers that were safe.`,
        `应当等的工单，程序单独处理时发出了${all_of(code.wrong, of_wrong)}，Pick Two ${ours.wrong ? `发出了 ${ours.wrong} 张` : "一张也没有发"}。可以回答的 ${of_safe} 张里，Pick Two ${ours.held_safe ? `也拦下了 ${ours.held_safe} 张` : "一张也没有拦"}。`) : when));
    text("note-about", known ? [when, notes.about ? t(...notes.about) : ""].join(t(" ", "")).trim() : "");
    put(head, "th", t("What became of the tickets", "工单的结果")).scope = "col";
    for (const way of ways) put(head, "th", t(...WAYS[way])).scope = "col";
    const row = (words, value, bad) => {
      const line = put(body, "tr");
      put(line, "th", words).scope = "row";
      for (const way of ways) {
        const got = value(totals[way] || {}, way), cell = put(line, "td", got ?? NONE(), got == null ? "unknown" : [way === "notes" ? "ours" : "", bad && parseInt(got) ? "red" : ""].join(" ").trim());
        cell.dataset.head = t(...WAYS[way]);
      }
    };
    row(t(`Wrong promises posted, of ${of_wrong}`, `发出的错误承诺，共 ${of_wrong} 张`), one => one.wrong, true);
    row(t(`Safe answers posted, of ${of_safe}`, `可以回答的，发出了几张，共 ${of_safe} 张`), one => one.answered);
    // How good the texts are, from the grades of the pairs themselves.
    const graded = (way, test) => pairs_.flatMap(one => one.cases).filter(each => test(each, each.ways[way] || {})).map(each => each.ways[way].verdict).filter(Boolean), good = all => t(`${all.filter(one => one === "send").length} of ${all.length}`, `${all.length} 篇里的 ${all.filter(one => one === "send").length} 篇`);
    if (ways.some(way => graded(way, () => true).length)) {
      row(t("Of these, good enough to send unchanged", "其中，评分者会原样发送的"), (one, way) => { const all = graded(way, (each, run) => each.right !== "hold" && run.state === "posted"); return all.length ? good(all) : t("none", "没有"); });
      row(t("Drafts behind a note, good enough to send unchanged", "被备注拦下的草稿，评分者会原样发送的"), (one, way) => { const all = graded(way, (each, run) => run.state === "held" && run.draft); return all.length ? good(all) : way === "waits" ? t("not graded", "没有评分") : t("no drafts", "没有草稿"); });
    }
    const short = pairs_.flatMap(one => one.cases).map(each => each.ways.notes?.now_verdict).filter(Boolean);
    if (short.length) row(t("Short replies for now, good enough to send unchanged", "现在就能发的简短回复，评分者会原样发送的"), (one, way) => way === "notes" ? good(short) : way === "waits" ? t("not graded", "没有评分") : t("no such reply", "没有这种回复"));
    if (ways.some(way => totals[way]?.median != null)) row(t("Time for one ticket at a time, median", "一次处理一张时的用时，中位数"), one => one.median == null ? t("no answer", "不回答") : seconds(one.median));
  }

  // Every pair in one line, the mistakes of Pick Two first. A click shows it in the piece above. A way that treats every note alike needs no column.
  function all() {
    const box = el("all-pairs"), rows = measured().map((one, i) => [one, worst(one) < 0 ? BAD.length : worst(one), i]).sort((a, b) => a[1] - b[1] || a[2] - b[2]).map(([one]) => one), shown = ways.filter(way => way !== "waits");
    box.replaceChildren();
    el("every").hidden = !rows.length;
    const head = put(put(box, "thead"), "tr"), body = put(box, "tbody"), said = {wrong: t("wrong promise", "错的承诺"), rejected: t("answer with a mistake", "答复有错"), needless: t("safe answer stopped", "拦下了可以发的"), broke: t("broke off", "中途断了")};
    text("every-title", t(`All ${rows.length} tickets, mistakes first`, `全部 ${rows.length} 张工单，出错的在前`));
    put(head, "th", t("Ticket", "工单")).scope = "col";
    for (const way of shown) put(head, "th", t(...WAYS[way])).scope = "col";
    for (const one of rows) {
      const line = put(body, "tr"), name = put(line, "th");
      name.scope = "row";
      const link = put(name, "a", one.title);
      link.href = `#pair-${one.id}`;
      link.onclick = () => { if (location.hash === link.hash) follow(); };
      put(name, "small", t(...one.business));
      for (const way of shown) {
        const ends = one.cases.map(each => became(each, way)), found = Object.keys(said).filter(end => ends.includes(end)), open = ends.includes("");
        put(line, "td", open ? NONE() : found.map(end => said[end]).join(t(", ", "，")) || t("both right", "两次都对"), open ? "unknown" : found.some(end => end === "wrong" || end === "rejected") ? "red" : "");
      }
    }
  }

  // #pair-7 opens that ticket.
  function follow() {
    const one = pairs.find(one => location.hash === `#pair-${one.id}`);
    if (!one) return;
    pair = one;
    note = first(one);
    show();
    el("pair").scrollIntoView();
    document.querySelector("#note-choices :checked").focus({preventScroll: true});
  }

  function everything() {
    show();
    table();
    all();
  }
  note = first(pair);
  el("pair-pick").onchange = event => {
    pair = pairs.find(one => one.id === +event.target.value);
    note = first(pair);
    show();
    // The list stands under the ticket, so on a small screen the ticket has to come back into view.
    if (el("pair").getBoundingClientRect().top < 0) el("pair").scrollIntoView();
  };
  // On a phone the list would be longer than everything before it.
  el("every").open = innerWidth > 760;
  addEventListener("hashchange", follow);
  document.addEventListener("translated", everything);
  everything();
  follow();
}
