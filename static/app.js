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
const actionButton = byId("download-actions");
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
let columnMap = null;
let pendingFile = null;
let dashboard = null;
let dashboardRequest = 0;
let selectedTheme = "all";
let recordPage = 0;
let providerAvailable = false;
let signedIn = false;
let signedInUsername = null;
let conversation = [];
const modeButtons = [byId("question-mode"), byId("overview-mode"), byId("full-mode")];
const consent = byId("claude-consent");

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text !== undefined) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function request(url, data, method) {
  const options = data ? {
    method: method || "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(data),
  } : method ? {method} : {};
  const response = await fetch(url, options);
  const payload = await response.json().catch(() => ({}));
  if (!response.ok) {
    throw new Error(typeof payload.detail === "string" ? payload.detail : "The server could not process this request.");
  }
  return payload;
}

function setBusy(value) {
  busy = value;
  for (const control of [upload, submit, scope, question, reset, claudeCode, claudeButton, ...exampleButtons, ...modeButtons, consent,
    ...document.querySelectorAll(".topic-choice")]) control.disabled = value;
  for (const control of [...document.querySelectorAll("#mapping-form button, #mapping-form select"), byId("mapping-instruction"),
    byId("suggest-mapping"), byId("claude-username"), byId("session-login"), byId("session-logout"), byId("followup-input"), byId("followup-submit"), byId("followup-mode")]) control.disabled = value;
  submit.disabled = value || analysisType === "full";
  modeButtons[2].disabled = value || !providerAvailable;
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
  if (mode === "full" && !providerAvailable) return;
  analysisType = mode;
  modeButtons.forEach((button, index) => button.setAttribute("aria-pressed", String(index === ["question", "overview", "full"].indexOf(mode))));
  byId("question-label").textContent = mode !== "question" ? "What should the summary focus on?" : "What do you want to investigate?";
  submit.textContent = mode === "overview" ? "Build evidence brief →" : mode === "full" ? "Use Claude below" : "Find evidence →";
  submit.disabled = busy || mode === "full";
  if (mode !== "question") question.value = "Summarize key feedback themes, concerns, positive signals and next steps.";
  else if (question.value.startsWith("Summarize key feedback themes")) question.value = "";
  if (mode === "full") byId("claude-panel").open = true;
  claudeButton.textContent = mode === "full" ? "Analyze full dataset with Claude" : "Analyze with Claude";
  if (clear) clearReport(mode === "full" ? "Full analysis sends all feedback in bounded batches. Review coverage before using the report." : "Run the selected analysis to begin.");
}
modeButtons[0].addEventListener("click", () => setMode("question"));
modeButtons[1].addEventListener("click", () => setMode("overview"));
modeButtons[2].addEventListener("click", () => setMode("full"));

function updateDataset(info) {
  byId("dataset-label").textContent = datasetName;
  byId("dataset-records").textContent = info.tickets;
  byId("dataset-users").textContent = info.users;
  byId("dataset-user-caption").textContent = columnMap && !columnMap.user_id ? "Generated IDs" : "Users";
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
      refreshAnalytics();
      if (question.value.trim().length >= 3 && analysisType !== "full") investigate();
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
  providerAvailable = Boolean(info.claude_available);
  byId("claude-panel").hidden = !providerAvailable;
  byId("followup-mode").querySelector('option[value="claude"]').disabled = !providerAvailable;
  modeButtons[2].disabled = busy || !providerAvailable;
  byId("provider-status").textContent = info.claude_available ? "Claude available" : "Evidence mode";
  byId("consent-label").hidden = csvText === null;
  byId("claude-help").textContent = csvText === null
    ? "Claude receives your question and selected synthetic feedback, then proposes cited findings and actions."
    : "Claude receives your question and selected record IDs and feedback text (not separate user IDs or team fields). Remove personal or confidential details from the feedback itself before proceeding.";
  consent.checked = false;
  byId("claude-panel").open = false;
  claudeCode.value = "";
  byId("claude-status").textContent = "";
  refreshAnalytics();
}

