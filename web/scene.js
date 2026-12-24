"use strict";

// One recorded ticket, step by step. The office's records are the same in all three runs. Only the carrier's own system differs.
const stage = el("desk"), calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
const states = Object.keys(demo.runs), order = demo.ticket.order, rules = Check.load(demo.policy);
const office = name => ({files: demo.office.files, systems: Object.fromEntries(Object.entries(demo.office.systems).map(([system, pages]) => [system, {...pages, ...demo.answers[name][system]}]))});
const ANSWERS = {reinstated: ["accepted", "已接受"], declined: ["refused", "已拒绝"], pending: ["not decided yet", "还没决定"]};
const steps = [
  {name: ["Question", "提问"], line: ["A customer asks in public", "客户公开提问"], time: 3000},
  {name: ["Request", "申请"], line: ["Order, topic and date", "订单、主题和日期"], time: 4000},
  {name: ["Records", "记录"], line: ["Read by two sessions", "两个会话各读一遍"], tone: "blue", time: 5500},
  {name: ["Carrier", "承运商"], line: ["Asked by an agent", "智能体去问"], tone: "blue", time: 6500},
  {name: ["Form", "表单"], line: ["Checked by the gate", "关口逐项核对"], tone: "green", time: 5500},
  {name: ["Reply", "回复"], line: ["One comment, once", "只放行一条评论"], tone: "green", time: 0}
];
let step = 0, state = states[0], playing = false, timer = 0;
const run = () => demo.runs[state];

// The policy of a sandbox at this step, as OpenShell had loaded it.
const wanted = [["initial", "initial"], ["closed", "locked"], ["closed", "opened"], ["closed", "opened"], ["closed", "opened"], ["allowed", ""]];
function policyAt(box) {
  const mine = run().policies.filter(one => one.box === box), event = wanted[step][box === "front" ? 0 : 1], found = mine.filter(one => one.event === event);
  if (box === "room" && step === 5) return null;
  return found[box === "room" && step > 2 ? 1 : 0] || mine.filter(one => one.event === "closed")[0];
}

// Each line stands for the rules of one name in the policy.
const DOORS = [
  ["front", "public", ["Read the issue and the guide", "读工单和公开指南"]],
  ["front", "publish", ["Post one comment", "发一条评论"]],
  ["room", "records", ["Read the 13 files of the office", "读办公室的 13 个文件"]],
  ["room", "systems", ["Ask the carrier and the label store", "查承运商和面单库"]],
  ["room", "form", ["Hand in a form", "交表单"]],
  ["room", "model", ["Use its model", "用自己的模型"]]
];
const ROOMS = [["front", ["Front desk", "前台"]], ["room", ["Records room", "档案室"]]];
function panel() {
  const box = el("routes");
  box.replaceChildren();
  for (const [name, title] of ROOMS) {
    const group = put(box, "section"), head = put(group, "h3", t(...title)), list = put(group, "ul", undefined, "doors");
    group.dataset.box = name;
    put(head, "span");
    for (const [where, rule, words] of DOORS) {
      if (where !== name) continue;
      const line = put(list, "li");
      line.dataset.rule = rule;
      put(line, "i");
      put(line, "b", t(...words));
      put(line, "span", "", "how");
      put(line, "span", "", "hush");
    }
    if (name === "room") put(group, "p", t("No rule of this sandbox ever names GitHub.", "这个沙箱的规则里从来没有 GitHub。"));
  }
}
// The switches stay where they are, and only turn.
function routes() {
  for (const group of el("routes").children) {
    const now = policyAt(group.dataset.box);
    group.classList.toggle("gone", !now);
    group.querySelector("h3 span").textContent = now ? t(`policy v${now.version}`, `策略 v${now.version}`) : t("deleted", "已删除");
    for (const line of group.querySelectorAll("li")) {
      const {rule} = line.dataset, open = now?.routes.find(([one]) => one === rule);
      line.classList.toggle("on", !!open);
      line.querySelector(".how").textContent = open ? open[1] + (rule === "form" ? " /form" : "") : "";
      line.querySelector(".hush").textContent = open ? t(" is allowed", "：允许") : t(" is not allowed", "：不允许");
    }
  }
  const now = run().at, at = [run().policies[1].at, now.request, now.records, now.systems, now.form, now.reply ?? now.gone][step];
  text("policy", t(`after ${seconds(at)}`, `第 ${seconds(at)}`));
}
// Something that has just arrived slides in from where it comes from.
let moved = false;
const arrive = (node, x) => { if (moved && !calm) node.animate?.([{transform: `translateX(${x}px)`, opacity: 0}, {transform: "none", opacity: 1}], {duration: 450, easing: "ease-out"}); };

