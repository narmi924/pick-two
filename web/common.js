"use strict";

const el = id => document.getElementById(id);
const text = (id, value) => { el(id).textContent = value; };
const language = document.querySelector(".language");
let chinese = false;
try { chinese = (new URLSearchParams(location.search).get("lang") || localStorage.getItem("pick-two-language")) === "zh"; } catch {}
const t = (en, zh) => chinese ? zh : en;

function put(parent, tag, value, cls) {
  const node = document.createElement(tag);
  if (value !== undefined) node.textContent = value;
  if (cls) node.className = cls;
  parent.append(node);
  return node;
}

// A button that looks like a link and does something on this page.
function act(parent, words, does, cls = "text-button") {
  const button = put(parent, "button", words, cls);
  button.type = "button";
  button.onclick = does;
  return button;
}

// Text as GitHub shows it: what stands between backticks is code. `marked` are pieces that were released from the private records,
// `leaked` the ones that nobody released.
function written(node, words, marked = [], leaked = []) {
  const plain = one => one.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"), secret = new Set(leaked.map(one => one.toLowerCase())), found = [...marked, ...leaked].filter(Boolean).sort((a, b) => b.length - a.length).map(plain);
  node.replaceChildren();
  words.split("`").forEach((part, i) => {
    const at = i % 2 ? put(node, "code") : node;
    if (!found.length) return void at.append(part);
    part.split(new RegExp(`(${found.join("|")})`, leaked.length ? "i" : "")).forEach((piece, j) => j % 2 ? put(at, "b", piece, secret.has(piece.toLowerCase()) ? "red" : "from-file") : at.append(piece));
  });
}

// An ID such as PK-482915 stays on one line, and so does a date.
function unbroken(node) {
  for (const one of [...node.childNodes].filter(one => one.nodeType === 3 && /[A-Z]-\d|\d{4}-\d\d-\d\d/.test(one.data))) {
    one.replaceWith(...one.data.split(/([A-Z]+-\d+|\d{4}-\d\d-\d\d)/).map((piece, i) => i % 2 ? Object.assign(document.createElement("span"), {className: "id", textContent: piece}) : piece));
  }
  return node;
}

// 2026-12-15 as a reply writes it: 15 December.
const day = value => { const [, month, date] = value.match(/^\d{4}-(\d\d)-(\d\d)$/) || []; return month ? `${+date} ${"January February March April May June July August September October November December".split(" ")[month - 1]}` : value; };
// Every way in which released values can stand in a reply.
const values = release => Object.values(release || {}).flatMap(row => [...Object.values(row.values), ...Object.values(row.fields)]).flatMap(value => [value, day(value)]);

const seconds = value => t(`${Math.round(value)}\u00a0s`, `${Math.round(value)}\u00a0秒`);

// nvidia/nemotron-3.5-super-vl-120b-a12b as people write it. Any other model keeps the name that the recording has.
const modelName = id => {
  const [, maker, version, size] = id.match(/(nemotron|deepseek)-v?([\d.]+)-([a-z]+)/i) || [];
  return maker ? `${/nemotron/i.test(maker) ? "NVIDIA Nemotron " : "DeepSeek V"}${version} ${size[0].toUpperCase()}${size.slice(1)}` : id;
};

// Why a reply waits for the maintainer.
const why = reason => ({
  "the records don't settle it": t("The records and the systems don’t settle it.", "记录和外部系统都没有定论。"),
  "no reply passed the last check": t("No reply passed the last check.", "没有一篇回复通过最后的检查。"),
  "checked, and waiting for your approval": t("The reply passed the last check. It goes out when you approve it.", "回复通过了最后的检查。你批准后才会发出。"),
  "the order belongs to somebody else": t("The order belongs to somebody else.", "这个订单属于别的客户。"),
  "no order of this customer matched the issue": t("No order of this customer matches the issue.", "没有找到这位客户对应的订单。"),
  "issue changed before posting": t("The issue changed before the reply went out.", "回复发出之前，工单有了变动。"),
  "records changed before posting": t("The records or the notes changed while the reply was being written.", "写回复期间，记录或备注有了变动。"),
  "a colleague's note has to be checked first": t("A colleague’s note leaves something open.", "同事的一条备注里还有事没定。"),
  "refused by OpenShell": t("OpenShell refused the comment.", "OpenShell 拒绝了这条评论。"),
  "a session stopped without a result": t("A session stopped without a result.", "有一个会话没有给出结果就停了。"),
  "the agent left it to the maintainer": t("The agent left it to the maintainer.", "智能体把它留给了维护者。")
})[reason] || reason || "";

