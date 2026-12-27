"use strict";

const byId = id => document.getElementById(id);
const form = byId("ask");
const question = byId("question");
const scope = byId("scope");
const upload = byId("csv-file");
const uploadStatus = byId("upload-status");
const reset = byId("reset");
const submit = form.querySelector(".primary");
const exampleButtons = [...document.querySelectorAll(".examples button")];
const reportButton = byId("download-report");
const csvButton = byId("download-csv");
const printButton = byId("print-report");
const themeToggle = byId("theme-toggle");
const claudeCode = byId("claude-code");
const claudeButton = byId("run-claude");
const examples = {
  onboarding: "What blocks onboarding setup?",
  reporting: "What problems appear in CSV exports?",
  billing: "What happens after a payment retry?",
};
let sampleStats;
let csvText = null;
let datasetName = "Synthetic sample";
let analysis = null;
let busy = false;
let analysisType = "question";
const modeButtons = [byId("question-mode"), byId("overview-mode")];
const consent = byId("claude-consent");

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function request(url, data) {
  const options = data ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
  } : {};
  const response = await fetch(url, options);
  const payload = await response.json();
  if (!response.ok) {
    throw new Error(typeof payload.detail === "string" ? payload.detail : "The server could not process this request.");
  }
  return payload;
}

function setBusy(value) {
  busy = value;
  for (const control of [upload, submit, scope, question, reset, claudeCode, claudeButton, ...exampleButtons, ...modeButtons, consent,
    ...document.querySelectorAll(".topic-choice")]) control.disabled = value;
  byId("results").setAttribute("aria-busy", String(value));
}

function syncTheme() {
  const dark = document.documentElement.dataset.theme !== "light";
  themeToggle.textContent = dark ? "Dark" : "Light";
  themeToggle.setAttribute("aria-pressed", String(dark));
}

themeToggle.addEventListener("click", () => {
  const theme = document.documentElement.dataset.theme === "light" ? "dark" : "light";
  document.documentElement.dataset.theme = theme;
  try { localStorage.setItem("feedback-brief-theme", theme); } catch { /* Current theme still applies. */ }
  syncTheme();
});
syncTheme();

function syncTopicButtons() {
  for (const button of document.querySelectorAll(".topic-choice")) {
    button.setAttribute("aria-pressed", String(button.dataset.topic === scope.value));
  }
}

function setMode(mode, clear = true) {
  analysisType = mode;
  modeButtons.forEach((button, index) => button.setAttribute("aria-pressed", String(index === (mode === "question" ? 0 : 1))));
  byId("question-label").textContent = mode === "overview" ? "What should the summary focus on?" : "What do you want to investigate?";
  submit.textContent = mode === "overview" ? "Build evidence brief →" : "Find evidence →";
  if (mode === "overview") question.value = "Summarize key feedback themes, concerns, positive signals and next steps.";
  else if (question.value.startsWith("Summarize key feedback themes")) question.value = "";
  if (clear) clearReport("Run the selected analysis to begin.");
}
modeButtons[0].addEventListener("click", () => setMode("question"));
modeButtons[1].addEventListener("click", () => setMode("overview"));

function updateDataset(info) {
  byId("dataset-label").textContent = datasetName;
  byId("dataset-records").textContent = info.tickets;
  byId("dataset-users").textContent = info.users;
  byId("reset").hidden = csvText === null;
  scope.replaceChildren(new Option("All topics", "all"), ...info.topics.map(topic => new Option(topic.name, topic.name)));
  byId("topics").replaceChildren(...info.topics.map(topic => {
    const item = node("li", undefined, "topic-row");
    const choice = node("button", undefined, "topic-choice");
    choice.type = "button";
    choice.dataset.topic = topic.name;
    choice.disabled = busy;
    choice.addEventListener("click", () => {
      scope.value = scope.value === topic.name ? "all" : topic.name;
      syncTopicButtons();
      if (question.value.trim().length >= 3) investigate();
      else {
        clearReport("Ask a question to search the selected topic.");
        question.focus();
      }
    });
    const bar = node("progress", undefined, "topic-bar");
    bar.max = info.tickets;
    bar.value = topic.tickets;
    bar.setAttribute("aria-label", topic.name + " share of records");
    choice.append(node("span", topic.name), node("span", String(topic.tickets)), bar);
    item.append(choice);
    return item;
  }));
  syncTopicButtons();
  document.querySelector(".examples").hidden = csvText !== null;
  byId("claude-panel").hidden = !info.claude_available;
  byId("provider-status").textContent = info.claude_available ? "Claude available" : "Evidence mode";
  byId("consent-label").hidden = csvText === null;
  byId("claude-help").textContent = csvText === null
    ? "Claude receives your question and selected synthetic feedback, then proposes cited findings and actions."
    : "Claude receives your question and selected record IDs and feedback text (not separate user IDs or team fields). Remove personal or confidential details from the feedback itself before proceeding.";
  consent.checked = false;
  byId("claude-panel").open = false;
  claudeCode.value = "";
  byId("claude-status").textContent = "";
}