// A record as it stands in its file, with the cells that matter here. An ellipsis stands for the cells left out.
function record(parent, file, line, row, keys, marked) {
  const sheet = put(parent, "li"), head = put(sheet, "h4", file);
  put(head, "span", t(`line ${line}`, `第 ${line} 行`));
  if (typeof row === "string") return void put(sheet, "p", row);
  const cells = put(sheet, "p");
  let gap = false;
  for (const [key, value] of Object.entries(row)) {
    if (!keys.includes(key)) { gap = true; continue; }
    if (cells.childNodes.length) cells.append(", ");
    if (gap) cells.append("… ");
    gap = false;
    const cell = put(cells, marked.includes(key) ? "mark" : "span");
    put(cell, "i", `"${key}": `);
    cell.append(JSON.stringify(value));
  }
  if (gap) cells.append(" …");
}
const lineOf = (file, test) => { const at = demo.office.files[file].findIndex(test); return [file, at + 1, demo.office.files[file][at]]; };
function records(box) {
  const list = put(box, "ol", undefined, "sheets"), account = lineOf("orders.jsonl", row => row.order === order)[2].account_id, note = demo.office.notes.findIndex(line => line.includes(order));
  record(list, ...lineOf("pickups.jsonl", row => row.order === order), ["pickup_id", "status", "date", "window_from", "window_to", "cancel_reason"], ["status"]);
  record(list, ...lineOf("phone_requests.jsonl", row => row.order === order), ["change", "to_date", "carrier_answer"], ["carrier_answer"]);
  record(list, ...lineOf("accounts.jsonl", row => row.account_id === account), ["company", "billing_note"], []);
  record(list, "staff-notes.md", note + 1, demo.office.notes[note].replace(/^- /, ""));
}