function clearReport(message, preserveConversation = false) {
  actionButton.disabled = true;
  analysis = null;
  if (!preserveConversation) {
    conversation = [];
    byId("conversation").replaceChildren();
    byId("followup-status").textContent = "";
  }
  byId("assistant-panel").hidden = true;
  byId("coverage-panel").hidden = true;
  byId("ai-sentiment-panel").hidden = true;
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
    claude_batch: "Claude completed the batch analysis. Verify the findings against cited feedback.",
    claude_batch_partial: "Claude completed only part of the batch analysis. Review coverage and treat this as partial.",
    claude_rate_limited: "The workspace usage limit was reached. Wait before requesting another Claude analysis.",
    claude_quota: "The workspace usage limit was reached. Key-free evidence remains available.",
    claude_consent_required: "Confirm permission to share anonymized feedback with Anthropic before requesting AI analysis.",
    claude_denied: "The Claude access code did not match. The key-free results are shown below.",
    claude_unavailable: "Claude is unavailable for this dataset. The key-free results are shown below.",
    claude_fallback: "Claude could not produce a supported summary. The key-free results are shown below.",
    no_match: "No matching feedback. Try a more specific question or a different topic.",
  };
  byId("status").textContent = (messages[data.mode] || "Analysis complete.") +
    (data.analysis_type === "overview" ? " Overview uses " + data.sources.length + " of " + data.stats.tickets + " records in scope, balanced by topic where possible." : "");
  if (data.coverage) {
    const coverage = data.coverage;
    const covered = Number(coverage.analyzed_records || 0);
    const total = Number(coverage.total_records || data.stats.tickets);
    byId("coverage-panel").hidden = false;
    byId("coverage-progress").max = Math.max(1,total);
    byId("coverage-progress").value = covered;
    byId("coverage-text").textContent = covered + " of " + total + " records processed by successful AI batches · " +
      (coverage.successful_batches ?? 0) + " / " + (coverage.total_batches ?? 0) + " batches completed.";
  }
  byId("ai-sentiment-panel").hidden = !data.ai_sentiment;
  if (data.ai_sentiment) {
    const info = data.ai_sentiment;
    const counts = info.counts || {};
    byId("ai-sentiment-coverage").textContent = formatNumber(info.classified) + " of " + formatNumber(info.total) + " records classified · " +
      (info.complete ? "complete" : "partial coverage / review missing labels");
    byId("ai-sentiment-bar").setAttribute("aria-label", sentiments.map(key => titleCase(key) + ": " + formatNumber(counts[key])).join(", "));
    byId("ai-sentiment-bar").replaceChildren(...sentiments.filter(key => counts[key]).map(key => {
      const segment = node("span",undefined,key); segment.style.flex=String(counts[key]); return segment;
    }));
    byId("ai-sentiment-counts").replaceChildren(...sentiments.map(key => {
      const item=node("li",undefined,"sentiment-static");
      item.append(node("i",undefined,"legend-dot " + key),node("span",titleCase(key)),node("strong",formatNumber(counts[key]) + " · " + percentage(counts[key],info.classified) + "%"));
      return item;
    }));
  }
  byId("claims").replaceChildren();
  byId("insights").replaceChildren();
  byId("sources").replaceChildren();
  const generated = data.claims.length > 0;
  const summary = generated ? data.claims : data.brief.summary;
  byId("summary-panel").hidden = !summary.length;
  byId("summary-title").textContent = generated
    ? (data.mode.startsWith("claude") ? "Claude summary" : "Model summary")
    : "Key-free evidence summary";
  for (const claim of summary) {
    const paragraph = node("p", generated ? claim.text : "“" + claim.text + "”", "claim");
    paragraph.append(citationLinks(claim.citations));
    byId("claims").append(paragraph);
  }
  const actions = reportActions(data);
  byId("action-method").textContent = data.ai_actions?.length
    ? "Suggested by Claude. Review the evidence before assigning tasks."
    : "Suggested using topic rules and matching feedback.";
  byId("insight-panel").hidden = !actions.length;
  actionButton.disabled = !actions.length;
  for (const insight of actions) {
    const card = node("article", undefined, "insight-card");
    const meta = node("p", undefined, "action-meta");
    const unit = insight.distinct_users === 1 ? "cited user" : "cited users";
    meta.append(node("span", "Suggested owner: " + insight.owner), node("span", insight.distinct_users + " " + unit));
    card.append(node("h4", insight.title), meta, node("p", insight.action),
      node("p", "Measure: " + insight.measure, "small"), citationLinks(insight.citations));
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
  byId("assistant-panel").hidden = false;
  byId("followup-mode").value = providerAvailable && generated && data.mode.startsWith("claude") ? "claude" : "evidence";
}

