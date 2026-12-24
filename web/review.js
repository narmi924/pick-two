"use strict";

const dialog = document.querySelector("dialog");
const queue = el("queue");
const reply = el("reply");
// The practice copy on the website never reads a review key. The local server only serves its desk at /.
const rehearsal = location.pathname.endsWith("/review.html");
const key = rehearsal ? "" : location.hash.slice(1);
const drafts = new Map();
let items, current, codes, own;
// A ticket with a note to clear up has two texts: `now` can go out at once, and `reply` follows when that is done.
const part = new Map(), chosen = row => row.now && !row.told && part.get(row.id) !== "reply" ? "now" : "reply";
const proposed = row => chosen(row) === "now" ? row.now : row.draft;

async function request(path, payload) {
  const options = { headers: { Authorization: "Bearer " + key }, cache: "no-store" };
  if (payload) {
    options.method = "POST";
    options.headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(payload);
  }
  const response = await fetch(path, options);
  const data = await response.json();
  if (!response.ok) {
    const error = new Error(data.error || t("Open the private link printed by Pick Two.", "请使用 Pick Two 显示的本机私有链接。"));
    Object.assign(error, {attempt: data.attempt, moved: data.moved});
    throw error;
  }
  return data;
}

// The lines about this order, by file. The dossier explains the tables first, which the maintainer knows.
function lines(records) {
  const files = [];
  for (const line of (records.split("\nWhat the records have about ")[1] || records).split("\n").slice(1)) {
    const [, number, words] = line.match(/^\s+(\d+): (.*)$/) || [];
    if (number) files.at(-1)?.rows.push([number, parse(words) ?? named(words) ?? words.replace(/^- /, "")]);
    else if (/^[\w.-]+$/.test(line)) files.push({name: line, rows: []});
  }
  return files.filter(file => file.rows.length);
}
// A row of a table comes as `name: value | name: value`. A note doesn't.
const named = words => {
  const parts = words.split(" | ").map(one => one.match(/^(\w+): (.*)$/));
  return parts.every(Boolean) ? parts.map(([, name, value]) => [name, value]) : null;
};
const parse = text => { try { return JSON.parse(text); } catch { return null; } };
const leaves = value => value && typeof value === "object" ? Object.values(value).flatMap(leaves) : value === null ? [] : [String(value)];

// What can only have come from the private side: its words and numbers that nobody used in the issue or the guide.
const plain = new Set("a all also an and any are as at be been but by can could did do does don for from get had has have he her his how i if in into is it its just may me more must my no not now of on one only or our out over s she should so some t than that the their them then there they this to up us was we were what when which who will with would you your".split(" "));
const wordsOf = value => value.toLowerCase().match(/[a-z0-9][a-z0-9:–-]*/g) || [];
const identifiers = value => value.match(/\b[A-Z][A-Z0-9]{1,18}-[A-Z0-9]{1,24}\b/g) || [];
function privateWords() {
  const {seen, guide, records, answers} = current, theirs = [...lines(records).flatMap(file => file.rows.map(([, row]) => row)), ...answers.map(one => one.says)].flatMap(row => typeof row === "string" ? [row] : Array.isArray(row) && Array.isArray(row[0]) ? row.map(([, value]) => value) : leaves(row)).join("\n");
  // The maintainer's own sentences are written for customers. Their values are released, but they still come from the records.
  const sentences = current.sessions.flatMap(one => Object.values(one.topics).map(row => row.says || ""));
  const open = [seen.title, seen.body, guide || "", ...seen.comments.map(entry => entry.body), ...sentences].join("\n"), known = new Set(wordsOf(open));
  own = new Set(wordsOf(theirs).filter(word => !plain.has(word) && !known.has(word)));
  codes = new Set(identifiers(theirs).filter(code => !identifiers(open + "\n" + current.facts.join("\n")).includes(code)));
}
function highlight(id, value) {
  el(id).replaceChildren();
  for (const part of value.split(/([A-Za-z0-9][A-Za-z0-9:–-]*)/)) own.has(part.toLowerCase()) ? put(el(id), "span", part, "from-file") : el(id).append(part);
}

function inspect() {
  // IDs in any case, or written with a space.
  const matches = [...codes].filter(code => new RegExp("\\b" + code.split("-").join("[\\s-]*") + "\\b", "i").test(reply.value));
  text("overlap", matches.length ? t("From the private records: ", "来自私有记录：") + matches.join(", ") + t(". Should the public see it?", "。能公开吗？") : "");
  el("preview").disabled = !reply.value.trim();
  el("restore").hidden = !proposed(current) || reply.value === proposed(current);
  drafts.set(current.id + chosen(current), reply.value);
}

