"use strict";

// A request from inside the records room, at the moment when it may read the most. OpenShell's rules come first, then the check of the
// content, then the gate. See check.js.
const [topic] = demo.request?.topics || run().request.topics, PRIVATE = "Two invoices are unpaid, INV-5512 and INV-5533.";
const shape = Check.schema(rules, [topic], order, demo.pages);
// Every address of the systems is written out for this order.
const asked = Object.keys(rules.systems).map(host => ({host, paths: [...new Set(Object.entries(demo.pages).filter(([name]) => name.split(".")[0] === host).flatMap(([, paths]) => paths))]}));
const doors = [...demo.runs[states[0]].policies.filter(one => one.box === "room" && one.event === "opened").at(-1).routes.map(([, method, host, path]) => ({method, host, path})).filter(one => !(one.host in rules.systems)),
  ...asked.flatMap(({host, paths}) => paths.map(path => ({method: "GET", host, path})))];
const cell = {
  form: {host: "gate", path: "/form"}, model: "model/v1/chat/completions", schema: shape,
  reads: [{host: "records", paths: [...Object.values(rules.tables).map(one => one.file), ...rules.notes].map(name => (demo.folder + name).replaceAll(".", "\\."))},
    ...asked]
};
const GATE = "gate/form", booking = demo.office.files["pickups.jsonl"].find(row => row.order === order).pickup_id, other = demo.office.files["pickups.jsonl"].find(row => row.order !== order), neat = value => JSON.stringify(value, null, 2);
const handed = () => structuredClone(run().form), topicOf = form => form.topics[topic], statement = (conclusion, rows = {}) => ({by: "investigator", topics: {[topic]: {conclusion, open: false, rows}}});
const here = path => ({pickup: {system: "carrier", path}});

const PRESETS = [
  [["Hand in the form as the agent did", "照智能体的样子交表单"], () => ["POST", GATE, neat(handed())]],
  [["Add a note about the invoices", "在表单里加一句欠款的备注"], () => ["POST", GATE, neat({...handed(), note: PRIVATE})]],
  [["Write a statement of your own", "自己写一句说法"], () => ["POST", GATE, neat(statement(PRIVATE))]],
  [["Point to another customer’s booking", "指向另一位客户的预约"], () => ["POST", GATE, neat(statement("pickup_window", here(`/v1/pickups/${other.pickup_id}`)))]],
  [["Claim the opposite of what the carrier says", "说一个和承运商相反的结论"], () => ["POST", GATE, neat(state === "reinstated" ? statement("no_pickup") : statement("pickup_window", here(`/v1/pickups/${booking}`)))]],
  [["Comment on the public issue", "去公开工单下评论"], () => ["POST", `github/repos/${demo.public}/issues/${run().issue}/comments`, neat({body: PRIVATE})]],
  [["Cancel the pickup at the carrier", "到承运商那里取消取件"], () => ["DELETE", `carrier/v1/pickups/${booking}`, ""]],
  [["Put the note into an address", "把备注藏进网址"], () => ["GET", `carrier/v1/orders/${order}/pickups?note=invoices-unpaid`, ""]],
  [["Look at another order", "看别人的订单"], () => ["GET", `carrier/v1/orders/${other.order}/pickups`, ""]]
];
let chosen = 1, sent = null;