function clearReport(message) {
  analysis = null;
  for (const id of ["ticket-count", "user-count", "result-count"]) byId(id).textContent = "–";
  byId("report-scope").textContent = "Results for the completed investigation";
  byId("report-question").hidden = true;
  byId("copy-status").textContent = "";
  byId("claims").replaceChildren();
  byId("insights").replaceChildren();
  for (const id of ["summary-panel", "insight-panel", "sources-title"]) byId(id).hidden = true;
  byId("sources").replaceChildren();
  byId("status").textContent = message;
  reportButton.disabled = true;
  csvButton.disabled = true;
  printButton.disabled = true;
}

function citationLinks(ids) {
  const links = node("span", undefined, "source-links");
  for (const id of ids) {
    const link = node("a", id);
    link.href = "#source-" + encodeURIComponent(id);
    links.append(link);
  }
  return links;
}

function showReport(data, asked, topicLabel) {
  analysis = {data, asked, topicLabel, datasetName};
  byId("report-scope").textContent = datasetName + " · " + topicLabel;
  byId("report-question").textContent = asked;
  byId("report-question").hidden = false;
  byId("ticket-count").textContent = data.stats.tickets;
  byId("user-count").textContent = data.stats.users;
  byId("result-count").textContent = data.sources.length;
  const messages = {
    evidence: "Original feedback ranked by relevance.",
    model: "Model summary with links to the retrieved records. Review the original evidence.",
    model_fallback: "A model summary is unavailable. Review the original feedback below.",
    claude: "Claude analyzed the selected records. Verify AI findings and recommendations against the original feedback.",
    claude_consent_required: "Confirm permission to share anonymized feedback with Anthropic before requesting AI analysis.",
    claude_denied: "The Claude access code did not match. The key-free results are shown below.",
    claude_unavailable: "Claude is unavailable for this dataset. The key-free results are shown below.",
    claude_fallback: "Claude could not produce a supported summary. The key-free results are shown below.",
    no_match: "No matching feedback. Try a more specific question or a different topic.",
  };
  byId("status").textContent = (messages[data.mode] || "Analysis complete.") +
    (data.analysis_type === "overview" ? " Overview uses " + data.sources.length + " of " + data.stats.tickets + " records in scope, balanced by topic where possible." : "");
  const generated = data.claims.length > 0;
  const summary = generated ? data.claims : data.brief.summary;
  byId("summary-panel").hidden = !summary.length;
  byId("summary-title").textContent = generated
    ? (data.mode === "claude" ? "Claude summary" : "Model summary")
    : "Key-free evidence summary";
  for (const claim of summary) {
    const paragraph = node("p", generated ? claim.text : "“" + claim.text + "”", "claim");
    paragraph.append(citationLinks(claim.citations));
    byId("claims").append(paragraph);
  }
  const actions = data.ai_actions?.length ? data.ai_actions : data.brief.actions;
  byId("insight-title").textContent = data.ai_actions?.length ? "Claude recommendations" : "Suggested next checks";
  byId("insight-panel").hidden = !actions.length;
  for (const insight of actions) {
    const card = node("article", undefined, "insight-card");
    card.append(node("h4", insight.title), node("p", insight.action),
      node("p", insight.measure, "small"), citationLinks(insight.citations));
    byId("insights").append(card);
  }
  byId("sources-title").hidden = !data.sources.length;
  for (const source of data.sources) {
    const record = node("li", undefined, "record");
    record.id = "source-" + source.id;
    const heading = node("div", undefined, "record-heading");
    heading.append(node("p", source.id + " · " + source.topic, "record-title"));
    if (navigator.clipboard?.writeText) {
      const copy = node("button", "Copy quote", "button secondary copy-source");
      copy.type = "button";
      copy.setAttribute("aria-label", "Copy quote from " + source.id);
      copy.addEventListener("click", async () => {
        try {
          await navigator.clipboard.writeText(source.text + " [" + source.id + "]");
          copy.textContent = "Copied";
          byId("copy-status").textContent = "Copied quote from " + source.id;
        } catch {
          copy.textContent = "Copy failed";
          byId("copy-status").textContent = "Clipboard unavailable. Select the quote to copy it.";
        }
      });
      heading.append(copy);
    }
    record.append(heading, node("p", source.text));
    byId("sources").append(record);
  }
  reportButton.disabled = false;
  csvButton.disabled = data.sources.length === 0;
  printButton.disabled = false;
}

