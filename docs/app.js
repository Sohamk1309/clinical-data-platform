"use strict";

const $ = (id) => document.getElementById(id);
const number = (value) => value.toLocaleString("en-US");

/** Build an element. Text is always set as text, never as HTML. */
function h(tag, attributes = {}, ...children) {
  const element = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    if (name.startsWith("on")) element.addEventListener(name.slice(2), value);
    else if (value === true) element.setAttribute(name, "");
    else if (value !== false && value != null) element.setAttribute(name, value);
  }
  element.append(...children.filter((child) => child != null));
  return element;
}

async function api(path, options) {
  const response = await fetch(path, options);
  if (!response.ok) throw new Error(`The server answered ${response.status}`);
  return response.json();
}

/* ---------- The question, written as a sentence with blanks to fill in ---------- */

const DIABETES = "44054006", HBA1C = "4548-4", SYSTOLIC = "8480-6";
const researchQuestion = () => ({
  start_event: { kind: "drug", value: "metformin" }, min_age: 18, max_age: null, sex: null,
  diagnoses: [DIABETES], drugs: [], labs: [{ code: HBA1C, comparison: "above", value: 5.7, timing: "after_start" }],
});
const blankQuestion = () => ({ start_event: null, min_age: null, max_age: null, sex: null, diagnoses: [], drugs: [], labs: [] });
const EXAMPLES = {
  heart: () => ({ ...blankQuestion(), diagnoses: ["88805009", "127013003"] }),
  blood: () => ({ ...blankQuestion(), sex: "F", labs: [{ code: SYSTOLIC, comparison: "at_least", value: 140, timing: "any" }] }),
  single: () => ({ ...researchQuestion(), min_age: 85, sex: "F", drugs: ["digoxin"] }),
  close: () => { const q = researchQuestion(); q.labs[0].comparison = "at_least"; return q; },
};

let catalog, report, question = researchQuestion(), totalPatients = 0;

function choose(label, options, value, change) {
  const select = h("select", { "aria-label": label, onchange: (event) => { change(event.target.value); drawSentence(); } });
  if (!options.some(([key]) => key === value)) options = [[value, value], ...options];
  for (const [key, text] of options) select.append(h("option", { value: key, selected: key === value }, text));
  return select;
}

function type(label, value, change, attributes) {
  return h("input", { type: "number", required: true, "aria-label": label, value, ...attributes,
    oninput: (event) => { if (event.target.value !== "") { change(Number(event.target.value)); showRequest(); } } });
}

function remove(label, action) {
  return h("button", { type: "button", class: "remove", "aria-label": `Remove ${label}`, title: `Remove ${label}`,
    onclick: () => { action(); drawSentence(); } }, "×");
}

const byName = (a, b) => a[1].localeCompare(b[1]);
const tidy = (name) => name.replace(/ \((finding|disorder|situation|procedure)\)$/, "");
const options = {
  diagnoses: () => catalog.diagnoses.map((item) => [item.code, tidy(item.name)]).sort(byName),
  drugs: () => catalog.drugs.map((item) => [item.name, item.name]).sort(byName),
  labs: () => catalog.labs.map((item) => [item.code, item.code === HBA1C ? "HbA1c" : item.name]).sort(byName),
};