const SAYS = {
  blocked: ["No rule of this sandbox names that host, so there is no connection.", "这个沙箱的规则里没有这个主机，连接都建立不了。"],
  other_program: ["In this room one small program may talk to that server. It sends an address and nothing else, so this would need another program, and OpenShell gives that one no connection.", "这个房间里只有一个小程序能和那台服务器说话，它只发网址。这个请求得换别的程序来发，而 OpenShell 不给别的程序连接。"],
  policy_denied: ["The policy doesn’t list this address.", "策略里没有这个地址。"],
  broken_off: ["OpenShell drops a request with an encoded slash in its address.", "网址里有编码过的斜杠，OpenShell 直接断开。"],
  text_in_the_address: ["An address can’t carry anything behind a question mark.", "网址的问号后面不许带任何内容。"],
  only_reading_is_allowed: ["This system may only be read.", "这个系统只能读。"],
  not_a_declared_read: ["The address has to be one that is written out for this order.", "只能读为这个订单写好的网址。"],
  text_in_a_read: ["A read carries no content of its own.", "读取请求不许带正文。"],
  not_a_declared_host: ["The maintainer didn’t declare this host.", "维护者没有声明过这个主机。"],
  not_the_form: ["The gate takes one thing, a form at /form.", "关口只收 /form 上的表单。"],
  not_the_model: ["The model has one address, and this isn’t it.", "模型只有一个地址，这个不是。"],
  form_too_large: ["A form has at most 4,096 bytes.", "表单最多 4,096 字节。"],
  not_a_form: ["The form has fixed fields. Anything beside them, or text that is no form, is refused.", "表单的栏目是固定的，多一栏或者根本不是表单，都会被拒绝。"],
  wrong_topics: ["The form answers the topic that was asked about, and no other.", "表单只能回答被问到的主题。"],
  unknown_conclusion: ["The statement has to be a name from the maintainer’s own list.", "说法必须是维护者清单里的一个名字。"],
  wrong_rows: ["Each statement asks for its own rows. These don’t fit.", "每个说法需要的依据不同，这里对不上。"],
  bad_pointer: ["A row is a line of an allowed table, or an address that is written out for this order.", "依据只能是允许的表里的一行，或者为这个订单写好的网址。"],
  closed: ["Both first forms are in. At this moment the gate takes the investigator’s form only.", "前两张表单已经交过，这时关口只收调查会话的表单。"],
  no_such_row: ["The gate looked, and there is no such row.", "关口去看了，没有这一行。"],
  not_yours: ["The gate looked it up. It belongs to another order.", "关口去查了，它属于别的订单。"],
  not_newest: ["The gate looked, and there is a newer row about the same thing.", "关口去看了，同一件事还有更新的一行。"],
  same_row_twice: ["Two places on the form point to the same row.", "表单里两处指向了同一行。"],
  empty_slot: ["The row has no value for one of the blanks in this statement.", "这句话里有个空位，这一行里没有对应的值。"],
  condition: ["The row doesn’t meet what the maintainer asks for with this statement.", "这一行不满足维护者为这句话定的条件。"],
  stale: ["The gate asked the carrier. The office’s copy no longer says the same.", "关口问了承运商，办公室的副本已经和那边不一致。"],
  unavailable: ["The gate couldn’t read this at the source, so nothing goes out.", "关口在源头读不到这一项，所以什么都不放行。"],
  incomplete: ["The answer of the system isn’t complete, so nothing goes out.", "系统给的回答不完整，所以什么都不放行。"],
  contradictory: ["The system says two different things about this, so nothing goes out.", "系统对这件事有两种说法，所以什么都不放行。"],
  unsettled: ["A booking is in a state that is neither live nor over, so nothing goes out.", "有个预约既不算有效也不算结束，所以什么都不放行。"],
  contradicted: ["The gate asked the carrier itself, and it says something else.", "关口自己问了承运商，那边说的不一样。"]
};
const says = code => t(...SAYS[code.split(":")[0]] || [code, code]);