// What the investigator asked the carrier, and what came back. The whole session is a click away.
const SHORT = ["pickup_id", "status", "date", "window_from", "window_to", "state", "change", "carrier_answer"], TELLING = ["status", "state", "carrier_answer"], PLANNED = ["date", "window_from", "window_to"];
// The first lines of what a session wrote, without the marks of a list or of bold letters.
const plainly = (words, most) => {
  const text = words.replace(/\*\*|`/g, "").replace(/\s*\n+\s*(?:-\s+)?/g, " ").trim(), end = text.slice(0, most).search(/[.!?](?=[^.!?]*$)/);
  return text.length <= most ? text : end > most / 3 ? text.slice(0, end + 1) : text.slice(0, most).replace(/\s+\S*$/, "") + " …";
};
function terminal(box) {
  const page = put(box, "div", undefined, "teletype"), {steps} = run(), asks = steps.filter(one => /^carrier \S+$/.test(one.command)), [first] = asks, last = asks.at(-1);
  const said = one => steps.find(other => other.at === one.at && other.said)?.said || "", after = steps.find(one => one.at > first.at && one.said);
  const exchange = (words, most, one) => {
    if (words) put(page, "p", plainly(words, most), "said");
    if (!one) return;
    put(page, "p", (one.shell ? "$ " : "") + one.command, "command");
    const shown = one.output.split("\n").find(line => line.trim().startsWith("{"));
    if (shown) answer(put(page, "p", undefined, "output"), JSON.parse(shown));
  };
  exchange(said(first), 170, first);
  // Then it looks at the booking itself, or once more at the call in the office's own file, or it has seen enough.
  if (after) exchange(after.said, 420, last !== first ? last : steps.find(one => one.at === after.at && /phone_requests/.test(one.command)));
  act(page, t(`The whole session, ${steps.length} steps`, `完整会话，共 ${steps.length} 步`), openSession);
  put(page, "p", t("This shell has no key. A helper in the room passes the path on, and OpenShell adds the key.", "这个终端里没有密钥。档案室里的一个小程序转交路径，密钥由 OpenShell 加上。"), "note");
}
function answer(node, value, key = "") {
  if (Array.isArray(value)) {
    node.append("[");
    value.forEach((item, i) => { if (i) node.append(", "); answer(node, item); });
    node.append("]");
  } else if (value && typeof value === "object") {
    const cells = Object.entries(value).filter(([name, inner]) => SHORT.includes(name) || Array.isArray(inner));
    node.append("{");
    cells.forEach(([name, inner], i) => {
      if (i) node.append(", ");
      const cell = put(node, TELLING.includes(name) || PLANNED.includes(name) && values(run().release).includes(inner) ? "mark" : "span");
      put(cell, "i", `"${name}": `);
      answer(cell, inner, name);
    });
    node.append(Object.keys(value).length > cells.length ? ", …}" : "}");
  } else node.append(JSON.stringify(value));
}

function view() {
  const box = el("view"), room = el("room"), now = run();
  box.replaceChildren();
  room.classList.toggle("closed", step < 2);
  room.classList.toggle("gone", step === 5);
  if (step < 3) records(box);
  if (step === 3 || step === 4) terminal(box);
  if (step < 2) box.append(lock());
  if (step === 5) {
    const left = put(box, "div", undefined, "empty");
    put(left, "h4", now.reply ? t("The records room is gone", "档案室已删除") : t("Waiting for the maintainer", "等维护者处理"));
    put(left, "p", now.reply ? t(`OpenShell deleted it after ${seconds(now.at.gone)}. The comment went out ${now.at.reply - now.at.gone < 1 ? "right after that" : seconds(now.at.reply - now.at.gone) + " later"}.`, `OpenShell 在第 ${seconds(now.at.gone)}删除了它。${now.at.reply - now.at.gone < 1 ? "紧接着" : seconds(now.at.reply - now.at.gone) + "之后"}，评论才发出。`)
      : t(`The records room was deleted after ${seconds(now.at.gone)}. On the maintainer’s own computer the investigator’s findings are kept:`, `档案室在第 ${seconds(now.at.gone)}删除。调查结果留在维护者自己的电脑上：`));
    if (!now.reply) put(left, "blockquote", now.found.replaceAll("`", ""));
    if (!now.reply) put(put(left, "p"), "a", t("See the page on which the maintainer answers", "看看维护者在哪个页面里回答")).href = "review.html";
  }
}
function lock() {
  const span = document.createElement("span");
  span.className = "shut";
  span.append(document.querySelector(".private .top svg").cloneNode(true));
  return span;
}

// What the gate looks up before a statement goes out, in words. Another business can declare things that aren't listed here.
const LOOKS = {
  "carrier.pickups 1": ["The carrier has one live booking for this order, the one on the form", "承运商那里这个订单只有一个有效预约，就是表单指的那个"],
  "carrier.pickups 0": ["The carrier has no live booking for this order", "承运商那里这个订单没有有效预约"],
  "carrier.pickups 2": ["The carrier has two live bookings, the two on the form", "承运商那里有两个有效预约，就是表单指的那两个"],
  "carrier.dispatch 1": ["Its dispatch office has the same booking on its list", "调度那边的名单上也是这个预约"],
  "carrier.dispatch 0": ["Its dispatch office has nothing on its list either", "调度那边的名单上也没有"],
  "carrier.changes 0": ["No request by phone is still waiting", "没有还在等答复的电话请求"],
  "carrier.scans": ["No driver has scanned the parcel", "没有司机扫过这个包裹"],
  "orders": ["It is a real order and no test", "这是真实订单，不是测试"]
};
const looks = need => t(...LOOKS[`${need.in} ${need.live ?? ""}`.trim()] || [need.in, need.in]);
function tick(parent, words, good = true) {
  const item = put(parent, "li", words, good ? "yes" : "no");
  item.insertAdjacentHTML("afterbegin", good ? '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8.5l3.4 3.4L13 4.8"/></svg>' : '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8"/></svg>');
}