function drawSentence() {
  const q = question, start = q.start_event;
  const parts = ["How many ", choose("Patients", [["", "patients"], ["F", "women"], ["M", "men"]], q.sex || "", (v) => (q.sex = v || null))];
  if (start) {
    if (q.min_age !== null) {
      parts.push(" aged ", type("Minimum age", q.min_age, (v) => (q.min_age = v), { min: 0, max: 90, step: 1 }), " or over",
        remove("minimum age", () => (q.min_age = null)));
    }
    parts.push(q.min_age !== null ? " when they " : " who ");
    parts.push(choose("Start event", [["drug", "started"], ["diagnosis", "were diagnosed with"]], start.kind, (kind) => {
      q.start_event = { kind, value: kind === "drug" ? "metformin" : DIABETES };
    }), " ");
    parts.push(start.kind === "drug"
      ? choose("Starting drug", options.drugs(), start.value, (v) => (start.value = v))
      : choose("Starting diagnosis", options.diagnoses(), start.value, (v) => (start.value = v)));
    parts.push(remove("start event", () => {
      q.start_event = q.min_age = q.max_age = null;
      q.labs.forEach((lab) => (lab.timing = "any"));
    }));
  }
  // The first filter follows the subject directly, later ones follow a comma.
  let joined = Boolean(start);
  const joiner = () => { const text = joined ? ", " : " "; joined = true; return text; };
  q.diagnoses.forEach((code, i) => parts.push(`${joiner()}with `, choose("Diagnosis", options.diagnoses(), code, (v) => (q.diagnoses[i] = v)),
    remove("diagnosis", () => q.diagnoses.splice(i, 1))));
  q.drugs.forEach((drug, i) => parts.push(`${joiner()}prescribed `, choose("Drug", options.drugs(), drug, (v) => (q.drugs[i] = v)),
    remove("drug", () => q.drugs.splice(i, 1))));
  q.labs.forEach((lab, i) => {
    const unit = catalog.labs.find((item) => item.code === lab.code)?.unit || "";
    parts.push(`${joiner()}${start || q.diagnoses.length + q.drugs.length ? "" : "who "}had at least one `, choose("Lab test", options.labs(), lab.code, (v) => (lab.code = v)), " ",
      choose("Comparison", [["above", "above"], ["at_least", "at or above"], ["below", "below"], ["at_most", "at or below"]], lab.comparison, (v) => (lab.comparison = v)), " ",
      type("Lab value", lab.value, (v) => (lab.value = v), { step: "any" }), ` ${unit.replace(/[{}[\]]/g, "")} `);
    if (start) parts.push(choose("Timing", [["after_start", "after that day"], ["before_start", "before that day"], ["any", "at any time"]], lab.timing, (v) => (lab.timing = v)));
    parts.push(remove("lab test", () => q.labs.splice(i, 1)));
  });
  parts.push("?");
  $("sentence").replaceChildren(...parts);

  const add = (label, action, show = true) => show && h("button", { type: "button", onclick: () => { action(); drawSentence(); } }, `Add ${label}`);
  $("add").replaceChildren(...[
    add("a start event", () => (q.start_event = { kind: "drug", value: "metformin" }), !start),
    add("a minimum age", () => (q.min_age = 18), start && q.min_age === null),
    add("a diagnosis", () => q.diagnoses.push(DIABETES), q.diagnoses.length < 5),
    add("a drug", () => q.drugs.push("lisinopril"), q.drugs.length < 5),
    add("a lab test", () => q.labs.push({ code: SYSTOLIC, comparison: "above", value: 140, timing: "any" }), q.labs.length < 5),
  ].filter(Boolean));
  showRequest();
}

function showRequest() {
  const filled = Object.entries(question).filter(([, value]) => value !== null && !(Array.isArray(value) && !value.length));
  $("request").textContent = JSON.stringify(Object.fromEntries(filled), null, 2);
  markStale(true);
}

/* ---------- The answer ---------- */

// not_saved only happens in the online demo, which holds a fixed set of answers.
const REFUSALS = {
  too_few: { title: "Count refused", short: "Refused, too few" },
  too_close: { title: "Count refused", short: "Refused, too close" },
  not_saved: { title: "Not in the online demo", short: "Not in demo" },
};

let latest = 0;

/** After an edit, fade the old answer so it is never read as the answer to the new question. */
function markStale(stale) {
  $("ask").classList.toggle("stale", stale);
  $("stale-note").hidden = !stale;
}

async function ask() {
  const ticket = ++latest;
  let answer;
  try {
    answer = await api("/api/count", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(question) });
  } catch (error) {
    if (ticket !== latest) return;
    markStale(false);
    $("steps").replaceChildren();
    dots.show(0);
    $("result").replaceChildren(refusal("No answer", `${error.message}. Check the numbers in the question, then count again.`));
    return;
  }
  if (ticket !== latest) return;
  markStale(false);
  remember(answer);
  $("steps-title").hidden = answer.status === "refused";
  if (answer.status === "refused") {
    $("result").replaceChildren(refusal(REFUSALS[answer.reason].title, answer.message));
    $("steps").replaceChildren();
    $("dots-note").textContent = `${number(totalPatients)} patients in the dataset. None are highlighted, because no count is shown.`;
    dots.show(0);
    return;
  }
  $("result").replaceChildren(h("div", { class: "count" }, number(answer.count)), h("p", {}, `of ${number(totalPatients)} patients match`));
  $("dots-note").textContent = "One dot per patient, in random order. A dot never stands for a particular person.";
  $("steps").replaceChildren(...answer.steps.map((step) => h("div", { class: step.count === null ? "step hidden-step" : "step" },
    h("span", {}, step.label.replace("Hemoglobin A1c/Hemoglobin.total in Blood", "HbA1c")),
    h("div", { class: "bar-track" }, step.count === null
      ? "Hidden, because the gap to the next step is under 10 patients"
      : h("div", { class: "bar", style: `width:${(100 * step.count) / totalPatients}%` })),
    h("span", { class: "number" }, step.count === null ? "" : number(step.count)))));
  dots.show(answer.count);
}

/* ---------- Questions asked since the page was opened ---------- */

const asked = [];

