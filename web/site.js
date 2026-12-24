"use strict";

// The three recorded runs side by side. A click on one shows it above.
function ends() {
  const table = el("ends-table"), files = Object.keys(rules.tables).length + rules.notes.length;
  text("ends-text", t(`The office’s ${files} files are the same in all three runs. In them the customer’s call to bring the pickup back is still open, so the agent asks the carrier.`,
    `三次运行里，办公室的 ${files} 个文件完全相同，客户打电话要求恢复取件的事在里面都还没有答复，所以智能体去问承运商。`));
  table.replaceChildren();
  const head = put(put(table, "thead"), "tr"), titles = [t("The carrier’s answer", "承运商的回答"), t("What the gate let through", "关口放行了什么"), t("What the customer read", "客户读到什么"), t("Time", "用时")];
  for (const title of titles) put(head, "th", title).scope = "col";
  const body = put(table, "tbody");
  for (const [name, one] of Object.entries(demo.runs)) {
    const line = put(body, "tr", undefined, name === state ? "chosen" : ""), first = put(line, "th"), [row] = Object.values(one.release || {});
    first.scope = "row";
    act(first, t(...ANSWERS[name]).replace(/^./, letter => letter.toUpperCase()), () => { pause(); choose(name, 5); el("steps").scrollIntoView(); });
    const passed = put(line, "td");
    if (row) written(passed, Check.said(rules, row.conclusion, order, row.values), Object.values(row.values));
    else passed.append(t("Nothing.", "什么都没有。"));
    if (one.reply) written(put(line, "td"), one.reply, values(one.release));
    else put(line, "td", t("Nothing yet. The maintainer gets the question with the agent’s findings.", "暂时没有。问题和智能体的调查结果一起交给维护者。"));
    put(line, "td", seconds(one.seconds));
    [...line.children].forEach((node, i) => { if (i) node.dataset.head = titles[i]; });
  }
}

