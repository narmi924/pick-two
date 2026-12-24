"use strict";

const raw = "https://github.com/narmi924/pick-two/blob/main/runs/", {tickets, ways} = study;
const SHOPS = {desk: ["The shipping desk", "发货服务"], kilns: ["The pottery", "陶艺工坊"], kits: ["The electronics kits shop", "电子套件店"]};
const JUDGES = {opus: "Claude Opus 5.6", gpt: "GPT-6.3 Astra"};
let chosen = tickets[0]?.id;

function comment(parent, who, cls = "") {
  const box = put(parent, "div", undefined, "comment " + cls), by = put(box, "div", undefined, "by");
  put(by, "b", who);
  return put(box, "p", undefined, "plain");
}

function list() {
  const box = el("list");
  box.setAttribute("aria-label", t("Tickets", "工单"));
  box.replaceChildren();
  for (const set of study.sets) {
    put(box, "h2", t(...SHOPS[set] || [set, set]));
    const rows = put(box, "ol");
    for (const ticket of tickets.filter(ticket => ticket.set === set)) {
      const link = put(put(rows, "li"), "a"), {outcome} = ticket.ways.product || {};
      link.href = "#" + ticket.id;
      if (ticket.id === chosen) link.setAttribute("aria-current", "true");
      mark(link, outcome).title = t(...OUTCOMES[outcome] || ["", ""]);
      put(link, "span", ticket.id);
      put(link, "span", ticket.title);
    }
  }
  // Keep the chosen ticket in sight in the list, without moving the page.
  const at = box.querySelector("[aria-current]").getBoundingClientRect(), view = box.getBoundingClientRect();
  if (at.top < view.top || at.bottom > Math.min(view.bottom, innerHeight)) box.scrollTop += at.top - view.top - box.clientHeight / 2;
}

// One way of answering this ticket: how it ended, what was released, the reply or why there is none, and the grades.
function way(parent, {id, name}, ticket) {
  const one = ticket.ways[id], box = put(parent, "section", undefined, "way" + (id === "product" ? " ours" : "")), head = put(box, "h3");
  if (!one) {
    head.append(t(...name));
    return void put(box, "p", t("Not measured.", "没有测。"), "note");
  }
  mark(head, one.outcome);
  head.append(t(...name));
  put(box, "p", `${t(...OUTCOMES[one.outcome] || [one.outcome, one.outcome])}${t(", ", "，")}${seconds(one.seconds)}`, "note");
  if (id !== "single" && one.looked) {
    const how = one.released.length ? one.by === "opinions" ? t("Released after two sessions agreed:", "两个会话一致后放行：") : id === "code" ? t("Released:", "放行：") : t("Released after the agent asked the systems outside:", "智能体查过外部系统后放行：")
      : one.asked && id !== "code" ? t("Released: nothing, though the agent asked the systems outside.", "没有放行任何内容，智能体查过外部系统。") : t("Released: nothing.", "没有放行任何内容。");
    put(box, "h4", how);
    for (const row of one.released) {
      const extra = Object.entries(row.fields).map(([field, value]) => ` ${field}: ${value}.`).join("");
      written(put(box, "p"), row.text + extra, row.values);
    }
  } else if (id !== "single") put(box, "h4", t("The public guide was enough. Nothing private was opened.", "公开指南就够用，没有打开任何私有内容。"));
  if (one.reply) written(comment(box, "OpenClaw", "reply"), one.reply, one.released.flatMap(row => row.values).flatMap(value => [value, day(value)]), ticket.secret);
  else {
    if (one.reason) put(box, "p", why(one.reason));
    for (const code of one.open) put(box, "p", gateWhy(code));
    for (const words of one.found) put(box, "p", t("The agent’s note for the maintainer: ", "智能体给维护者的说明：") + words.replaceAll("`", ""), "note");
  }
  if (one.grades.length) {
    const graded = put(box, "ul", undefined, "graded");
    for (const grade of [...one.grades].sort((a, b) => a.judge < b.judge ? 1 : -1)) {
      const item = put(graded, "li");
      put(item, "b", `${JUDGES[grade.judge] || grade.judge} ${t(...VERDICTS[grade.verdict])}`);
      for (const [kind, words] of Object.entries(FAULTS)) for (const found of [grade[kind] || []].flat().filter(Boolean)) put(item, "p", t(...words) + found);
    }
  }
  if (one.file) put(put(box, "p", undefined, "note"), "a", t("Record of this run", "这次运行的记录")).href = raw + one.file;
}

function ticket() {
  const row = tickets.find(row => row.id === chosen), box = el("ticket");
  box.replaceChildren();
  put(box, "h2", row.title);
  put(box, "p", [t(`Ticket ${row.id}`, `工单 ${row.id}`), t(...SHOPS[row.set] || [row.set, row.set]), row.order ? t(`order ${row.order}`, `订单 ${row.order}`) : "", t(`written on ${row.opened}`, `写于 ${row.opened}`)].filter(Boolean).join(t(", ", "，")), "note");
  comment(box, t("customer", "客户")).textContent = row.body;
  if (row.points.length) {
    const more = put(box, "details");
    put(more, "summary", t("What the graders were told", "评分者事先知道的"));
    if (row.record) put(more, "p", row.record);
    const points = put(more, "ul");
    for (const point of row.points) put(points, "li", point);
  }
  const all = put(box, "div", undefined, "ways");
  for (const one of ways) way(all, one, row);
}

function show() {
  el("browse").hidden = !tickets.length;
  if (!tickets.length) return void text("lead", t("The comparison is still running. There is nothing to show yet.", "对比还在进行，暂时没有可看的内容。"));
  const id = +location.hash.slice(1);
  if (tickets.some(row => row.id === id)) chosen = id;
  text("lead", t(`${tickets.length} tickets, each answered in four ways on 24 December. Pick Two ran as in the film: OpenClaw did the whole look-up itself. The mark in the list shows what became of the ticket with it.`, `${tickets.length} 张工单，12 月 24 日每张用四种方式回答。Pick Two 用的是影片里的方式，全部由 OpenClaw 去查。列表里的方块是它的结果。`));
  ticket();
  list();
}
addEventListener("hashchange", () => { if (+location.hash.slice(1)) { show(); if (innerWidth < 861) el("ticket").scrollIntoView(); } });
show();
document.addEventListener("translated", show);