function sentenceText() {
  const copy = $("sentence").cloneNode(true), live = $("sentence").querySelectorAll("select, input");
  copy.querySelectorAll("select, input").forEach((field, i) => field.replaceWith(live[i].tagName === "SELECT" ? live[i].selectedOptions[0].text : live[i].value));
  copy.querySelectorAll(".remove").forEach((button) => button.remove());
  return copy.textContent.replace(/\s+/g, " ").replace(/ ([,?%])/g, "$1");
}

function remember(answer) {
  const text = sentenceText(), saved = structuredClone(question);
  const repeat = asked.findIndex((item) => item.text === text);
  if (repeat >= 0) asked.splice(repeat, 1);
  asked.unshift({ text, saved, answer });
  asked.length = Math.min(asked.length, 8);
  const outcome = ({ status, reason, count }) => status === "ok" ? number(count) : REFUSALS[reason].short;
  $("history").replaceChildren(table([["Question"], ["Result", "number"], [""]], asked.map((item) => [item.text,
    h("span", { class: item.answer.status === "ok" ? "" : "removed" }, outcome(item.answer)),
    h("button", { type: "button", class: "link", "aria-label": `Open again: ${item.text}`,
      onclick: () => { question = structuredClone(item.saved); drawSentence(); ask(); scrollTo({ top: 0 }); } }, "Open again")])));
}

const refusal = (title, message) => h("div", { class: "refusal" }, h("strong", {}, title), h("p", {}, message));

const dots = {
  order: [], lit: 0, frame: 0,
  prepare(total) {
    this.order = [...Array(total).keys()];
    for (let i = total - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [this.order[i], this.order[j]] = [this.order[j], this.order[i]]; }
  },
  show(target) {
    cancelAnimationFrame(this.frame);
    const from = this.lit, began = performance.now(), length = matchMedia("(prefers-reduced-motion: reduce)").matches ? 1 : 500;
    const tick = (now) => {
      const progress = Math.min(1, Math.max(0, (now - began) / length));
      this.lit = Math.round(from + (target - from) * progress);
      this.draw();
      if (progress < 1) this.frame = requestAnimationFrame(tick);
    };
    this.frame = requestAnimationFrame(tick);
  },
  draw() {
    const canvas = $("dots"), width = canvas.clientWidth, total = this.order.length;
    if (!width || !total) return;
    const columns = Math.ceil(Math.sqrt(total * 1.9)), gap = width / columns, height = Math.ceil(total / columns) * gap, ratio = devicePixelRatio || 1;
    canvas.width = width * ratio; canvas.height = height * ratio; canvas.style.height = `${height}px`;
    const pen = canvas.getContext("2d");
    pen.scale(ratio, ratio);
    this.order.forEach((cell, rank) => {
      const on = rank < this.lit;
      pen.fillStyle = on ? "#0a7d8c" : "#c5d2d6";
      pen.beginPath();
      pen.arc((cell % columns + 0.5) * gap, (Math.floor(cell / columns) + 0.5) * gap, gap * (on ? 0.46 : 0.27), 0, 7);
      pen.fill();
    });
  },
};

/* ---------- The other sections ---------- */

function table(headings, rows) {
  const cell = (tag, value, i) => h(tag, { class: headings[i][1] || null }, value);
  return h("div", { class: "scroll" }, h("table", {},
    h("thead", {}, h("tr", {}, ...headings.map(([text], i) => cell("th", text, i)))),
    h("tbody", {}, ...rows.map((row) => h("tr", {}, ...row.map((value, i) => cell("td", value, i)))))));
}

const readable = (rule) => { const text = rule.replaceAll("_", " "); return text[0].toUpperCase() + text.slice(1); };

const sum = (key) => report.files.reduce((total, file) => total + file[key], 0);
const plural = (count, word) => `${number(count)} ${word}${count === 1 ? "" : "s"}`;

function drawOverview() {
  const answer = report.research_question, scan = report.leak_scan;
  $("finding-count").textContent = answer.status === "ok" ? number(answer.count) : "Refused";
  $("finding-of").textContent = answer.status === "ok" ? `of ${number(totalPatients)} patients` : "fewer than 10 patients match";
  $("finding-text").textContent = answer.text;
  const fixes = report.repairs.filter((item) => ["unit_converted", "unit_spelling", "stop_before_start_cleared", "long_signal_withheld"].includes(item.rule));
  $("flow").replaceChildren(...[
    ["Load", number(sum("read")), "rows from four files"],
    ["Clean", number(sum("removed")), `rows removed and logged, ${number(fixes.reduce((total, item) => total + item.rows, 0))} units, dates or signals fixed`],
    ["Protect", number(scan.identifiers_searched), "original identifiers kept out"],
    ["Store", number(sum("kept")), "private rows, ready for questions"],
  ].map(([step, value, text]) => h("li", {}, h("strong", {}, step), h("span", { class: "flow-number" }, value), h("span", {}, text))));
  $("checks").replaceChildren(table([["Check"], ["Result"], ["Detail"]], [
    ["Every row accounted for", passed(true), `${number(sum("read"))} read = ${number(sum("kept"))} kept + ${number(sum("removed"))} removed`],
    ["No original identifier in any output", passed(scan.passed), `${number(scan.values_checked)} values and ${plural(scan.columns_checked, "column")} scanned`],
    ["Privacy steps did not change the answer", passed(report.date_shift.answer_unchanged), report.date_shift.enabled ? "Same answer before and after IDs and dates changed" : "Date shifting was off for this run"],
  ]));
}