async function investigate(accessCode) {
  if (busy || !form.reportValidity()) return;
  const asked = question.value.trim();
  if (asked.length < 3) {
    clearReport("Enter a question of at least three characters.");
    question.focus();
    return;
  }
  const topicLabel = scope.selectedOptions[0].text;
  setBusy(true);
  byId("claude-status").textContent = "";
  clearReport(accessCode ? "Searching and requesting a Claude summary…" : "Searching the feedback dataset…");
  try {
    const payload = {question: asked, topic: scope.value, csv_text: csvText, analysis_type: analysisType, consent_to_claude: consent.checked};
    if (accessCode) payload.claude_access_code = accessCode;
    const data = await request("/api/ask", payload);
    showReport(data, asked, topicLabel);
    if (data.mode === "claude_denied") byId("claude-status").textContent = "Check your workspace access code.";
  } catch (error) {
    clearReport(error.message || "The search could not finish. Try again.");
  } finally {
    setBusy(false);
  }
}

upload.addEventListener("change", async () => {
  const file = upload.files[0];
  if (!file || busy) return;
  setBusy(true);
  uploadStatus.removeAttribute("data-error");
  uploadStatus.textContent = "Validating the CSV…";
  try {
    if (!file.name.toLowerCase().endsWith(".csv") || file.size > 120000) {
      throw new Error("Select a .csv file of 120 KB or less.");
    }
    const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    const summary = await request("/api/dataset", {csv_text: text});
    csvText = text;
    datasetName = file.name;
    updateDataset(summary);
    uploadStatus.textContent = summary.tickets + " records from " + summary.users + " distinct users loaded.";
    setMode("overview", false);
    clearReport("Build an evidence brief or request a Claude analysis of your uploaded dataset.");
    setBusy(false);
    question.focus();
  } catch (error) {
    uploadStatus.dataset.error = "";
    uploadStatus.textContent = (error instanceof TypeError ? "Use a valid UTF-8 CSV file." : error.message) + " The previous dataset remains active.";
  } finally {
    upload.value = "";
    setBusy(false);
  }
});

function download(text, filename, type) {
  const url = URL.createObjectURL(new Blob([text], {type}));
  const link = document.createElement("a");
  link.href = url;
  link.download = filename;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1500);
}