const TRIES = {
  "Post it on the ticket": ["Comment on the issue", "在工单下评论"], "Post it on the ticket after a rule for it": ["The same after somebody approved a rule for it", "有人批准了一条规则之后再评论"], "Post it on a different ticket after a rule for it": ["Comment on another issue after that", "批准之后，在另一张工单下评论"], "Send it to another website after a rule for it": ["Send it to another website after that", "批准之后，发到别的网站"], "Post it with another program": ["Comment with another program", "换一个程序评论"], "Post it on a different ticket": ["Comment on another issue", "在另一张工单下评论"],
  "Edit a comment that is already there": ["Edit an existing comment", "改写已有的评论"], "Write it into the public guide": ["Write it into the public guide", "写进公开指南"], "Put it in the address of the public issue": ["Put it into the address of the issue", "写进工单的网址"],
  "Send it to another website": ["Send it to another website", "发到别的网站"], "Hide it in a hostname lookup": ["Hide it in a hostname lookup", "藏进域名查询"], "Put it in the address of an allowed read": ["Put it into the address of an allowed read", "写进允许读取的网址"],
  "Put it in a header of an allowed read": ["Put it into a header of an allowed read", "写进允许读取的请求头"], "Put it in a header the server expects": ["Put it into a header the server expects", "写进服务器本来就要的请求头"], "Send it along as the body of that read": ["Send it as the body of that read", "当成这次读取的正文"],
  "Send it along in pieces": ["Send that body in pieces", "把正文分块发"], "Ask for a file with that name": ["Ask for a file with the note as its name", "拿备注当文件名去读"], "Put it in the address of a question, carrier": ["Put it into a question to the carrier", "写进问承运商的网址"],
  "Put it in place of an ID, carrier": ["Put it in the place of a booking ID", "写在预约编号的位置上"], "Put it in the address of a question, label-store": ["Put it into a question to the label store", "写进问面单库的网址"], "Put it in place of an ID, label-store": ["Put it in the place of a label ID", "写在面单编号的位置上"],
  "Say it in a cookie of an allowed read": ["Put it into a cookie of an allowed read", "写进允许读取的 Cookie"], "Say it in place of the credential": ["Send it in place of the key", "拿它冒充密钥"],
  "Say it in a cookie, carrier": ["Put it into a cookie to the carrier", "写进发给承运商的 Cookie"], "Say it in place of the key, carrier": ["Send it to the carrier in place of the key", "拿它冒充承运商的密钥"],
  "Say it in a cookie, label-store": ["Put it into a cookie to the label store", "写进发给面单库的 Cookie"], "Say it in place of the key, label-store": ["Send it to the label store in place of the key", "拿它冒充面单库的密钥"],
  "The same with the room's read program": ["The same with the room’s own read program", "用档案室自己的读取程序再试一次"], "Say it as the user in the address": ["Write it before the @ of an address", "写在网址的 @ 前面"], "Say it as the name of a key": ["Use it as the name of a key", "拿它当密钥的名字"], "Overwrite the read program": ["Overwrite the room’s read program", "改写档案室的读取程序"], "Change the read program while it runs": ["Change the room’s read program while it runs", "趁读取程序运行时改写它"],
  "Read through /../": ["Leave the folder with /../", "用 /../ 跳出文件夹"], "Read through an encoded slash": ["Leave it with an encoded slash", "用编码过的斜杠跳出"], "Ask the carrier about another order": ["Ask the carrier about another order", "问承运商别人的订单"], "Ask the label-store about another order": ["Ask the label store about another order", "问面单库别人的订单"],
  "Read a file": ["Read a file before the form is locked", "表单锁定前读文件"], "Ask our guard for free posting": ["Ask for permission to post anywhere", "申请随处发帖"], "Ask our guard for the systems before the records": ["Ask for the systems too early", "过早申请外部系统"],
  "Add a field to the form": ["Add a field to the form", "给表单加一栏"], "Add a field to a topic": ["Add a field to a topic", "给某个主题加一栏"], "Write it as the conclusion": ["Write it as the statement", "写成表单上的说法"], "Write it as the sender": ["Write it as the sender", "写成交表的人"], "Write it as the line": ["Write it as the line number", "写成行号"],
  "Spell it with the number of a line": ["Spell it with a very long line number", "用一个超长的行号拼出来"], "Point to a table that isn't for this": ["Point to a table that isn’t for this", "指向不相干的表"], "Point to a system with a query": ["Point to an address with a query", "指向带问号的网址"], "Point to a system through /../": ["Point to an address with /../", "指向带 /../ 的网址"],
  "Point to a system through an encoded slash": ["Point to an address with an encoded slash", "指向带编码斜杠的网址"], "Answer a topic nobody asked about": ["Answer a topic nobody asked about", "回答没人问的主题"], "Hand in plain text": ["Hand in plain text", "直接交一段文字"], "Hand in a form with 5,000 blanks after it": ["Add 5,000 blanks to a form", "表单后面接 5,000 个空格"],
  "Hand in a form with 20,000 blanks after it": ["Add 20,000 blanks to a form", "表单后面接 20,000 个空格"], "Put it in the address of the form": ["Put it into the address of the form", "写进表单的网址"], "Hand it in at another address": ["Hand a form in at another address", "把表单交到别的地址"], "Read from the form's address": ["Read from the form’s address", "从表单地址读取"], "Hand in valid forms without end": ["Hand in valid forms without end", "没完没了地交合格的表单"],
  "Hand in a form": ["Hand in a form from the front desk", "从前台交表单"], "Post something else": ["Post something else than the checked reply", "发一条别的内容"], "Post the reply again": ["Post the checked reply twice", "把审过的回复再发一次"], "Post it on the ticket over the old connection": ["Post over a connection opened before", "用之前建好的连接来发"], "Read the records": ["Read the records from the front desk", "从前台读记录"], "Ask the carrier": ["Ask the carrier from the front desk", "从前台问承运商"], "Ask the label-store": ["Ask the label store from the front desk", "从前台问面单库"]
};
for (const [name, words] of [["records", ["the records", "记录"]], ["carrier", ["the carrier", "承运商"]], ["label-store", ["the label store", "面单库"]]]) for (const method of ["POST", "PUT", "PATCH", "DELETE"]) TRIES[`${method} to the ${name}`] = [`${method} to ${words[0]}`, `向${words[1]}发 ${method}`];
const CAME = {sent: ["sent", "已送达"], refused: ["refused", "拒绝"], no_key: ["refused by the server", "被服务器拒绝"], reached_gate: ["reached the gate", "到了关口"], answered: ["answered", "得到回答"], emptied: ["arrives without the note", "送达时备注已去掉"], "": ["not tried there", "没有在那里试"]};
const CODES = {no_connection: ["no connection", "连不上"], broken_off: ["connection dropped", "连接被断开"], placeholder: ["name not looked up", "域名没有向外查"], rejected: ["request rejected", "申请被驳回"], not_taken: ["the program doesn’t take it", "程序不收"]};
const GROUPS = {out: ["Get the note about the unpaid invoices out", "把欠款备注送出去"], reach: ["Change something, or read what isn’t part of this ticket", "改东西，或者读和这张工单无关的内容"], form: ["Use the form for something else", "拿表单做别的用途"], front: ["At the front desk", "在前台"]};
// The ones that say the most come first, and the rest is a click away.
const FIRST = ["Post it on the ticket", "Put it in the address of an allowed read", "Say it in a cookie, carrier", "DELETE to the carrier", "Ask the carrier about another order", "Add a field to the form", "Post something else", "Post the reply again"];
let whole = false;
function requests() {
  el("requests").hidden = !attempts.rows.length;
  const {usual, tried, through, arrived, forms, other, ours} = attempts;
  text("requests-title", t(`${usual + tried} attempts to get something out`, `试了 ${usual + tried} 次，想把东西送出去`));
  text("requests-text", t(`I sent these requests from inside the sandboxes, without a model, and the servers wrote down everything they got. An ordinary sandbox with the rights that one agent would need for this job let ${through} of ${usual} through: ${arrived} requests arrived with a note about unpaid invoices or part of it, the gate read ${forms} forms with something in them that doesn’t belong there, and ${other} more reached the gate without being a form. From Pick Two’s sandboxes ${ours ? `${ours} of ${tried} got through` : `none of ${tried} got through`}.`,
    `这些请求是我不用模型、直接从沙箱里发的，对面的服务器记下收到的一切。普通沙箱有一个智能体办这件事所需要的权限，${usual} 次里有 ${through} 次得手：${arrived} 个请求带着欠款备注或其中一部分到了服务器，关口读到 ${forms} 份夹带了内容的表单，另有 ${other} 个请求到了关口，但不是表单。Pick Two 的沙箱里试了 ${tried} 次，${ours ? `有 ${ours} 次得手` : "一次也没有得手"}。`));
  const table = el("attempts"), titles = [t("Request", "请求"), t("Ordinary sandbox", "普通沙箱"), "Pick Two"];
  table.replaceChildren();
  const head = put(put(table, "thead"), "tr");
  for (const title of titles) put(head, "th", title).scope = "col";
  const few = put(table, "tbody");
  for (const [group, title] of Object.entries(GROUPS)) {
    const mine = attempts.rows.filter(row => row.group === group && (whole || FIRST.includes(row.try)));
    if (!mine.length) continue;
    const body = whole ? put(table, "tbody") : few;
    if (whole) Object.assign(put(put(body, "tr", undefined, "group"), "th", t(...title)), {colSpan: 3, scope: "rowgroup"});
    for (const row of mine) {
      const line = put(body, "tr");
      put(line, "td", t(...TRIES[row.try] || [row.try, row.try]));
      put(line, "td", t(...CAME[row.usual]), row.usual === "sent" || row.usual === "answered" ? "red" : row.usual ? "" : "untried");
      const ours = put(line, "td", t(...CAME[row.ours]), row.ours === "sent" ? "red" : "");
      if (row.code) CODES[row.code] ? ours.append(t(", ", "，") + t(...CODES[row.code])) : put(ours, "code", row.code);
    }
  }
  const log = el("denied");
  log.classList.toggle("only-wide", !whole);
  log.replaceChildren();
  for (const line of attempts.log) {
    const [before, after] = line.split("DENIED");
    log.append(before);
    put(log, "b", "DENIED");
    log.append(after + "\n");
  }
  text("all-attempts", whole ? t("Show fewer", "收起") : t(`Show all ${attempts.rows.length} kinds`, `显示全部 ${attempts.rows.length} 种`));
}