const passed = (ok) => h("span", { class: ok ? "verdict" : "verdict fail" }, ok ? "Passed" : "Failed");

function drawReport() {
  $("data-lead").textContent = `${number(sum("read"))} rows read, ${number(sum("kept"))} kept and ${number(sum("removed"))} removed. The totals add up for every file, or the run would have stopped.`;
  $("files").replaceChildren(table([["File"], ["Rows read", "number"], ["Kept", "number"], ["Removed", "number"]],
    report.files.map((file) => [`${file.file}.csv`, number(file.read), number(file.kept), number(file.removed)])));
  const rules = (items) => table([["Rule"], ["File"], ["Rows", "number"], ["What we did and why"]],
    items.map((item) => [readable(item.rule), item.file, number(item.rows), item.why]));
  $("rejections").replaceChildren(report.rejections.length ? rules(report.rejections) : "No rows were removed.");
  $("repairs").replaceChildren(rules(report.repairs));
  $("blanks").replaceChildren(table([["Field"], ["File"], ["Rows", "number"], ["What it means"]],
    (report.blank_fields || []).map((item) => [item.field, item.file, number(item.rows), item.treatment])));
  const scan = report.leak_scan;
  $("scan").textContent = `Before publishing, a scanner searched ${number(scan.values_checked)} output values for ${number(scan.identifiers_searched)} original names, addresses and ID numbers. It found none. A single match would have stopped the run.`;
  $("shift").textContent = report.date_shift.enabled
    ? "Yes. The pipeline answers the research question once on the cleaned real dates and again on the shifted private dataset. It publishes only if both answers match, and they did."
    : "Date shifting was turned off for this run. Run again without --no-date-shift to turn it on.";
}

async function runTests() {
  const button = $("run-tests");
  button.disabled = true; button.textContent = "Running…";
  try {
    const results = await api("/api/bad-inputs", { method: "POST" });
    const row = (test) => h("div", { class: "test" }, h("strong", {}, test.title), h("span", {}, test.input),
      h("span", {}, h("span", { class: test.passed ? "verdict" : "verdict fail" }, test.passed ? "Handled. " : "Not handled. "), test.actual));
    $("tests").replaceChildren(
      h("h2", {}, `${results.filter((test) => test.passed).length} of ${results.length} handled as expected`),
      ...results.filter((test) => test.kind === "row").map(row),
      h("h2", {}, "Prying queries"), ...results.filter((test) => test.kind === "query").map(row));
  } catch (error) {
    $("tests").replaceChildren(refusal("The tests did not run", `${error.message}. Try again.`));
  }
  button.disabled = false; button.textContent = "Show the bad input tests again";
}

function showView() {
  const wanted = location.hash.slice(1), views = [...document.querySelectorAll(".view")];
  const current = views.some((view) => view.id === wanted) ? wanted : "overview";
  views.forEach((view) => (view.hidden = view.id !== current));
  document.querySelectorAll("nav a").forEach((link) => link.hash === `#${current}` ? link.setAttribute("aria-current", "page") : link.removeAttribute("aria-current"));
  scrollTo(0, 0);
  if (current === "ask") dots.draw();
}

async function start() {
  addEventListener("hashchange", showView);
  addEventListener("resize", () => dots.draw());
  $("question").addEventListener("submit", (event) => { event.preventDefault(); ask(); });
  $("reset").addEventListener("click", () => { question = researchQuestion(); drawSentence(); ask(); });
  $("run-tests").addEventListener("click", runTests);
  document.querySelectorAll("[data-example]").forEach((button) => button.addEventListener("click", () => {
    question = EXAMPLES[button.dataset.example](); drawSentence(); ask();
  }));
  showView();
  try {
    [catalog, report] = await Promise.all([api("/api/catalog"), api("/api/report")]);
  } catch (error) {
    $("result").replaceChildren(refusal("The page could not load its data", `${error.message}. Check that run.py --serve is still running, then reload.`));
    return;
  }
  totalPatients = report.files.find((file) => file.file === "patients").kept;
  dots.prepare(totalPatients);
  drawOverview(); drawReport(); drawSentence(); ask();
}

start();