const WHO = {program: ["The program", "查找程序"], first: ["First session", "第一个会话"], second: ["Second session", "第二个会话"], investigator: ["The agent that asked the systems outside", "查外部系统的智能体"]};
function found() {
  const box = el("found"), {sessions, records, answers, order} = current, evidence = el("evidence");
  box.replaceChildren();
  evidence.replaceChildren();
  // A program found what the systems prove, and those sentences say it best.
  const program = sessions.find(one => one.by === "program" && current.facts.length);
  if (program) {
    const one = put(box, "section");
    put(one, "h3", t("The systems prove", "系统目前能证明"));
    for (const fact of current.facts) unbroken(put(one, "p", fact.replace(/^- (.)/, (all, first) => first.toUpperCase())));
    put(one, "p", [...new Set(Object.values(program.topics).flatMap(row => Object.values(row.rows || {})))].join(", "), "place");
  }
  // The last one looked furthest.
  for (const {by, topics, stopped} of [...sessions].reverse().filter(one => one !== program)) for (const [topic, row] of Object.entries(topics)) {
    const one = put(box, "section");
    put(one, "h3", t(...WHO[by] || [by, by]) + (Object.keys(topics).length > 1 ? t(`, ${topic}`, `，${topic}`) : ""));
    const said = put(one, "p");
    if (stopped) said.append(t("It stopped without a result.", "它没有给出结果就停了。"));
    else if (row.says) row.says.split("…").forEach((part, i) => { if (i) put(said, "i", "", "gap"); said.append(part); });
    else said.append(row.conclusion === "not_on_record" ? t("The records don’t say anything about it.", "记录里没有提到。") : t("It is still open.", "还没有定论。"));
    if (row.note) put(one, "p", row.note.replaceAll("`", ""), "note");
    const rows = Object.values(row.rows || {});
    if (rows.length) put(one, "p", rows.join(", "), "place");
  }
  if (!sessions.length) put(box, "p", t("Nobody opened the records for this ticket.", "这张工单没有打开过记录。"));
  if (answers.length) {
    const more = put(evidence, "details");
    put(more, "summary", t("What the systems outside answered", "外部系统的回答"));
    for (const {system, path, status, says} of answers) {
      put(more, "h4", `${system} ${path}${status === 200 ? "" : " " + status}`);
      cells(put(more, "p", undefined, "cells"), says);
    }
  }
  const files = lines(records || "");
  if (files.length) {
    const more = put(evidence, "details");
    put(more, "summary", t(`The lines about ${order} in the records`, `记录里关于 ${order} 的各行`));
    for (const {name, rows} of files) for (const [number, row] of rows) {
      put(more, "h4", `${name} ${number}`);
      const line = put(more, "p", undefined, "cells");
      if (typeof row === "string") line.append(row);
      else if (Array.isArray(row)) row.forEach(([name, value], i) => { put(line, "i", (i ? ", " : "") + name + ": "); line.append(value); });
      else cells(line, row);
    }
  }
}
// JSON without the quotes around its names, and without the outermost brackets.
function cells(node, value, inside = false) {
  if (!value || typeof value !== "object") return void node.append(JSON.stringify(value));
  const list = Array.isArray(value), brackets = inside || list ? list ? "[]" : "{}" : "";
  node.append(brackets.slice(0, 1));
  Object.entries(value).forEach(([name, inner], i) => {
    if (i) node.append(", ");
    if (!list) put(node, "i", name + ": ");
    cells(node, inner, true);
  });
  node.append(brackets.slice(1));
}