async function investigate(accessCode, useClaude = false) {
  if (busy || !form.reportValidity() || (analysisType === "full" && !useClaude)) return;
  const asked = question.value.trim();
  if (asked.length < 3) {
    clearReport("Enter a question of at least three characters.");
    question.focus();
    return;
  }
  const topicLabel = scope.selectedOptions[0].text;
  setBusy(true);
  byId("claude-status").textContent = "";
  clearReport(useClaude ? (analysisType === "full" ? "Analyzing the dataset in batches. This may take a moment…" : "Searching and requesting a Claude summary…") : "Searching the feedback dataset…");
  try {
    const payload = {question: asked, ...datasetPayload(), analysis_type: analysisType, consent_to_claude: consent.checked, use_claude: useClaude};
    if (accessCode) payload.claude_access_code = accessCode;
    const data = await request("/api/ask", payload);
    showReport(data, asked, topicLabel);
    appendConversation(asked, data);
    if (data.mode === "claude_denied") { byId("claude-status").textContent = "Check your workspace access code or sign in again."; getSession(); }
  } catch (error) {
    clearReport(error.message || "The search could not finish. Try again.");
  } finally {
    setBusy(false);
  }
}

function datasetPayload() {
  return {csv_text: csvText, topic: scope.value, column_map: columnMap};
}

function showMapping(metadata) {
  const fields = [
    ["feedback", "Feedback text (required)"], ["user_id", "Customer / user ID"],
    ["topic", "Topic / category"], ["team", "Team"], ["feedback_id", "Feedback record ID"]
  ];
  byId("mapping-fields").replaceChildren(...fields.map(([key, caption]) => {
    const label = node("label", caption);
    label.htmlFor = "map-" + key;
    const select = node("select");
    select.id = "map-" + key;
    select.required = key === "feedback";
    select.append(new Option(key === "feedback" ? "Select a column" : "Do not map", ""), ...metadata.headers.map(header => new Option(header,header)));
    select.value = metadata.suggested_mapping?.[key] || "";
    label.append(select);
    return label;
  }));
  byId("column-map-panel").hidden = false;
  uploadStatus.textContent = "Review the suggested column mapping to import.";
}

async function importCsv(text, name, mapping) {
  const summary = await request("/api/dataset", {csv_text: text, column_map: mapping});
  csvText = text;
  columnMap = mapping;
  datasetName = name;
  pendingFile = null;
  byId("column-map-panel").hidden = true;
  updateDataset(summary);
  uploadStatus.removeAttribute("data-error");
  uploadStatus.textContent = summary.tickets + " records from " +
    (columnMap && !columnMap.user_id ? summary.users + " generated row identifiers loaded." : summary.users + " distinct users loaded.");
  setMode("overview", false);
  clearReport("Build an evidence brief or request a Claude analysis of your uploaded dataset.");
  question.focus();
}

upload.addEventListener("change", async () => {
  const file = upload.files[0];
  if (!file || busy) return;
  setBusy(true);
  uploadStatus.removeAttribute("data-error");
  uploadStatus.textContent = "Checking CSV columns…";
  pendingFile = null;
  byId("column-map-panel").hidden = true;
  try {
    if (!file.name.toLowerCase().endsWith(".csv") || file.size > 120000) throw new Error("Select a .csv file of 120 KB or less.");
    const text = new TextDecoder("utf-8", {fatal: true}).decode(await file.arrayBuffer());
    const metadata = await request("/api/columns", {csv_text: text});
    const headers = metadata.headers.map(header => header.trim().toLowerCase());
    const canonical = ["feedback","user_id","topic"].every(key => headers.includes(key)) &&
      headers.every(header => ["feedback","user_id","topic","team","feedback_id"].includes(header));
    if (canonical) await importCsv(text, file.name, null);
    else {
      pendingFile = {text, name: file.name};
      byId("mapping-instruction").value = "";
      showMapping(metadata);
    }
  } catch (error) {
    uploadStatus.dataset.error = "";
    uploadStatus.textContent = (error instanceof TypeError ? "Use a valid UTF-8 CSV file." : error.message) + " The previous dataset remains active.";
  } finally {
    upload.value = "";
    setBusy(false);
  }
});