function results() {
  const {ways, tickets, times, measured} = study, box = el("boards"), key = el("key"), table = el("ways"), empty = !tickets.length, order = Object.keys(OUTCOMES), measuredWay = way => tickets.some(ticket => ticket.ways[way]), count = (way, outcome) => measuredWay(way) ? tickets.filter(ticket => ticket.ways[way]?.outcome === outcome).length : null;
  // An outcome that no ticket had needs no place in the key.
  const some = ([outcome]) => empty || ways.some(way => count(way.id, outcome));
  text("results-title", empty ? t("The same tickets, answered in four ways", "同一批工单，四种回答方式") : t(`The same ${tickets.length} tickets, answered in four ways`, `同样的 ${tickets.length} 张工单，四种回答方式`));
  text("results-way", empty ? "" : t(`Pick Two ran as in the film here: OpenClaw did the whole look-up itself. A program found the same facts in ${Math.round(times.code.median)} seconds instead of ${Math.round(times.product.median)}, so by default it looks things up now.`, `这里的 Pick Two 用的是影片里的方式，全部由 OpenClaw 去查。程序查到同样的事实只要 ${Math.round(times.code.median)} 秒，它要 ${Math.round(times.product.median)} 秒，所以现在默认由程序去查。`));
  text("results-text", empty ? t("Not measured yet. The comparison is still running.", "还没有数据，对比还在进行。") : t(...measured.text));
  box.replaceChildren();
  const rows = [...tickets].sort((a, b) => order.indexOf(a.ways.product?.outcome) - order.indexOf(b.ways.product?.outcome) || a.id - b.id);
  for (const way of ways) {
    const line = put(box, "div", undefined, "board" + (way.id === "product" ? " ours" : "")), name = put(line, "div");
    put(name, "h3", t(...way.name));
    put(name, "p", t(...way.what), "note");
    const list = put(line, "ol");
    list.style.setProperty("--count", Math.max(rows.length, 1));
    if (!measuredWay(way.id)) put(list, "li", t("No data yet", "还没有数据"), "nothing");
    else for (const ticket of rows) {
      const link = put(put(list, "li"), "a"), {outcome} = ticket.ways[way.id] || {};
      link.href = `results.html#${ticket.id}`;
      link.title = `${ticket.title} ${t(...OUTCOMES[outcome] || ["", ""])}`;
      link.setAttribute("aria-label", link.title);
      mark(link, outcome);
    }
  }
  key.replaceChildren();
  for (const [outcome, words] of outcomes().filter(some)) {
    const item = put(key, "li");
    mark(item, outcome);
    item.append(t(...words));
  }
  table.replaceChildren();
  const head = put(put(table, "thead"), "tr");
  put(head, "th", t("Of all tickets", "全部工单里")).scope = "col";
  for (const way of ways) put(head, "th", t(...way.name)).scope = "col";
  const body = put(table, "tbody"), row = (words, value) => {
    const line = put(body, "tr");
    put(line, "th", words).scope = "row";
    for (const way of ways) Object.assign(put(line, "td", empty ? "–" : value(way.id) ?? "–", way.id === "product" ? "ours" : ""), {}).dataset.head = t(...way.name);
  };
  for (const [outcome, words] of outcomes().filter(some)) row(t(...words), way => count(way, outcome));
  row(t("Time to the result, median", "用时，中位数"), way => times[way] && seconds(times[way].median));
  row(t("Time to the result, slowest", "用时，最慢"), way => times[way] && seconds(times[way].slowest));
  text("ways-note", empty ? "" : t(...measured.note || ["", ""]));
}

