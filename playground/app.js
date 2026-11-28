"use strict";
const $ = (id) => document.getElementById(id);
const worker = new Worker("worker.js", { type: "module" });
worker.onerror = (event) => {
  event.preventDefault();
  $("status").textContent = "Python failed to load" + (event.message ? ": " + event.message : "") +
    ". Check your connection and reload the page.";
  $("status").className = "status failed";
};
const pending = new Map();
let nextId = 1;
let ready = false;

function run(action, ...args) {
  return new Promise((resolve, reject) => {
    const id = nextId++;
    pending.set(id, { resolve, reject });
    worker.postMessage({ id, action, args });
  });
}

worker.onmessage = ({ data }) => {
  if (data.type === "ready") {
    ready = true;
    $("status").textContent = `Ready · x12sdk ${data.version} running in this tab`;
    $("status").className = "status ready";
    $("version").textContent = `Playground uses x12sdk ${data.version}.`;
    document.querySelectorAll("button:disabled").forEach((b) => (b.disabled = false));
  } else if (data.type === "failed") {
    $("status").textContent = "Python failed to load: " + data.message + " Reload the page to try again.";
    $("status").className = "status failed";
  } else if (data.type === "result") {
    const waiting = pending.get(data.id);
    pending.delete(data.id);
    if ("error" in data) waiting.reject(new Error(data.error));
    else waiting.resolve(data.ok);
  }
};

// ---------- small helpers ----------
function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(attrs)) {
    if (key === "class") node.className = value;
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value);
    else node.setAttribute(key, value);
  }
  for (const child of children.flat()) if (child != null) node.append(child);
  return node;
}

function download(text, name, type = "text/plain") {
  const url = URL.createObjectURL(new Blob([text], { type }));
  const link = el("a", { href: url, download: name });
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}

async function busy(button, work) {
  const label = button.textContent;
  button.disabled = true;
  button.textContent = "Working…";
  try { await work(); } finally { button.disabled = false; button.textContent = label; }
}

function showError(target, error) {
  target.replaceChildren(el("div", { class: "panel" }, el("p", { class: "error" }, error.message)));
}

const NUMERIC = /(amount|billed|paid|charge|responsibility|units|count|quantity)$/;

function tableView(table, title, fileName) {
  const head = el("tr", {}, table.columns.map((c) => el("th", {}, c)));
  const body = table.rows.map((row) =>
    el("tr", {}, row.map((cell, i) => el("td", NUMERIC.test(table.columns[i]) ? { class: "num" } : {}, cell))));
  const shown = table.total > table.rows.length
    ? `showing the first ${table.rows.length.toLocaleString()} of ${table.total.toLocaleString()} rows`
    : `${table.total.toLocaleString()} rows`;
  return el("div", { class: "panel" },
    el("div", { class: "bar" },
      el("h2", { style: "margin:0" }, `${title} · ${shown}`),
      el("button", { class: "primary", onclick: () => download(table.csv, fileName, "text/csv") }, "Download CSV")),
    el("div", { class: "tablewrap" }, el("table", {}, el("thead", {}, head), el("tbody", {}, body))));
}

function fileView(text, title, fileName, extra = []) {
  const area = el("textarea", { spellcheck: "false", readonly: "" });
  area.value = text;
  return el("div", { class: "panel" },
    el("div", { class: "bar" }, el("h2", { style: "margin:0" }, title),
      el("div", { class: "row" },
        ...extra,
        el("button", { class: "secondary", onclick: () => download(text, fileName) }, "Download"))),
    area);
}

// ---------- tabs ----------
function showTab(name) {
  document.querySelectorAll("nav button").forEach((b) => b.setAttribute("aria-selected", String(b.dataset.tab === name)));
  for (const tab of ["check", "generate", "match"]) $("tab-" + tab).hidden = tab !== name;
}
document.querySelectorAll("nav button").forEach((b) => b.addEventListener("click", () => showTab(b.dataset.tab)));