byId("suggest-mapping").addEventListener("click", async () => {
  if (!pendingFile || busy) return;
  setBusy(true);
  try {
    const metadata = await request("/api/columns", {csv_text: pendingFile.text, instruction: byId("mapping-instruction").value.trim()});
    showMapping(metadata);
  } catch (error) { uploadStatus.textContent = error.message; }
  finally { setBusy(false); }
});
byId("mapping-form").addEventListener("submit", async event => {
  event.preventDefault();
  if (!pendingFile || busy) return;
  const mapping = {};
  for (const key of ["feedback","user_id","topic","team","feedback_id"]) {
    const value = byId("map-" + key).value;
    if (value) mapping[key] = value;
  }
  if (new Set(Object.values(mapping)).size !== Object.values(mapping).length) {
    uploadStatus.textContent = "Use a different CSV column for each mapped field.";
    return;
  }
  setBusy(true);
  try { await importCsv(pendingFile.text, pendingFile.name, mapping); }
  catch (error) { uploadStatus.dataset.error = ""; uploadStatus.textContent = error.message; }
  finally { setBusy(false); }
});
byId("cancel-mapping").addEventListener("click", () => {
  pendingFile = null;
  byId("column-map-panel").hidden = true;
  uploadStatus.textContent = "Import cancelled; the previous dataset remains active.";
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

function reportActions(data) {
  return data.ai_actions?.length ? data.ai_actions : data.brief.actions;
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
    "- Selection: " + (data.analysis_type === "full" ? "Full dataset batch analysis (review coverage)" : data.analysis_type === "overview" ? "Topic-balanced sample" : "Question relevance"),
    ...(data.coverage ? ["- AI coverage: " + data.coverage.analyzed_records + "/" + data.coverage.total_records + " records"] : []),
    "", "## Topic breakdown", "",
    ...data.stats.topics.map(topic => "- " + escapeMarkdown(topic.name) + ": " + topic.tickets + " records, " + topic.users + " distinct users"),
  ];
  if (data.ai_sentiment) {
    lines.push("", "## Claude sentiment classification", "", "- Classified: " + data.ai_sentiment.classified + " / " + data.ai_sentiment.total,
      ...sentiments.map(key => "- " + titleCase(key) + ": " + (data.ai_sentiment.counts?.[key] || 0)));
  }
  if (data.claims.length) {
    lines.push("", data.mode.startsWith("claude") ? "## Claude summary" : "## Model summary", "", ...data.claims.map(claim =>
      "- " + escapeMarkdown(claim.text) + " (" + claim.citations.map(escapeMarkdown).join(", ") + ")"));
  } else if (data.brief.summary.length) {
    lines.push("", "## Key-free evidence summary", "", ...data.brief.summary.map(item =>
      "- “" + escapeMarkdown(item.text) + "” (" + item.citations.map(escapeMarkdown).join(", ") + ")"));
  }
  const actions = reportActions(data);
  if (actions.length) {
    lines.push("", data.ai_actions?.length ? "## Claude recommendations" : "## Suggested next checks", "");
    for (const item of actions) {
      lines.push("- **" + escapeMarkdown(item.title) + "** — " + escapeMarkdown(item.action)
        + " Measure: " + escapeMarkdown(item.measure) + " Suggested owner: " + escapeMarkdown(item.owner)
        + ". Cited users: " + item.distinct_users + ". Sources: " + item.citations.map(escapeMarkdown).join(", ") + ".");
    }
  }
  lines.push("", "## Source evidence", "", ...data.sources.map(source =>
    "- **" + escapeMarkdown(source.id) + "** | " + escapeMarkdown(source.topic) + " | " + escapeMarkdown(source.text)));
  if (!data.sources.length) lines.push("No matching records for the question and scope.");
  lines.push("", "Counts describe the selected dataset scope. Evidence excerpts are not a prevalence estimate; review AI coverage and citations.", "");
  download(lines.join("\n"), "feedback-brief-report.md", "text/markdown;charset=utf-8");
});

csvButton.addEventListener("click", () => {
  if (!analysis) return;
  const rows = [
    ["feedback_id", "topic", "team", "feedback"],
    ...analysis.data.sources.map(source => [source.id, source.topic, source.team, source.text]),
  ];
  downloadCsv(rows, "feedback-brief-evidence.csv");
});

function downloadCsv(rows, filename) {
  download("\uFEFF" + rows.map(row => row.map(csvCell).join(",")).join("\r\n") + "\r\n",
    filename, "text/csv;charset=utf-8");
}