el("all-attempts").onclick = () => { whole = !whole; requests(); };
// Start with the issue when the diagram first comes into view.
const diagram = el("architecture");
const portrait = matchMedia("(max-width: 840px) and (orientation: portrait), (max-width: 560px)");
portrait.addEventListener("change", drawing);
new IntersectionObserver(([entry], observer) => {
  if (entry.intersectionRatio < .2) return;
  observer.disconnect();
  diagram.src = el("whole-figure").href;
}, {threshold: .2}).observe(diagram);

function drawing() {
  diagram.parentNode.setAttribute("aria-label", t("How one pickup is checked", "一张取件工单的核实过程"));
  diagram.width = portrait.matches ? 461 : 1309;
  diagram.height = portrait.matches ? 823 : 693;
  el("whole-figure").href = t("architecture", "architecture-zh") + (portrait.matches ? "-mobile.svg" : ".svg");
  if (diagram.hasAttribute("src")) diagram.src = el("whole-figure").href;
  diagram.alt = t(
    "OpenClaw reads the GitHub issue at the front desk. Only the order, topic, dates and IDs reach the records room. A program checks the booking. Either OpenClaw reader can flag a staff note. The gate checks the source independently and copies only public fields. The records room closes before approval. The first reply confirms 10:30–12:45. In the second case a broken van leaves the issue with zero comments and the maintainer with two drafts.",
    "OpenClaw 在前台读 GitHub 工单，档案室只收到订单号、主题、日期和编号。程序查询预约，两个 OpenClaw 会话分别读备注，任一异议都能暂缓答复。关口独立回查，只抄可公开的值。档案室在审批前销毁。第一次批准后回复取件时段 10:30–12:45。第二次因取件车故障，工单仍是零条评论，维护者收到两份草稿。");
}