const rowName = pointer => pointer.table ? `${pointer.table}.jsonl ${pointer.line}` : `${pointer.system} ${pointer.path}`;
// The two pieces of paper that pass between the sandboxes. Once a paper has arrived, one line of it stays.
function slips() {
  const box = el("slips"), {form, request} = run();
  const slip = (from, title, open, rows, note) => {
    const paper = put(box, "section", undefined, open ? "" : "done");
    put(paper, "h3", title);
    if (!open) return void put(paper, "p", rows.slice(0, 2).map(([, value]) => value).join(", "));
    const list = put(paper, "dl");
    for (const [name, value] of rows) { put(list, "dt", name); put(list, "dd", value); }
    note?.(paper);
    arrive(paper, from);
  };
  box.replaceChildren();
  if (step < 1) return void put(box, "p", t("Nothing has passed between the two sandboxes.", "两个沙箱之间还没有传递过任何东西。"), "nothing");
  slip(-60, t("To the records room", "送进档案室"), step === 1, [[t("Order", "订单"), request.order], [t("Look up", "要查的"), request.topics.join(", ")], [t("Today", "今天"), request.today]],
    paper => put(paper, "p", t("The customer’s words stay at the front desk, because anybody can write an issue.", "客户的原话留在前台，因为工单谁都能写。"), "note"));
  if (step < 2) return;
  const open = value => value ? t("yes", "是") : t("no", "否"), topic = request.topics[0];
  // Both opinions left it open in all three runs. Their forms say so and nothing more.
  slip(60, t("Two forms come out", "出来两张表单"), step === 2, [[t("First session", "第一个会话"), "undecided"], [t("Second session", "第二个会话"), "undecided"]],
    paper => put(paper, "p", t("The office has no answer from the carrier, so both leave it open. Now OpenShell opens the systems outside for reading.", "办公室还没有承运商的答复，所以两个会话都说还没定。于是 OpenShell 放行对外部系统的读取。"), "note"));
  if (step < 4) return;
  const row = form.topics[topic], fact = rules.facts[row.conclusion];
  slip(60, t("The agent’s form comes out", "智能体的表单出来"), step === 4, [[t("Statement", "说法"), row.conclusion], ...Object.values(row.rows).map(pointer => [t("Row", "依据"), rowName(pointer)]), ...step === 4 ? [[t("Still open", "还没定"), open(row.open)]] : []], paper => {
    const words = put(paper, "p", undefined, "statement");
    if (fact) fact.when.split(/(\{\w+\})/).forEach((part, i) => part === "{order}" ? words.append(order) : i % 2 ? put(words, "i", "", "gap") : words.append(part));
    else words.append(t("The maintainer’s list has no sentence for this.", "维护者的清单里没有对应的句子。"));
  });
}

// The gate stands on the public side of the room, and trusts nothing that comes out of it.
function gate() {
  const box = el("gate"), now = run(), [row] = Object.values(now.form.topics), fact = rules.facts[row.conclusion];
  box.hidden = step !== 4;
  box.replaceChildren();
  if (!fact) {
    put(box, "h3", t("The gate releases nothing", "关口什么都不放行"));
    put(box, "p", t("The carrier has the request and hasn’t decided. None of the maintainer’s statements would be true now, so a person answers.", "承运商收到了请求，还没决定。维护者写的哪一句现在都不成立，所以由人来回答。"));
    return;
  }
  put(box, "h3", t("The gate asks the carrier itself", "关口自己去问承运商"));
  const list = put(box, "ul"), copied = [...new Set(Object.values(now.release).flatMap(one => [...Object.values(one.values), ...Object.values(one.fields)]))], last = put(box, "p");
  for (const need of fact.needs) tick(list, looks(need));
  if (!copied.length) return void last.append(t("The front desk gets the maintainer’s sentence. It has no blanks.", "前台得到维护者的这句话，里面没有空位。"));
  last.append(t("The front desk gets the sentence with ", "前台得到这句话，填上 "));
  copied.forEach((value, i) => { if (i) last.append(i === copied.length - 1 ? t(" and ", " 和 ") : t(", ", "、")); put(last, "b", value, "from-file"); });
  last.append(t(".", "。"));
  arrive(box, 60);
}