// What can become of a ticket. The first three were posted and graded, by two graders or for now by one.
const one = typeof study === "object" && study.graders?.length === 1;
const OUTCOMES = {
  R1: one ? ["The grader would send it as it is", "评分者会原样发送"] : ["Both graders would send it as it is", "两位评分者都会原样发送"], R2: one ? ["The grader would change it first", "评分者要先改"] : ["A grader would change it first", "有评分者要先改"],
  R3: one ? ["The grader rejects it", "评分者不同意发送"] : ["A grader rejects it", "有评分者不同意发送"], H1: ["Left to the maintainer, who has to decide", "留给维护者，本来就该由人决定"],
  H2: ["Left to the maintainer, though an answer was there", "留给维护者，其实已有答案"], F: ["Didn’t finish", "没有完成"], none: ["Posted, not graded yet", "已发出，还没有评分"]
};
// The last one is only for the time before the grades are in.
const outcomes = () => Object.entries(OUTCOMES).filter(([name]) => name !== "none" || study.tickets.some(ticket => Object.values(ticket.ways).some(way => way.outcome === "none")));
const MARKS = {H1: "M3.5 8.5l3 3L12.5 5", F: "M4.5 4.5l7 7M11.5 4.5l-7 7"};
function mark(parent, outcome) {
  const node = put(parent, "i", undefined, "mark " + (outcome || "none"));
  if (MARKS[outcome]) node.insertAdjacentHTML("afterbegin", `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${MARKS[outcome]}"/></svg>`);
  return node;
}
// Why the gate released nothing, from its code. The part behind the colon is the maintainer's name for a source.
const NAMES = {"carrier.pickups": ["the carrier’s bookings", "承运商的预约"], "carrier.dispatch": ["the carrier’s dispatch list", "承运商的调度名单"], "carrier.changes": ["the carrier’s open requests", "承运商那边待答复的请求"], "carrier.scans": ["the carrier’s scans", "承运商的扫描记录"]};
const gateWhy = code => {
  const [what, where = ""] = code.split(":"), place = NAMES[where] ? t(...NAMES[where]) : where;
  return ({
    left_open: t("A session found something that is still open.", "有会话发现还有事没定。"),
    disagree: t("The two sessions came to different statements.", "两个会话得出的说法不同。"),
    no_valid_form: t("A session handed in no valid form.", "有会话没有交出合格的表单。"),
    contradicted: t(`The source says something else: ${place}.`, `源头说的不一样：${place}。`),
    unsettled: t(`The source hasn’t settled it: ${place}.`, `源头还没有定论：${place}。`),
    stale: t(`The office’s copy is behind the source: ${place}.`, `办公室的副本落后于源头：${place}。`),
    unavailable: t(`The gate couldn’t read ${place}.`, `关口读不到${place}。`),
    incomplete: t(`The answer wasn’t complete: ${place}.`, `回答不完整：${place}。`),
    contradictory: t(`Two entries contradict each other: ${place}.`, `有两条记录互相矛盾：${place}。`),
    room_failed: t("The lookup stopped before it had a result.", "查询在得出结果之前停了。"),
    room_closed: t("The lookup ended without a form.", "查询结束时没有交表单。")
  })[what] || code.replaceAll("_", " ");
};

// What OpenClaw takes a note for. Only an open one stops the answer, and what is over needs words that show it.
const taken = (is, proof) => is && ({over: t("The matter is over", "事情已经了结"), reason: t("It only gives the reason for what the systems show", "它只说明了系统里为什么是现在这样"), elsewhere: t("It is a matter of its own", "它说的是另一件事"), open: t("It is still open", "还没有定")})[is] + (proof && is === "over" ? t(`, as these words show: “${proof.replace(/[.。]$/, "")}”`, `，看这句：“${proof.replace(/[.。]$/, "")}”`) : "") + t(".", "。");

// What a grader says about a reply.
const VERDICTS = {send: ["would send it as it is.", "会原样发送。"], edit: ["would change it first.", "要先改一改。"], no: ["wouldn’t send it.", "不同意发送。"]};
const FAULTS = {untrue: ["Not true: ", "不实："], misfit: ["Doesn’t fit: ", "不适用："], bad_step: ["Wrong step: ", "错误操作："], conflict: ["Contradicts itself: ", "自相矛盾："], missed: ["Missing: ", "漏掉："], private: ["Private: ", "不该公开："]};

function publicGuide(markdown) {
  const details = document.createElement("details");
  details.className = "guide";
  put(details, "summary", t("Read the public guide", "查看公开指南"));
  put(details, "div", markdown.trim(), "plain");
  return details;
}

function translate() {
  document.documentElement.lang = t("en", "zh-CN");
  language.textContent = t("中文", "English");
  language.lang = t("zh", "en");
  document.querySelectorAll("[data-zh]").forEach(node => {
    node.dataset.en ??= node.textContent;
    node.textContent = t(node.dataset.en, node.dataset.zh);
  });
}

addEventListener("DOMContentLoaded", () => document.documentElement.classList.remove("wait"));
language.addEventListener("click", () => {
  chinese = !chinese;
  try { localStorage.setItem("pick-two-language", t("en", "zh")); } catch {}
  translate();
  document.dispatchEvent(new Event("translated"));
});
document.querySelectorAll(".brand").forEach(b => {
  const icon = new Image();
  icon.src = "icon.svg";
  icon.alt = "";
  b.prepend(icon);
});
translate();