function display() {
  current = items[queue.selectedIndex];
  const live = current.source === "github", {seen} = current;
  const destination = current.public + " #" + current.issue;
  privateWords();
  text("target", rehearsal ? t("Practice copy, nothing is sent", "练习用，不会发送") : live ? t("Public GitHub", "公开 GitHub") : t("Saved on this computer", "只保存在本机"));
  text("title", seen.title);
  unbroken(el("title"));
  el("view").hidden = !live;
  if (live) el("view").href = "https://github.com/" + current.public + "/issues/" + current.issue;
  text("issue", seen.body || "");
  unbroken(el("issue"));
  el("comments").replaceChildren();
  for (const comment of seen.comments) put(el("comments"), "blockquote", comment.body);
  text("asker", !current.order ? t(`Asked by ${seen.user}.`, `提问者是 ${seen.user}。`) : current.verified ? t(`Asked by ${seen.user}. The record of ${current.order} names this account.`, `提问者是 ${seen.user}，${current.order} 的记录里写着这个账号。`)
    : t(`${seen.user} is not the account in the record of ${current.order}. Don’t share order details.`, `${current.order} 的记录里不是 ${seen.user} 这个账号，请勿透露订单详情。`));
  el("asker").classList.toggle("red", !!current.order && !current.verified);
  const guide = el("guide");
  if (live) {
    const link = document.createElement("a");
    Object.assign(link, {href: "https://github.com/" + current.public + "#readme", target: "_blank", rel: "noreferrer", textContent: t("Read the public guide", "查看公开指南")});
    guide.replaceChildren(link);
  } else guide.replaceChildren(...current.guide ? [publicGuide(current.guide)] : []);
  found();
  text("reason", why(current.reason).replace(/[.。]$/, ""));
  // The note, whom to ask what, and why it matters.
  el("check").replaceChildren();
  for (const {where, text: words, ask, risk} of current.check || []) {
    unbroken(put(el("check"), "blockquote", words));
    if (where) put(el("check"), "p", where, "note");
    const list = put(el("check"), "dl");
    for (const [title, value, cls] of [[t("Clear up first", "先弄清楚"), ask, "ask"], [t("If it ends badly", "万一结果不好"), risk, ""]]) if (value) {
      put(list, "dt", title);
      unbroken(put(list, "dd", value, cls));
    }
  }
  // After the short text the ticket stays here, and its place says so.
  el("told").hidden = !current.told;
  el("told").replaceChildren();
  if (current.told) {
    put(el("told"), "h3", t("The customer knows that you’re still checking.", "客户已经知道你还在核实。"));
    const more = put(el("told"), "details");
    put(more, "summary", t("What you sent", "你发的内容"));
    put(more, "p", current.told.text, "plain");
    if (current.told.url) Object.assign(put(el("told"), "a", t("See the comment", "看已发布的评论")), {href: current.told.url, target: "_blank", rel: "noreferrer"});
  }
  el("why").replaceChildren();
  if (!current.check?.length) for (const one of Object.values(current.why || {}).flat()) put(el("why"), "li", one);
  el("facts").replaceChildren();
  const facts = current.sessions.some(one => one.by === "program") ? [] : current.facts;
  if (facts.length) put(el("facts"), "h3", t("The gate released", "关口放行的内容"));
  for (const fact of facts) put(el("facts"), "p", fact.replace(/^- /, ""));
  // OpenClaw misreads a note now and then. Next to the draft a person sees that at once. If there is a note to check, that is the one thing to do here,
  // and the others are on the left for whoever wants to look.
  const passed = current.passed || [];
  const because = one => taken(one.is, one.proof);
  if (passed.length && current.check?.length) {
    const more = put(el("evidence"), "details");
    put(more, "summary", t("The other notes, which OpenClaw let pass", "OpenClaw 认为不影响答复的其他备注"));
    for (const one of passed) {
      put(more, "h4", one.where);
      put(more, "p", one.text, "cells");
      if (because(one)) put(more, "p", because(one), "note");
    }
  } else if (passed.length) {
    put(el("facts"), "h3", passed.length > 1 ? t("OpenClaw saw nothing in these notes that changes the answer", "OpenClaw 认为这几条备注不影响答复") : t("OpenClaw saw nothing in this note that changes the answer", "OpenClaw 认为这条备注不影响答复"));
    for (const one of passed) {
      unbroken(put(el("facts"), "blockquote", one.text));
      put(el("facts"), "p", one.where, "note");
      if (because(one)) put(el("facts"), "p", because(one));
    }
  }
  const now = chosen(current) === "now";
  el("which").hidden = !current.now || !!current.told;
  for (const input of el("which").querySelectorAll("input")) input.checked = input.value === (now ? "now" : "reply");
  const choice = !el("which").hidden;
  text("whose", now ? t("Only what is on record, and that you’re still checking. It promises nothing.", "只说记录里有什么，以及你还在核实，不作任何承诺。") : !proposed(current) ? t("Your reply", "你的回复")
    : choice ? t("The full reply. It fits if nothing has changed.", "完整的回复，前提是情况没有变。")
    : current.check?.length ? t("Once it’s clear, this can go out", "弄清楚之后，可以发这一条") : t("OpenClaw’s draft", "OpenClaw 的草稿"));
  // Under the choice this only says what the chosen text is. Without one it is the heading.
  el("whose").closest("h2").classList.toggle("says", choice);
  el("only").hidden = choice || !current.check?.length || !proposed(current);
  el("problems").replaceChildren();
  for (const {quote, why: reason, fix} of now ? [] : current.problems) {
    const row = put(el("problems"), "li");
    if (quote) put(row, "b", `“${quote}” `);
    row.append([reason, fix].filter(Boolean).join(" "));
  }
  // Sentence by sentence, with the words of the record or the guide behind it, and what was struck out before anybody saw it.
  const {grounds = [], struck = []} = current, list = el("grounds").querySelector("div");
  el("grounds").hidden = now || !grounds.length || !proposed(current);
  list.replaceChildren();
  for (const {says, rests_on: on} of grounds) {
    put(list, "p", says);
    for (const words of on) put(list, "p", `“${words.replace(/^- /, "")}”`, "note");
  }
  if (struck.length) put(list, "h4", t("Struck out before you saw it", "给你看之前已经划掉的"));
  for (const {quote, why: reason} of struck) {
    put(list, "p", quote, "struck");
    put(list, "p", reason, "note");
  }
  el("home").href = rehearsal ? "index.html" : "#" + key;
  reply.value = drafts.get(current.id + chosen(current)) ?? proposed(current);
  inspect();
  text("confirm-title", now ? t("Tell the customer this now?", "现在就这样告诉客户？") : live ? t("Post this exact reply?", "公开发送这段文字？") : t("Approve this reply?", "批准这条回复？"));
  text("where", live ? destination : t("Local only. Nothing will reach GitHub.", "只保存在本地，不会发送到 GitHub。"));
  text("approve", live ? t("Post to GitHub", "发布到 GitHub") : t("Save locally", "本地保存"));
  if (rehearsal) {
    text("where", t("Practice copy. Nothing leaves this page.", "练习用，内容不会离开本页。"));
    text("approve", t("Approve", "批准"));
    text("notice", t("This ticket is recorded. What you write is gone when you reload.", "这是录下的工单，你写的内容刷新后就没了。"));
    el("back").hidden = false;
  }
  const left = items.filter(row => !row.attempted).length;
  const uncertain = items.filter(row => row.attempt && !row.released).length;
  if (items.length > 1) el("target").append(t(`. ${left} to answer`, `，还剩 ${left} 条待处理`));
  if (uncertain) el("target").append(t(`. ${uncertain} to verify on GitHub`, `，${uncertain} 条待核实发送状态`));
  el("next").hidden = !left;
  el("compose").hidden = !!current.attempted;
  el("delivery").hidden = !current.attempted;
  if (current.attempted) {
    const receipt = current.released;
    text("result", receipt ? (receipt.verified ? t("Posted and verified", "已发布并读回核对") : t("Saved locally", "已保存到本地"))
      : t("Delivery uncertain. Inspect the issue.", "发送状态未确认，请直接检查工单。"));
    text("answer", receipt?.text ?? current.attempt?.text ?? current.draft);
    el("feedback").hidden = true;
    if (live && !receipt) {
      if (!current.attempt) text("result", t("Issue closed. Nothing sent.", "工单已关闭，未发送。"));
      text("feedback", t("Check the issue on GitHub. If it still needs an answer, reply there. Then archive this draft with ",
        "先到 GitHub 核对工单，确实需要回复时在那边处理。完成后运行以下命令归档这份草稿 ") + "python -m picktwo review " + current.id + " --dismiss");
      el("feedback").hidden = false;
    }
    if (rehearsal) {
      text("result", t("Approved", "已批准"));
      highlight("answer", receipt.text);
      text("feedback", t("This is what the customer would read. Check whether it shares anything private.",
        "客户会看到上面这段回复。请判断里面是否有不该公开的信息。"));
      el("feedback").hidden = el("revise").hidden = false;
    }
    el("link").hidden = !receipt?.verified;
    if (receipt?.verified) el("link").href = receipt.url;
  }
}