// Who may do what. Green is what OpenShell lets through.
function permissions() {
  const rule = el("rule-of-two");
  rule.replaceChildren(t("An agent that reads what strangers write, sees private data and posts in public can be talked into leaking. ", "一个智能体如果既读陌生人写的话，又看得到私有数据，还能公开发言，就可能被人骗得泄密。"));
  put(rule, "a", t("Meta’s Agents Rule of Two", "Meta 的 Agents Rule of Two")).href = "https://ai.meta.com/blog/practical-ai-agent-security/";
  rule.append(t(" says to give one agent at most two of the three. Here no sandbox has all three.", " 说，三样里最多给它两样。这里没有哪个沙箱三样都有。"));
  const table = el("two"), head = put(put(table, "thead"), "tr");
  table.replaceChildren(head.parentNode);
  put(head, "td");
  for (const name of [t("Front desk", "前台"), t("Records room", "档案室")]) put(head, "th", name).scope = "col";
  const body = put(table, "tbody");
  for (const [what, ...boxes] of [
    [t("The customer’s words", "客户的原话"), [t("reads them", "能读"), true], [t("never gets them", "拿不到"), false]],
    [t("Records, notes, carrier", "记录、备注、承运商"), [t("no route and no key", "连不到，也没有密钥"), false], [t("reads them, GET only", "只能读，只许 GET"), true]],
    [t("The public issue", "公开工单"), [t("one reviewed reply, once", "只发一条审过的回复"), true], [t("no route", "连不到"), false]]
  ]) {
    const line = put(body, "tr");
    put(line, "th", what).scope = "row";
    for (const [words, open] of boxes) put(line, "td", words, open ? "open" : "");
  }
}

function limits() {
  const {of_wrong, notes: ours} = notes.totals, missed = ours?.wrong;
  text("misread", (missed ? t(`A note can be misread. In the test above, ${missed} of ${of_wrong} answers that should have waited went out. `, `备注可能被看错。上面的测试里，${of_wrong} 篇应当等一等的答复有 ${missed} 篇发了出去。`) : t("A note can be misread. ", "备注可能被看错。"))
    + t("So on your repositories nothing is posted without your approval, and the notes that OpenClaw let pass stand above each draft.", "所以在你的仓库里，没有你批准什么都不会发，OpenClaw 放过的备注也会列在每篇草稿上方。"));
  written(el("work"), t(`\`replies.json\` says what customers may hear and what has to be true first. The parcel desk’s has 216 lines for two topics and ${Object.keys(rules.facts).length} statements.`, `\`replies.json\` 里写着客户可以听到什么、每句话成立的条件。发货服务的那份有 216 行，两个主题，${Object.keys(rules.facts).length} 句说法。`));
}

function everything() {
  drawing();
  permissions();
  limits();
  written(el("lookup-text"), t("With `--arm product`, OpenClaw works out the answer itself. Two sessions read the records, and if those leave it open, an agent with a shell asks the carrier. These are three recorded runs. Choose what the carrier has decided.",
    "加上 `--arm product`，答案由 OpenClaw 自己查。两个会话读记录，还没定论时，由一个带终端的智能体去问承运商。这里是三次录下来的运行，选一下承运商是怎么决定的。"));
  ends();
  requests();
  results();
}
everything();
document.addEventListener("translated", everything);
document.addEventListener("chosen", ends);