actionButton.addEventListener("click", () => {
  if (!analysis) return;
  const {data, asked, topicLabel, datasetName: name} = analysis;
  const actions = reportActions(data);
  if (!actions.length) return;
  const rows = [
    ["dataset", "question", "scope", "title", "action", "measure", "suggested_owner", "cited_users", "source_ids", "method"],
    ...actions.map(item => [name, asked, topicLabel, item.title, item.action, item.measure, item.owner,
      item.distinct_users, item.citations.join(" "), item.method]),
  ];
  downloadCsv(rows, "feedback-brief-action-plan.csv");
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
  if (!signedIn && byId("claude-username").value.trim() && byId("claude-username").value.trim() !== "workspace") {
    byId("claude-status").textContent = "Sign in to your named workspace account first.";
    byId("session-login").focus(); return;
  }
  if (!signedIn && !code) {
    byId("claude-status").textContent = "Enter the workspace access code.";
    claudeCode.focus();
    return;
  }
  claudeCode.value = "";
  investigate(code, true);
});
scope.addEventListener("change", () => {
  syncTopicButtons();
  refreshAnalytics();
  clearReport("Run the question again to search the selected topic.");
});
for (const button of exampleButtons) {
  button.addEventListener("click", () => {
    const topic = button.dataset.topic;
    setMode("question", false);
    question.value = examples[topic];
    scope.value = topic;
    syncTopicButtons();
    refreshAnalytics();
    investigate();
  });
}

