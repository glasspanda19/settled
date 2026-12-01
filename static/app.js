"use strict";

const status = document.querySelector("#status");
const table = document.querySelector("#sample");

function cell(tag, text) {
  const node = document.createElement(tag);
  node.textContent = text == null ? "" : String(text);
  return node;
}

async function loadSample() {
  try {
    const response = await fetch("/api/sample", { headers: { Accept: "application/json" } });
    if (!response.ok) throw new Error("request failed");
    const data = await response.json();
    if (!Array.isArray(data.columns) || !Array.isArray(data.rows)) throw new Error("bad payload");

    const head = document.createElement("thead");
    const headRow = document.createElement("tr");
    data.columns.forEach((name) => headRow.append(cell("th", name)));
    head.append(headRow);

    const body = document.createElement("tbody");
    data.rows.slice(0, 3).forEach((row) => {
      const tr = document.createElement("tr");
      data.columns.forEach((_, index) => tr.append(cell("td", row[index])));
      body.append(tr);
    });

    table.replaceChildren(head, body);
    status.textContent = "";
  } catch (_) {
    status.textContent = "Could not load the sample.";
    table.replaceChildren();
  }
}

loadSample();