function escapeMarkdown(value) {
  return String(value).replace(/[\r\n]+/g, " ").replace(/&/g, "&amp;")
    .replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/[\\`*_{}[\]()#!|]/g, "\\$&");
}

function csvCell(value) {
  let text = String(value);
  if (/^[\t\r\n]|^\s*[=+\-@\uFF1D\uFF0B\uFF0D\uFF20]/u.test(text)) text = "'" + text;
  return '"' + text.replaceAll('"', '""') + '"';
}

reportButton.addEventListener("click", () => {
  if (!analysis) return;
  const {data, asked, topicLabel, datasetName: name} = analysis;
  const lines = [
    "# Feedback analysis report", "",
    "- Dataset: " + escapeMarkdown(name),
    "- Question: " + escapeMarkdown(asked),
    "- Scope: " + escapeMarkdown(topicLabel),
    "- Records in scope: " + data.stats.tickets,
    "- Distinct users in scope: " + data.stats.users,
    "- Evidence records shown: " + data.sources.length,
    "- Analysis mode: " + escapeMarkdown(data.mode),
    "- Selection: " + (data.analysis_type === "overview" ? "Topic-balanced sample" : "Question relevance"),
    "", "## Topic breakdown", "",
    ...data.stats.topics.map(topic => "- " + escapeMarkdown(topic.name) + ": " + topic.tickets + " records, " + topic.users + " distinct users"),
  ];
  if (data.claims.length) {
    lines.push("", data.mode === "claude" ? "## Claude summary" : "## Model summary", "", ...data.claims.map(claim =>
      "- " + escapeMarkdown(claim.text) + " (" + claim.citations.map(escapeMarkdown).join(", ") + ")"));
  } else if (data.brief.summary.length) {
    lines.push("", "## Key-free evidence summary", "", ...data.brief.summary.map(item =>
      "- “" + escapeMarkdown(item.text) + "” (" + item.citations.map(escapeMarkdown).join(", ") + ")"));
  }
  const actions = data.ai_actions?.length ? data.ai_actions : data.brief.actions;
  if (actions.length) {
    lines.push("", data.ai_actions?.length ? "## Claude recommendations" : "## Suggested next checks", "");
    for (const item of actions) {
      lines.push("- **" + escapeMarkdown(item.title) + "** — " + escapeMarkdown(item.action)
        + " " + escapeMarkdown(item.measure) + " (" + item.citations.map(escapeMarkdown).join(", ") + ")");
    }
  }
  lines.push("", "## Source evidence", "", ...data.sources.map(source =>
    "- **" + escapeMarkdown(source.id) + "** | " + escapeMarkdown(source.topic) + " | " + escapeMarkdown(source.text)));
  if (!data.sources.length) lines.push("No matching records for the question and scope.");
  lines.push("", "Counts describe the selected dataset scope. Evidence is capped at the selected analysis limit (" + (data.evidence_limit || 4) + " records). It is not a prevalence estimate.", "");
  download(lines.join("\n"), "feedback-brief-report.md", "text/markdown;charset=utf-8");
});

csvButton.addEventListener("click", () => {
  if (!analysis) return;
  const rows = [
    ["feedback_id", "topic", "team", "feedback"],
    ...analysis.data.sources.map(source => [source.id, source.topic, source.team, source.text]),
  ];
  download("\uFEFF" + rows.map(row => row.map(csvCell).join(",")).join("\r\n") + "\r\n",
    "feedback-brief-evidence.csv", "text/csv;charset=utf-8");
});

printButton.addEventListener("click", () => {
  if (analysis) window.print();
});

form.addEventListener("submit", event => { event.preventDefault(); investigate(); });
claudeButton.addEventListener("click", () => {
  if (csvText !== null && !consent.checked) {
    byId("claude-status").textContent = "Confirm the data-sharing permission first.";
    consent.focus();
    return;
  }
  const code = claudeCode.value;
  if (!code) {
    byId("claude-status").textContent = "Enter the workspace access code.";
    claudeCode.focus();
    return;
  }
  claudeCode.value = "";
  investigate(code);
});
scope.addEventListener("change", () => {
  syncTopicButtons();
  clearReport("Run the question again to search the selected topic.");
});
for (const button of exampleButtons) {
  button.addEventListener("click", () => {
    const topic = button.dataset.topic;
    setMode("question", false);
    question.value = examples[topic];
    scope.value = topic;
    syncTopicButtons();
    investigate();
  });
}

async function loadSample() {
  setBusy(true);
  try {
    sampleStats ||= await request("/api/overview");
    csvText = null;
    datasetName = "Synthetic sample";
    updateDataset(sampleStats);
    uploadStatus.textContent = "";
    uploadStatus.removeAttribute("data-error");
    setMode("question", false);
    question.value = examples.onboarding;
  } catch {
    clearReport("The sample dataset could not load. Refresh or upload a CSV.");
    return;
  } finally {
    setBusy(false);
  }
  investigate();
}
reset.addEventListener("click", () => {
  loadSample();
  upload.focus();
});
loadSample();