async function loadSample() {
  setBusy(true);
  try {
    sampleStats ||= await request("/api/overview");
    csvText = null;
    columnMap = null;
    pendingFile = null;
    byId("column-map-panel").hidden = true;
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


// Dashboard: each request is tied to the current scope, and stale responses are discarded.
const sentiments = ["positive", "negative", "neutral", "mixed"];
const titleCase = value => String(value ?? "").replace(/[_-]/g, " ").replace(/\b\w/g, c => c.toUpperCase());
const percentage = (value, total) => total ? Math.round(value / total * 100) : 0;
const formatNumber = value => Number(value || 0).toLocaleString();

async function refreshAnalytics() {
  const seq = ++dashboardRequest;
  const payload = datasetPayload();
  byId("analytics-content").hidden = true;
  byId("analytics-scope").textContent = (scope.selectedOptions[0]?.text || "All topics") + " · all records in scope";
  byId("analytics-status").textContent = "Calculating feedback metrics…";
  byId("export-xlsx").disabled = true;
  byId("export-pdf").disabled = true;
  byId("save-snapshot").disabled = true;
  dashboard = null;
  renderHistory();
  try {
    const result = await request("/api/analytics", payload);
    if (seq !== dashboardRequest) return;
    dashboard = result;
    selectedTheme = "all";
    recordPage = 0;
    byId("record-search").value = "";
    byId("sentiment-filter").value = "all";
    renderAnalytics();
    renderHistory();
  } catch (error) {
    if (seq === dashboardRequest) byId("analytics-status").textContent = "Dashboard unavailable: " + error.message;
  }
}

function renderAnalytics() {
  const data = dashboard;
  if (!data) return;
  const counts = data.sentiment || {};
  const total = data.total || 0;
  byId("analytics-total").textContent = formatNumber(total);
  byId("analytics-positive").textContent = percentage(counts.positive, total) + "%";
  byId("analytics-negative").textContent = percentage(counts.negative, total) + "%";
  byId("positive-count").textContent = formatNumber(counts.positive) + " records";
  byId("negative-count").textContent = formatNumber(counts.negative) + " records";
  byId("analytics-themes").textContent = data.themes?.length || 0;
  byId("sentiment-bar").setAttribute("aria-label", sentiments.map(key => titleCase(key) + ": " + formatNumber(counts[key]) + " records").join(", "));
  byId("sentiment-bar").replaceChildren(...sentiments.filter(key => counts[key]).map(key => {
    const segment = node("span", undefined, key);
    segment.style.flex = String(counts[key]);
    segment.title = titleCase(key) + ": " + percentage(counts[key], total) + "%";
    return segment;
  }));
  byId("sentiment-legend").replaceChildren(...sentiments.map(key => {
    const item = node("li");
    const button = node("button");
    button.type = "button";
    button.dataset.sentiment = key;
    button.append(node("i", undefined, "legend-dot " + key), node("span", titleCase(key)), node("strong", formatNumber(counts[key]) + " · " + percentage(counts[key], total) + "%"));
    button.addEventListener("click", () => {
      byId("sentiment-filter").value = byId("sentiment-filter").value === key ? "all" : key;
      recordPage = 0;
      renderRecords();
    });
    item.append(button);
    return item;
  }));
  const themes = [...(data.themes || [])].sort((a,b) => b.count-a.count);
  const max = themes[0]?.count || 1;
  byId("theme-bars").replaceChildren(...themes.slice(0,6).map(theme => {
    const button = node("button", undefined, "bar-button");
    button.type = "button";
    button.dataset.theme = theme.name;
    const track = node("span", undefined, "bar-track");
    const bar = node("span", undefined, "bar-fill");
    bar.style.width = Math.round(theme.count/max*100) + "%";
    track.append(bar);
    button.append(node("span", titleCase(theme.name), "bar-name"), node("strong", formatNumber(theme.count)), track);
    button.addEventListener("click", () => filterTheme(theme.name));
    return button;
  }));
  if (!themes.length) byId("theme-bars").append(node("p", "No detected themes in scope.", "small"));
  const priorities = (data.priorities || []).slice(0,6);
  byId("priority-rows").replaceChildren(...priorities.map(theme => {
    const row = node("tr");
    const name = node("td");
    const button = node("button", titleCase(theme.name));
    button.type = "button";
    button.addEventListener("click", () => filterTheme(theme.name));
    name.append(button);
    if (theme.action) name.append(node("p", theme.action, "small"));
    const tagCell = node("td");
    const priority = ["critical","high","medium","low"].includes(theme.priority) ? theme.priority : "neutral";
    tagCell.append(node("span", titleCase(theme.priority), "tag " + priority));
    row.append(name,node("td",formatNumber(theme.count)),node("td",formatNumber(theme.priority_score) + "/100"),tagCell);
    return row;
  }));
  if (!priorities.length) {
    const row=node("tr"); const cell=node("td","No priorities in scope."); cell.colSpan=4; row.append(cell); byId("priority-rows").append(row);
  }
  byId("analytics-status").textContent = "All " + formatNumber(data.coverage?.analyzed ?? total) + " of " + formatNumber(data.coverage?.total ?? total) + " scoped records examined by local heuristics.";
  byId("analytics-content").hidden = false;
  byId("export-xlsx").disabled = false;
  byId("export-pdf").disabled = false;
  byId("save-snapshot").disabled = false;
  renderRecords();
}

function filterTheme(name) {
  selectedTheme = selectedTheme === name ? "all" : name;
  recordPage = 0;
  renderRecords();
  byId("record-filter-title").scrollIntoView({block:"nearest", behavior:"smooth"});
}

function renderRecords() {
  if (!dashboard) return;
  const selectedSentiment = byId("sentiment-filter").value;
  const query = byId("record-search").value.trim().toLowerCase();
  const records = (dashboard.records || []).filter(record =>
    (selectedTheme === "all" || record.theme === selectedTheme) &&
    (selectedSentiment === "all" || record.sentiment === selectedSentiment) &&
    (!query || [record.id,record.topic,record.team,record.text,record.theme].some(value => String(value || "").toLowerCase().includes(query)))
  );
  const pageSize = 8;
  const totalPages = Math.max(1,Math.ceil(records.length/pageSize));
  recordPage = Math.max(0,Math.min(recordPage,totalPages-1));
  const current = records.slice(recordPage*pageSize,(recordPage+1)*pageSize);
  byId("record-rows").replaceChildren(...current.map(record => {
    const row = node("tr");
    const recordCell = node("td");
    const detail = node("details");
    const summary = node("summary",String(record.id || "Record"));
    detail.append(summary,node("p",record.text || "No excerpt available."));
    recordCell.append(detail);
    const tagCell = node("td");
    tagCell.append(node("span",titleCase(record.sentiment),"tag " + (sentiments.includes(record.sentiment) ? record.sentiment : "neutral")));
    row.append(recordCell,node("td",titleCase(record.topic)),tagCell,node("td",titleCase(record.theme)));
    return row;
  }));
  if (!current.length) {
    const row=node("tr"); const td=node("td","No matching feedback. Try clearing the filters."); td.colSpan=4; row.append(td); byId("record-rows").append(row);
  }
  byId("record-filter-status").textContent = formatNumber(records.length) + " matching records" + (selectedTheme !== "all" ? " · " + titleCase(selectedTheme) : "");
  byId("record-page").textContent = "Page " + (recordPage+1) + " of " + totalPages;
  byId("record-prev").disabled = recordPage === 0;
  byId("record-next").disabled = recordPage === totalPages-1;
  for (const button of document.querySelectorAll("[data-sentiment]")) button.setAttribute("aria-pressed",String(button.dataset.sentiment === selectedSentiment));
  for (const button of document.querySelectorAll(".bar-button")) button.setAttribute("aria-pressed",String(button.dataset.theme === selectedTheme));
}
byId("record-search").placeholder = "Search feedback text, ID or team";
byId("record-search").addEventListener("input", () => { recordPage = 0; renderRecords(); });
byId("sentiment-filter").addEventListener("change", () => { recordPage = 0; renderRecords(); });
byId("record-prev").addEventListener("click", () => { recordPage--; renderRecords(); });
byId("record-next").addEventListener("click", () => { recordPage++; renderRecords(); });
byId("clear-filters").addEventListener("click", () => {
  selectedTheme = "all"; recordPage = 0;
  byId("record-search").value = "";
  byId("sentiment-filter").value = "all";
  renderRecords();
});

async function exportAnalytics(format) {
  if (!dashboard) return;
  const button = byId("export-" + format);
  const seq = dashboardRequest;
  const label = format === "xlsx" ? "Excel" : "PDF";
  button.disabled = true;
  button.textContent = "Preparing " + label + "…";
  try {
    const response = await fetch("/api/export/" + format, {method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(datasetPayload())});
    if (!response.ok) throw new Error("The " + label + " report could not be created.");
    download(await response.blob(),"feedback-brief-analytics." + format,format === "xlsx" ? "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet" : "application/pdf");
  } catch (error) { if (seq === dashboardRequest) byId("analytics-status").textContent = error.message; }
  finally { button.textContent = label + " ↓"; if (dashboard && seq === dashboardRequest) button.disabled = false; }
}
byId("export-xlsx").addEventListener("click",() => exportAnalytics("xlsx"));
byId("export-pdf").addEventListener("click",() => exportAnalytics("pdf"));

// Historical comparisons store only numeric aggregate metrics. No feedback text,
// identifying columns, dataset names, questions or access codes are persisted.
const SNAPSHOT_KEY = "feedback-brief-snapshots-v1";
function readSnapshots() {
  try {
    const parsed = JSON.parse(localStorage.getItem(SNAPSHOT_KEY) || "[]");
    return Array.isArray(parsed) ? parsed.filter(item => item && Number.isFinite(item.time) && Number.isFinite(item.total) && Number.isFinite(item.themes) &&
      sentiments.every(key => Number.isFinite(item.sentiment?.[key]))).slice(0,20) : [];
  } catch { return []; }
}
function getSnapshot() {
  return dashboard ? {time:Date.now(), total:dashboard.total, themes:dashboard.themes?.length || 0,
    sentiment:Object.fromEntries(sentiments.map(key => [key,Number(dashboard.sentiment?.[key] || 0)]))} : null;
}
function renderHistory() {
  const snapshots = readSnapshots();
  const select = byId("history-select");
  const current = select.value;
  select.replaceChildren(new Option("Choose a saved snapshot",""),...snapshots.map(item => new Option(new Date(item.time).toLocaleString() + " · " + item.total + " records",String(item.time))));
  select.value = snapshots.some(item => String(item.time) === current) ? current : "";
  byId("clear-history").disabled = !snapshots.length;
  const previous = snapshots.find(item => String(item.time) === select.value);
  const active = getSnapshot();
  byId("history-comparison").replaceChildren();
  if (!active || !previous) {
    byId("history-status").textContent = snapshots.length ? "Choose a saved snapshot to compare against the current scope." : "Save at least one snapshot to compare future datasets.";
    return;
  }
  const metrics = [
    ["Feedback records", previous.total, active.total, ""],
    ["Positive share", percentage(previous.sentiment.positive,previous.total), percentage(active.sentiment.positive,active.total), "%"],
    ["Negative share", percentage(previous.sentiment.negative,previous.total), percentage(active.sentiment.negative,active.total), "%"],
    ["Detected themes", previous.themes, active.themes, ""]
  ];
  const grid = node("div",undefined,"comparison-grid");
  for (const [name,before,after,suffix] of metrics) {
    const difference = after-before;
    const card = node("div");
    card.append(node("span",name),node("strong",before + suffix + " → " + after + suffix),
      node("small",(difference >= 0 ? "+" : "") + difference + (suffix ? " percentage points" : " change")));
    grid.append(card);
  }
  byId("history-comparison").append(grid);
  byId("history-status").textContent = "Comparing two saved scopes; changes may reflect differences in dataset composition.";
}
byId("save-snapshot").addEventListener("click", () => {
  const snapshot = getSnapshot();
  if (!snapshot) return;
  try {
    localStorage.setItem(SNAPSHOT_KEY,JSON.stringify([snapshot,...readSnapshots()].slice(0,20)));
    renderHistory();
    byId("history-status").textContent = "Aggregate snapshot saved to this browser.";
  } catch { byId("history-status").textContent = "Browser storage is not available."; }
});
byId("history-select").addEventListener("change",renderHistory);
byId("clear-history").addEventListener("click",() => {
  try { localStorage.removeItem(SNAPSHOT_KEY); renderHistory(); }
  catch { byId("history-status").textContent = "Browser storage is not available."; }
});

// Use a server-issued HttpOnly session where configured. The legacy one-shot code
// remains supported, but it is never persisted in browser storage.
function syncSession() {
  byId("session-status").textContent = signedIn ? "Signed in as " + (signedInUsername || "workspace") + "." : "Sign in for consecutive AI requests. The default workspace also supports a one-time code.";
  byId("session-login").hidden = signedIn;
  byId("session-logout").hidden = !signedIn;
  claudeCode.parentElement.hidden = signedIn;
  byId("claude-username").parentElement.hidden = signedIn;
}
async function getSession() {
  try {
    const data = await request("/api/auth/session");
    signedIn = Boolean(data.authenticated);
    signedInUsername = data.username || null;
  } catch { signedIn = false; }
  syncSession();
}
byId("session-login").addEventListener("click",async () => {
  const accessCode = claudeCode.value;
  if (!accessCode) { claudeCode.focus(); byId("session-status").textContent = "Enter your workspace access code."; return; }
  setBusy(true);
  try {
    const result = await request("/api/auth/session",{access_code:accessCode,username:byId("claude-username").value.trim() || "workspace"});
    signedIn = Boolean(result.authenticated);
    signedInUsername = result.username || null;
    if (signedIn) claudeCode.value = "";
    syncSession();
    if (!signedIn) byId("session-status").textContent = "Could not sign in with that access code.";
  } catch (error) { byId("session-status").textContent = error.message; }
  finally { setBusy(false); }
});
byId("session-logout").addEventListener("click",async () => {
  setBusy(true);
  try { await request("/api/auth/session",null,"DELETE"); signedIn = false; signedInUsername = null; syncSession(); }
  catch (error) { byId("session-status").textContent = error.message; }
  finally { setBusy(false); }
});

function appendConversation(asked,data) {
  conversation.push({role:"user",content:asked});
  const summary = data.claims?.length ? data.claims : data.brief?.summary || [];
  const content = summary.map(item => item.text).join("\n").slice(0,1000) || "No supported answer was found.";
  conversation.push({role:"assistant",content});
  conversation = conversation.slice(-8);
  for (const [role,message] of [["user",asked],["assistant",content]]) {
    const element = node("article",undefined,"chat-message " + role);
    element.append(node("strong",role === "user" ? "You" : data.mode.startsWith("claude") ? "Claude / fallback" : "Evidence"),node("p",message));
    if (role === "assistant") {
      const ids = [...new Set(summary.flatMap(item => item.citations || []))];
      // Older conversation messages retain readable IDs without stale anchor links.
      if (ids.length) element.append(node("p","Sources: " + ids.join(", "),"small"));
    }
    byId("conversation").append(element);
  }
  while (byId("conversation").children.length > 8) byId("conversation").firstElementChild.remove();
}
byId("clear-chat").addEventListener("click",() => { conversation = []; byId("conversation").replaceChildren(); });
byId("followup-form").addEventListener("submit",async event => {
  event.preventDefault();
  if (busy || !analysis) return;
  const asked=byId("followup-input").value.trim();
  if (asked.length<3) return;
  const useClaude=byId("followup-mode").value === "claude";
  const accessCode=claudeCode.value;
  if (useClaude && csvText !== null && !consent.checked) {
    byId("claude-panel").open = true;
    byId("followup-status").textContent = "Confirm feedback-sharing consent in the Claude panel before continuing.";
    consent.focus(); return;
  }
  if (useClaude && !signedIn && !accessCode) {
    byId("claude-panel").open = true;
    byId("followup-status").textContent = "Sign in or enter a one-time code in the Claude panel, then submit your follow-up.";
    claudeCode.focus(); return;
  }
  setBusy(true);
  byId("followup-status").textContent = "Finding a grounded answer…";
  const payload = {question:asked,...datasetPayload(),history:conversation,analysis_type:"question",use_claude:useClaude,consent_to_claude:consent.checked};
  if (useClaude && accessCode) { payload.claude_access_code = accessCode; claudeCode.value = ""; }
  try {
    const data = await request("/api/ask",payload);
    byId("coverage-panel").hidden = true;
    showReport(data,asked,scope.selectedOptions[0].text);
    appendConversation(asked,data);
    byId("followup-input").value = "";
    byId("followup-status").textContent = data.mode === "claude_denied" ? "Sign in again or use a valid access code; evidence is shown." : "Answer and evidence updated.";
    if (data.mode === "claude_denied") getSession();
  } catch (error) { byId("followup-status").textContent = error.message; }
  finally { setBusy(false); }
});

getSession();