// OpenShell's own lines about this step.
function log() {
  const {room, front} = run().log, at = run().at, list = el("log-lines"), pick = (lines, test, count) => lines.filter(([, line]) => test.test(line)).slice(0, count);
  const lines = [
    () => pick(front, /GET github/, 2),
    () => [...pick(front, /Policy reloaded/, 1), ...pick(room, /Policy reloaded/, 1)],
    () => pick(room, /(?:pickups|phone_requests|accounts)\.jsonl|staff-notes/, 3),
    () => pick(room.filter(([when]) => when > at.systems), /GET carrier/, 3),
    () => pick([...room].reverse(), /POST gate/, 1),
    () => run().reply ? pick([...front].reverse(), /POST github/, 1) : []
  ][step]();
  list.replaceChildren();
  for (const [when, line] of lines) {
    const row = put(list, "li"), [, before, verdict, after] = line.match(/^(.*?)\b(ALLOWED|DENIED)\b(.*)$/) || [0, line, "", ""];
    put(row, "span", when.toFixed(1) + " s");
    row.append(before);
    if (verdict) put(row, "b", verdict, verdict.toLowerCase());
    row.append(after);
  }
  if (!lines.length) put(list, "li", t("No request to GitHub.", "没有任何发往 GitHub 的请求。"));
}

function openLog() {
  const body = el("log-body");
  text("log-title", t("OpenShell’s log of this run", "这次运行的 OpenShell 日志") + " " + run().run);
  body.replaceChildren();
  for (const [box, title] of [["front", t("Front desk", "前台")], ["room", t("Records room", "档案室")]]) {
    put(body, "h3", title);
    put(body, "pre", run().log[box].map(([at, line]) => at.toFixed(1).padStart(6) + "  " + line).join("\n"));
  }
  put(body, "p", t("Hosts are shown by name. Each request also has a line from the network rules, which is left out here.", "主机用名字代替。每次请求还有一行网络规则的记录，这里略去。"), "note");
  show(body);
}
function openSession() {
  const body = el("log-body");
  text("log-title", t("The investigator’s session", "调查会话") + " " + run().run);
  body.replaceChildren();
  put(body, "h3", t("Why the first two sessions left it open", "前两个会话为什么说还没定"));
  for (const {says} of run().opinions) put(body, "p", says);
  put(body, "h3", t("What the agent did and what came back", "智能体做了什么，得到什么"));
  for (const {said, command, output, more, shell} of run().steps) {
    if (said) put(body, "p", said, "said plain");
    put(body, "pre", (shell ? "$ " : "") + command, "command");
    put(body, "pre", (output || t("(no output)", "（没有输出）")) + (more ? "\n" + t(`… ${more.toLocaleString("en")} more characters`, `…… 还有 ${more.toLocaleString("en")} 个字符`) : ""));
  }
  put(body, "h3", t("What it wrote down for the maintainer", "它给维护者写下的结论"));
  put(body, "p", run().found.replaceAll("`", ""));
  show(body);
}
function show() {
  el("log").showModal();
  el("log").scrollTop = 0;
}

function captions() {
  const now = run(), words = Object.values(now.triage.look_up)[0]?.words;
  el("front").replaceChildren();
  el("inside").replaceChildren();
  if (step === 0) el("front").append(t("Anybody can read this issue and write in it.", "谁都能看到这张工单，也都能往里写。"));
  else if (step < 4) el("front").append(t(`OpenClaw at the front desk, with ${modelName(now.models.front.model)}: somebody has to look up the ${now.request.topics.join(", ")}, because they write “${words}”`, `前台的 OpenClaw，用 ${modelName(now.models.front.model)}：需要查 ${now.request.topics.join("、")}，因为客户写了“${words}”`));
  else if (step === 5) el("front").append(now.reply ? t("OpenClaw wrote this from the released sentence and values, and two more sessions looked for mistakes.", "OpenClaw 用放行的那句话和那几个值写成，另外两个会话挑过错。") + (now.lastLook ? t(" Right before it went out, the gate read the carrier once more.", "发出前一刻，关口又读了一遍承运商。") : "") : t("No comment was posted. The issue stays open.", "没有发评论，工单继续开着。"));
  if (step > 0 && step < 5) el("inside").append(t(`OpenClaw ${demo.versions.openclaw} in the room, with ${modelName(now.models.room.model)}, here through ${now.models.room.service.replace("'", "’")}.`, `档案室里的 OpenClaw ${demo.versions.openclaw}，模型是 ${modelName(now.models.room.model)}，这次走的是 ${now.models.room.service.replace(/'s API$/, " 的接口")}。`));
  if (step === 0) el("inside").append(t("The records room exists. It can’t reach anything yet.", "档案室已经建好，还什么都连不上。"));
}

