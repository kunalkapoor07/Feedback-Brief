"use strict";
const form = document.querySelector("#ask");
const question = document.querySelector("#question");
const scope = document.querySelector("#scope");
const submit = form.querySelector(".submit");
const status = document.querySelector("#status");
const sources = document.querySelector("#sources");
const claims = document.querySelector("#claims");
const resultCount = document.querySelector("#result-count");
let overviewRequest = 0;

function node(tag, text, className) {
  const element = document.createElement(tag);
  if (text) element.textContent = text;
  if (className) element.className = className;
  return element;
}

async function jsonRequest(url, options) {
  const response = await fetch(url, options);
  if (!response.ok) throw new Error("Request failed");
  return response.json();
}

async function updateOverview() {
  const request = ++overviewRequest;
  const selected = scope.value;
  try {
    const data = await jsonRequest("/api/overview?topic=" + encodeURIComponent(selected));
    if (request !== overviewRequest) return;
    document.querySelector("#scope-label").textContent = scope.selectedOptions[0].text;
    document.querySelector("#ticket-count").textContent = data.tickets;
    document.querySelector("#user-count").textContent = data.users;
    document.querySelector("#topics").replaceChildren(...data.topics.map(topic => {
      const row = node("li", null, "topic-row");
      row.append(node("span", topic.name[0].toUpperCase() + topic.name.slice(1)), node("span", topic.tickets + " records"));
      return row;
    }));
  } catch {
    if (request === overviewRequest) document.querySelector("#scope-label").textContent = "Counts unavailable. Try changing the topic.";
  }
}

function clearEvidence(message) {
  claims.replaceChildren();
  sources.replaceChildren();
  resultCount.textContent = "";
  status.textContent = message;
}

async function investigate() {
  if (!form.reportValidity() || submit.disabled) return;
  const topic = scope.value;
  clearEvidence("Searching the feedback dataset…");
  submit.disabled = true;
  scope.disabled = true;
  try {
    const data = await jsonRequest("/api/ask", {
      method: "POST",
      headers: {"Content-Type": "application/json"},
      body: JSON.stringify({question: question.value.trim(), topic}),
    });
    const messages = {
      evidence: "Original feedback ranked by relevance.",
      model: "Model summary with links to the retrieved records. Review the original evidence.",
      model_fallback: "A model summary is unavailable. Review the original feedback below.",
      no_match: "No matching feedback. Try a more specific question or a different topic.",
    };
    status.textContent = messages[data.mode];
    resultCount.textContent = data.sources.length + " records";
    for (const item of data.claims) {
      const paragraph = node("p", item.text, "claim");
      for (const id of item.citations) {
        const link = node("a", id);
        link.href = "#" + id;
        paragraph.append(link);
      }
      claims.append(paragraph);
    }
    for (const source of data.sources) {
      const record = node("li", null, "record");
      record.id = source.id;
      record.append(node("p", source.id + " · " + source.topic, "record-title"), node("p", source.text));
      sources.append(record);
    }
  } catch {
    status.textContent = "The search could not finish. Try again.";
  } finally {
    submit.disabled = false;
    scope.disabled = false;
  }
}

form.addEventListener("submit", event => { event.preventDefault(); investigate(); });
scope.addEventListener("change", () => {
  clearEvidence("Run the question again to search the selected topic.");
  updateOverview();
});
for (const button of document.querySelectorAll(".examples button")) {
  button.addEventListener("click", () => {
    if (submit.disabled) return;
    question.value = button.textContent;
    scope.value = button.dataset.topic;
    updateOverview();
    investigate();
  });
}
updateOverview();
investigate();