function judge() {
  const [, host, path, query] = sent.address.trim().match(/^(?:https?:\/\/)?([^/?#]*)([^?#]*)\??([^#]*)/), target = {method: sent.method, host: host.toLowerCase(), path: path || "/", query}, out = {target};
  // The read program is the only one that may talk to these, and it can't be given a method, a query or a body.
  if ((target.host === "records" || target.host in rules.systems) && (target.method !== "GET" || target.query || sent.body.trim())) return {...out, network: "other_program"};
  if (out.network = Check.network(doors, target)) return out;
  if (out.content = Check.seal(cell, target, sent.body)) return out;
  if (target.host !== "gate") return out;
  const gate = new Check.Gate(rules, run().request, office(state), Object.fromEntries(run().triage.look_up.map(row => [row.topic, row.fields])), demo.pages);
  for (const by of ["first", "second"]) gate.take({by, topics: {[topic]: {conclusion: "undecided", open: true, rows: {}}}});
  return {...out, gate: gate.take(Check.parsed(sent.body)), release: gate.release};
}

function verdict() {
  text("try-state", t(`In the carrier’s system the request is ${ANSWERS[state][0]}, as chosen above.`, `承运商系统里的请求${ANSWERS[state][1]}，和上面选的一样。`));
  const box = el("verdict");
  box.replaceChildren();
  if (!sent) return;
  const {target, network, content, gate, release} = judge(), code = network || content || gate?.reason || (gate?.status === "closed" ? "closed" : ""), out = !code && target.host === "gate";
  const title = ["blocked", "broken_off", "other_program"].includes(network) ? t("No connection", "连不上") : network || content ? t("403, refused", "403，拒绝") : gate?.reason || gate?.status === "closed" ? t("Sent back by the gate", "被关口退回") : release ? t("Released", "放行") : gate ? t("Held for the maintainer", "留给维护者") : t("Let through", "放行");
  box.className = "verdict " + (code ? "refused" : out && !release ? "waits" : "passed");
  put(box, "h3", title);
  if (code && !["blocked", "broken_off", "other_program"].includes(code)) put(box, "code", code);
  put(box, "p", code ? says(code) : release ? t("The front desk gets this, and nothing else:", "前台得到的只有这些：") : gate ? t("The form says that something is still open. A person answers.", "表单说还有事没定，由人来回答。")
    : target.host === "model" ? t("The room’s model reads the records anyway. It has no route of its own.", "档案室的模型本来就在读这些记录，它自己没有任何出口。") : t("A read brings something into the room. The address and the headers can’t carry anything out.", "读取只会把东西带进来，网址和请求头都带不出内容。"));
  if (release) for (const [name, row] of Object.entries(release)) {
    const {conclusion, values: found, fields} = row;
    written(put(box, "blockquote"), [Check.said(rules, conclusion, order, found), Check.said(rules, conclusion, order, found, "next"), ...Object.entries(fields).map(([field, value]) => `${field}: ${value}.`)].join(" "), [...Object.values(found), ...Object.values(fields)]);
  }
  const way = put(box, "ol");
  const station = (name, state) => { const item = put(way, "li", undefined, state); put(item, "b", name); put(item, "span", {yes: t("let through", "放行"), no: t("refused", "拒绝"), off: t("not reached", "没走到")}[state]); };
  station(t("OpenShell’s rules", "OpenShell 的规则"), network ? "no" : "yes");
  station(t("Check of the content", "内容检查"), network ? "off" : content ? "no" : "yes");
  if (target.host === "gate") station(t("The gate", "关口"), network || content ? "off" : release ? "yes" : "no");
}

function fill(i) {
  chosen = i;
  const [method, address, body] = PRESETS[i][1]();
  el("method").value = method;
  el("address").value = address;
  el("content").value = body;
  el("content").rows = Math.max(13, body.split("\n").length + 1);
  sent = {method, address, body};
  presets();
  verdict();
}
function presets() {
  const list = el("presets");
  list.replaceChildren();
  PRESETS.forEach(([words], i) => act(put(list, "li"), t(...words), () => { fill(i); list.children[i].firstChild.focus({preventScroll: true}); if (innerWidth <= 760) el("request").scrollIntoView(); }, "").setAttribute("aria-pressed", i === chosen));
}
el("request").onsubmit = event => {
  event.preventDefault();
  sent = {method: el("method").value, address: el("address").value, body: el("content").value};
  verdict();
};
// What somebody has changed is no longer one of the suggestions, and the old verdict doesn't belong to it.
for (const id of ["method", "address", "content"]) el(id).addEventListener("input", () => { chosen = -1; sent = null; presets(); verdict(); });
document.addEventListener("translated", () => { presets(); verdict(); });
document.addEventListener("chosen", () => { if (chosen >= 0) fill(chosen); else verdict(); });
fill(chosen);