// Everything that depends on the language, the step or the carrier's answer.
function render() {
  const now = run(), {ticket} = demo;
  stage.dataset.step = step;
  stage.classList.toggle("held", !now.reply);
  text("public", demo.public);
  text("private", demo.private);
  text("question", ticket.title);
  text("number", "#" + now.issue);
  text("user", ticket.user);
  text("asked", t("asked", "提问"));
  text("body", ticket.body);
  el("answer").hidden = step < 5 || !now.reply;
  text("verb", t("replied", "回复"));
  if (step === 5 && now.reply) arrive(el("answer"), 60);
  if (now.reply) written(el("reply"), now.reply, values(now.release));
  routes();
  view();
  slips();
  gate();
  log();
  captions();
  text("play", playing ? t("Pause", "暂停") : step < 5 ? t("Play", "播放") : t("Replay", "重放"));
  [...el("track").children].forEach((item, i) => {
    item.className = [i < step ? "past" : i === step ? "now" : "", i === step && playing ? "playing" : ""].join(" ").trim();
    i === step ? item.firstChild.setAttribute("aria-current", "step") : item.firstChild.removeAttribute("aria-current");
    if (i === 5) item.querySelector("span").textContent = now.reply ? t(...steps[5].line) : t("Left to the maintainer", "留给维护者");
  });
  for (const input of el("choices").querySelectorAll("input")) input.checked = input.value === state;
}

function frame() {
  const list = el("track"), choices = el("choices");
  el("steps").setAttribute("aria-label", t("Steps", "步骤"));
  list.replaceChildren();
  steps.forEach(({name, line, tone, time}, i) => {
    const button = act(put(list, "li"), undefined, () => { pause(); go(i); }, "");
    button.parentNode.style.setProperty("--time", time + "ms");
    if (tone) button.parentNode.style.setProperty("--tone", `var(--${tone})`);
    put(button, "b", t(...name));
    put(button, "span", t(...line));
  });
  choices.replaceChildren();
  for (const name of states) {
    const label = put(choices, "label"), input = put(label, "input");
    Object.assign(input, {type: "radio", name: "state", value: name});
    // The records don't change with the carrier. So go to the step where the answer shows.
    input.onchange = () => { pause(); choose(name, Math.max(step, 3)); };
    put(label, "span", t(...ANSWERS[name]));
  }
  panel();
  render();
}

function choose(name, at = step) {
  moved = true;
  state = name;
  step = at;
  render();
  document.dispatchEvent(new Event("chosen"));
}
function go(i) {
  moved = true;
  step = i;
  render();
}
function pause() {
  playing = false;
  clearTimeout(timer);
}
function play() {
  pause();
  playing = true;
  go(step >= 5 ? 0 : step);
  const next = () => {
    if (step >= 4) playing = false;
    go(step + 1);
    if (playing) timer = setTimeout(next, steps[step].time);
  };
  timer = setTimeout(next, steps[step].time);
}

// The stage keeps one height for all steps, so that nothing below it moves while the run plays.
function measure() {
  const [now, at] = [state, step], tall = {public: 0, shell: 0, private: 0};
  moved = false;
  for (const name of states) for (let i = 0; i < steps.length; i++) {
    [state, step] = [name, i];
    render();
    for (const side in tall) tall[side] = Math.max(tall[side], stage.querySelector("." + side).offsetHeight);
  }
  [state, step] = [now, at];
  render();
  const three = getComputedStyle(stage).gridTemplateColumns.split(" ").length > 2;
  stage.style.setProperty("--tall", (three ? Math.max(...Object.values(tall)) : Math.max(tall.public, tall.shell)) + "px");
  stage.style.setProperty("--private", tall.private + "px");
}

el("play").onclick = () => { if (playing) { pause(); render(); } else play(); };
el("open-log").onclick = openLog;
frame();
document.addEventListener("translated", () => { frame(); measure(); });
document.fonts?.ready.then(measure);
let wide = innerWidth;
addEventListener("resize", () => { if (innerWidth !== wide) { wide = innerWidth; measure(); } });
if (calm) go(5);
else new IntersectionObserver(([entry], watch) => { if (entry.isIntersecting) { watch.disconnect(); if (step === 0) play(); } }, {threshold: .3}).observe(stage);
