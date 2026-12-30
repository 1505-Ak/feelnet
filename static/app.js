"use strict";
const $ = (id) => document.getElementById(id);
const page = location.pathname.slice(1) || "home",
  home = ["home", "scrape"].includes(page);
let mode = "text",
  rows = [],
  count = 10;
const kinds = ["positive", "neutral", "negative"];
function node(tag, value = "", name = "") {
  const el = document.createElement(tag);
  el.textContent = value;
  el.className = name;
  return el;
}
function message(value = "") {
  $("error").hidden = !value;
  $("error").textContent = value;
}
async function api(path, options) {
  const r = await fetch(path, options);
  const value = await r.json().catch(() => null);
  if (!r.ok || !value)
    throw Error(value?.error || "Request failed. Please retry.");
  return value;
}
function setMode(next) {
  mode = next;
  message();
  document
    .querySelectorAll("[data-mode]")
    .forEach((b) => b.setAttribute("aria-pressed", b.dataset.mode === mode));
  $("writing").hidden = !["text", "batch"].includes(mode);
  $("upload").hidden = mode !== "csv";
  $("link").hidden = mode !== "link";
  $("url").disabled = mode !== "link";
  $("prompt").textContent =
    mode === "text" ? "Review text" : "One review per line";
  $("copy").maxLength = mode === "text" ? 5000 : 500000;
  update();
}
function update() {
  $("counter").textContent =
    mode === "batch"
      ? lines().length + " / 100 reviews"
      : $("copy").value.length + " / 5,000 characters";
}
const lines = () =>
  $("copy")
    .value.split(/\r?\n/)
    .map((s) => s.trim())
    .filter(Boolean);