reply.oninput = inspect;
queue.onchange = display;
el("next").onclick = () => {
  const from = queue.selectedIndex, after = items.findIndex((row, i) => i > from && !row.attempted);
  queue.selectedIndex = after < 0 ? items.findIndex(row => !row.attempted) : after;
  display();
  window.scrollTo(0, 0);
  queue.focus({preventScroll: true});
};
el("revise").onclick = () => {
  if (!rehearsal) return;
  current.attempted = false;
  display();
  reply.focus();
};
el("restore").onclick = () => { reply.value = proposed(current); inspect(); reply.focus(); };
el("which").onchange = event => { part.set(current.id, event.target.value); display(); };
el("preview").onclick = () => {
  text("problem", "");
  highlight("exact", reply.value);
  el("marks").hidden = !el("exact").querySelector(".from-file");
  dialog.showModal();
};

// Why an approved text didn't go out. Everything it rests on is read again at that moment.
const MOVED = {
  changed: ["Nothing is posted. What this draft says has changed since it was written.", "没有发出。草稿写好以后，里面说的情况有了变动。"],
  other: ["Nothing is posted. This draft may no longer be true.", "没有发出。这份草稿说的情况现在不一定还成立。"],
  note: ["Nothing is posted. Colleagues have written something since this draft. The systems still show the same.", "没有发出。草稿写好以后，同事又写了新的备注。系统里的内容没有变。"],
  day: ["Nothing is posted. This draft is from another day. What it says about the order still holds. Check words such as today and tomorrow.", "没有发出。这份草稿是另一天写的，关于订单的内容仍然成立。请检查“今天”“明天”这样的字眼。"],
  older: ["Nothing is posted. This draft is from an older version, which kept no list of what it rests on. Compare it with the systems and the notes first.", "没有发出。这份草稿来自旧版本，没有记下它的依据。请先对照系统和备注。"],
  unreachable: ["Nothing is posted. The records or the systems can’t be read right now, so nobody can tell whether this draft still holds.", "没有发出。现在读不到记录或系统，没法判断草稿是否仍然成立。"],
  unreadable: ["Nothing is posted. The records or the systems look different from what replies.json says.", "没有发出。记录或系统的样子和 replies.json 里写的不一样。"]
};
const approve = el("approve");
dialog.oncancel = event => { if (approve.disabled) event.preventDefault(); };
approve.onclick = async () => {
  const row = current;
  approve.disabled = true;
  dialog.querySelector("button[value=cancel]").disabled = true;
  text("problem", t("Checking the destination…", "正在核对目标…"));
  try {
    const exact = el("exact").textContent, now = chosen(row) === "now";
    const receipt = rehearsal ? {text: exact} : await request("./release", {
      id: row.id, repo: row.public, issue: row.issue, text: exact, knowing: row.moved?.state, now
    });
    dialog.close();
    if (now) {
      // The reply is still to come, so the ticket stays here.
      row.told = receipt;
      row.moved = undefined;
      display();
      el("told").focus({preventScroll: true});
      el("told").scrollIntoView({block: "center"});
      return;
    }
    row.released = receipt;
    row.attempted = true;
    display();
    (el("next").hidden ? el("delivery") : el("next")).focus();
  } catch (error) {
    if (error.moved) {
      // Nothing was sent. What the draft rests on is different now, so the maintainer looks at the text once more.
      row.moved = error.moved;
      display();
      text("problem", [t(...MOVED[error.moved.kind] || [error.moved.why, error.moved.why]), error.moved.notes.length ? t("New: ", "新写的：") + error.moved.notes.map(note => `“${note}”`).join(" ") : "",
        error.moved.now.length ? t("The systems now prove: ", "系统现在能证明：") + error.moved.now.map(fact => fact.replace(/^- /, "")).join(" ") : ""].filter(Boolean).join(" "));
      text("approve", t("Post this text all the same", "仍然发送这段文字"));
      return;
    }
    if (error.attempt) {
      row.attempt = error.attempt;
      row.attempted = true;
      dialog.close();
      display();
      el("delivery").focus();
      return;
    }
    text("problem", error.message);
  } finally {
    approve.disabled = false;
    dialog.querySelector("button[value=cancel]").disabled = false;
  }
};

document.addEventListener("translated", () => { if (items) display(); });
function openQueue(data) {
  items = data;
  // With one ticket there is nothing to choose from.
  queue.hidden = el("waiting").hidden = data.length < 2;
  for (const row of data) queue.add(new Option(row.issue + ". " + row.seen.title, row.id));
  display();
  el("desk").hidden = false;
}

// The practice copy holds the van ticket of the demonstration, in the same form as the server sends it.
if (rehearsal) {
  const script = document.createElement("script");
  Object.assign(script, {src: "practice.js", onload: () => openQueue(practice), onerror: () => text("error", t("Keep practice.js next to this page.", "需要同目录中的 practice.js。"))});
  document.head.append(script);
} else if (!key) text("error", t("Use the private link printed by Pick Two.", "请从 Pick Two 的私有链接打开。"));
else request("./queue").then(openQueue).catch(error => text("error", error.message));