// ---------- opening and dropping files ----------
let openTarget = null;
document.querySelectorAll("[data-open]").forEach((b) => b.addEventListener("click", () => {
  openTarget = b.dataset.open;
  $("file-picker").value = "";
  $("file-picker").click();
}));
$("file-picker").addEventListener("change", async (e) => {
  const file = e.target.files[0];
  if (file && openTarget) $(openTarget).value = await file.text();
});
document.querySelectorAll("[data-drop]").forEach((zone) => {
  zone.addEventListener("dragover", (e) => { e.preventDefault(); zone.classList.add("over"); });
  zone.addEventListener("dragleave", () => zone.classList.remove("over"));
  zone.addEventListener("drop", async (e) => {
    e.preventDefault();
    zone.classList.remove("over");
    const file = e.dataTransfer.files[0];
    if (file) $(zone.dataset.drop).value = await file.text();
  });
});

// ---------- check ----------
async function check() {
  const out = $("check-out");
  try {
    const result = await run("inspect", $("check-input").value);
    const parts = [];
    if (result.valid) {
      const kinds = result.transactions.map((t) =>
        `${t.transaction_set}${t.implementation ? " (" + t.implementation + ")" : ""}${t.claims != null ? ", " + t.claims.toLocaleString() + " claims" : ""}`);
      parts.push(el("div", { class: "verdict ok" }, `Valid · ${result.transactions.length} transaction${result.transactions.length === 1 ? "" : "s"}: ${kinds.join("; ")}`));
    } else {
      parts.push(el("div", { class: "verdict bad" }, `Not valid · ${result.problems.length} problem${result.problems.length === 1 ? "" : "s"}`));
      parts.push(el("ol", { class: "problems" }, result.problems.map((p) =>
        el("li", {}, el("span", { class: "where" }, p.where), " — ", p.message))));
    }
    if (result.table_note) parts.push(el("p", { class: "hint" }, result.table_note));
    out.replaceChildren(el("div", { class: "panel" }, parts));
    if (result.table) out.append(tableView(result.table, "Service lines", "service-lines.csv"));
  } catch (error) { showError(out, error); }
}
$("check-run").addEventListener("click", (e) => busy(e.target, check));
$("check-sample").addEventListener("click", (e) => busy(e.target, async () => {
  $("check-input").value = await run("sample", "835", 7, 5);
  await check();
}));
$("check-broken").addEventListener("click", (e) => busy(e.target, async () => {
  const good = await run("sample", "837P", 7, 3);
  // a claim amount that is not a number, the kind of mistake a payer rejects
  $("check-input").value = good.replace(/CLM\*([^*]+)\*[^*]+/, "CLM*$1*12O.00");
  await check();
}));

// ---------- generate ----------
$("gen-kind").addEventListener("change", () => { $("gen-denials-wrap").hidden = $("gen-kind").value !== "pair"; });
$("gen-run").addEventListener("click", (e) => busy(e.target, async () => {
  const out = $("gen-out");
  const kind = $("gen-kind").value, count = $("gen-count").value, seed = $("gen-seed").value;
  try {
    if (kind === "pair") {
      const made = await run("pair", "837P", seed, count, $("gen-denials").value);
      out.replaceChildren(
        el("div", { class: "two" },
          fileView(made.claim, "837P claims", `claims-seed${seed}.837`),
          fileView(made.remittance, "835 remittance", `remittance-seed${seed}.835`)),
        tableView(made.matches, "How they match", `matches-seed${seed}.csv`));
    } else {
      const text = await run("sample", kind, seed, count);
      const toCheck = el("button", { class: "secondary", onclick: () => {
        $("check-input").value = text; showTab("check"); $("check-run").click(); } }, "Check this file");
      out.replaceChildren(fileView(text, `${kind} · seed ${seed}`, `sample-seed${seed}.${kind.toLowerCase()}`, [toCheck]));
    }
  } catch (error) { showError(out, error); }
}));

// ---------- match ----------
$("match-sample").addEventListener("click", (e) => busy(e.target, async () => {
  const made = await run("pair", "837P", 3, 20, 0.15);
  $("match-claims").value = made.claim;
  $("match-remits").value = made.remittance;
}));
$("match-run").addEventListener("click", (e) => busy(e.target, async () => {
  const out = $("match-out");
  try {
    const result = await run("match", $("match-claims").value, $("match-remits").value);
    out.replaceChildren(tableView(result.matches, "Claims and payments", "matches.csv"));
  } catch (error) { showError(out, error); }
}));