function summary(data, title) {
  const box = $("summary");
  box.replaceChildren(node("h2", title));
  const stats = kinds.map((k) => data.filter((r) => r.sentiment === k).length);
  const chart = node("div", "", "chart"),
    ring = node("div", "", "ring");
  ring.append(
    node("strong", data.length),
    node("small", data.length === 1 ? "review" : "reviews"),
  );
  if (data.length) {
    const a = (stats[0] * 100) / data.length,
      b = ((stats[0] + stats[1]) * 100) / data.length;
    ring.style.background =
      "conic-gradient(#17826b " +
      a +
      "%,#c2cccf " +
      a +
      "% " +
      b +
      "%,#e68265 " +
      b +
      "%)";
  }
  const key = node("div", "", "key");
  kinds.forEach((k, i) => {
    const line = node("div", "", "bar");
    line.append(node("span", k, "dot " + k), node("b", stats[i]));
    key.append(line);
  });
  chart.append(ring, key);
  box.append(chart);
  if (data.length === 1) {
    const row = data[0];
    box.append(
      node(
        "b",
        row.sentiment + " · " + row.polarity.toFixed(2),
        "badge " + row.sentiment,
      ),
      node(
        "p",
        Object.entries(row.components)
          .map(([k, v]) => k + " " + v.toFixed(2))
          .join("  /  "),
      ),
    );
  } else
    box.append(
      node(
        "p",
        data.length
          ? "Mean polarity: " +
              (data.reduce((a, b) => a + b.polarity, 0) / data.length).toFixed(
                2,
              ) +
              " on a scale of −1 to +1."
          : "Analyze your first review to see its tone and model scores here.",
      ),
    );
}
function render() {
  const q = $("search").value.trim().toLowerCase(),
    filter = $("filter").value.toLowerCase();
  const matches = rows.filter(
    (r) =>
      (!filter || r.sentiment === filter) && r.text.toLowerCase().includes(q),
  );
  $("list").replaceChildren();
  $("more").hidden = matches.length <= count;
  if (!matches.length)
    $("list").append(
      node(
        "p",
        rows.length
          ? "No reviews match these filters."
          : "No reviews yet. Your analyses will appear here.",
        "empty",
      ),
    );
  for (const r of matches.slice(0, count)) {
    const detail = node("details"),
      head = node("summary"),
      copy = node("div");
    copy.append(
      node("strong", r.text),
      node(
        "small",
        r.platform + "  ·  " + r.method + "  ·  " + r.timestamp + " UTC",
      ),
    );
    head.append(
      copy,
      node("span", r.sentiment, "badge " + r.sentiment),
      node("b", r.polarity.toFixed(2)),
    );
    const remove = node("button", "Remove review", "remove");
    remove.onclick = async () => {
      if (confirm("Remove this review?"))
        try {
          await api("/api/history/" + r.id, { method: "DELETE" });
          await load();
        } catch (e) {
          message(e.message);
        }
    };
    detail.append(
      head,
      node("p", r.text),
      node(
        "small",
        Object.entries(r.components)
          .map(([k, v]) => k + " " + v.toFixed(3))
          .join("  /  "),
      ),
      remove,
    );
    $("list").append(detail);
  }
  if (page === "dashboard") {
    summary(matches, "Sentiment distribution");
    const days = Array.from({ length: 7 }, (_, i) =>
      new Date(Date.now() - (6 - i) * 86400000).toISOString().slice(0, 10),
    );
    const totals = days.map(
      (d) => matches.filter((r) => r.timestamp.startsWith(d)).length,
    );
    $("days").replaceChildren();
    days.forEach((date, i) => {
      const item = node("div"),
        bar = node("div", "", "column");
      bar.style.height = 2 + (100 * totals[i]) / Math.max(1, ...totals) + "px";
      item.append(node("b", totals[i]), bar, node("small", date.slice(5)));
      $("days").append(item);
    });
  }
}
async function load(latest) {
  rows = (await api("/api/history")).history;
  summary(latest || rows, latest ? "Latest analysis" : "Workspace overview");
  render();
}
$("analyzer").onsubmit = async (e) => {
  e.preventDefault();
  message();
  $("submit").disabled = true;
  $("submit").textContent = "Analyzing…";
  try {
    const method = $("method").value;
    let path = "/api/analyze",
      body = { method, text: $("copy").value },
      options = { method: "POST" };
    if (mode === "batch") {
      path += "/batch";
      body = { method, texts: lines() };
    }
    if (mode === "link") {
      path = "/api/scrape";
      body = { method, url: $("url").value };
    }
    if (mode === "csv") {
      path = "/api/import";
      const data = new FormData();
      if ($("file").files[0]) data.append("file", $("file").files[0]);
      data.append("method", method);
      options.body = data;
    } else {
      options.headers = { "Content-Type": "application/json" };
      options.body = JSON.stringify(body);
    }
    const data = await api(path, options);
    $("filter").value = "";
    $("search").value = "";
    await load(data.results || [data]);
    if (innerWidth < 800) $("summary").scrollIntoView({ block: "center" });
  } catch (e) {
    message(e.message);
  } finally {
    $("submit").disabled = false;
    $("submit").textContent = "Analyze";
  }
};
$("clear").onclick = async () => {
  if (confirm("Clear all reviews in this browser workspace?"))
    try {
      await api("/history/clear", { method: "POST" });
      await load();
    } catch (e) {
      message(e.message);
    }
};
$("sample").onclick = () => {
  $("copy").value =
    mode === "batch"
      ? "Excellent service! I love the new design.\nThe parcel arrived on Tuesday.\nTerrible experience. My order was broken."
      : "The setup took a few minutes, but the support team was excellent. I love the new dashboard!";
  update();
};
$("copy").oninput = update;
$("more").onclick = () => {
  count += 20;
  render();
};
$("filter").onchange = $("search").oninput = () => {
  count = 10;
  render();
};
$("clear").hidden = page !== "history";
$("all").hidden = page === "history";
$("analyzer").hidden = !home;
$("workspace").hidden = page === "history";
$("trends").hidden = page !== "dashboard";
if (!home) {
  $("title").textContent =
    page === "history" ? "Review history" : "Workspace insights";
  $("records-title").textContent = "Reviews";
}
if (page === "dashboard") $("workspace").append($("trends"));
document
  .querySelectorAll("[data-page]")
  .forEach((a) =>
    a.classList.toggle("active", a.dataset.page === (home ? "home" : page)),
  );
document
  .querySelectorAll("[data-mode]")
  .forEach((b) => (b.onclick = () => setMode(b.dataset.mode)));
setMode(page === "scrape" ? "link" : "text");
load().catch((e) => message(e.message));
