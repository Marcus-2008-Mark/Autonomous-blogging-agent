const byId = (id) => document.getElementById(id);
let displayTimeZone;

function formatTime(value, options = {}) {
  if (!value) return "—";
  return new Intl.DateTimeFormat(undefined, {
    timeZone: displayTimeZone,
    ...options,
  }).format(new Date(value));
}

function statusLabel(status) {
  return status.replaceAll("_", " ");
}

function renderSchedule(slots) {
  const list = byId("schedule-list");
  list.replaceChildren();
  for (const [index, slot] of slots.entries()) {
    const row = document.createElement("div");
    row.className = "schedule-item";
    const marker = document.createElement("span");
    marker.className = `timeline-marker ${slot.status}`;
    marker.textContent = String(index + 1).padStart(2, "0");
    const detail = document.createElement("div");
    detail.className = "schedule-detail";
    const time = document.createElement("strong");
    time.textContent = slot.time;
    const topic = document.createElement("small");
    topic.textContent = slot.topic || (slot.status === "scheduled" ? "Queued for publishing" : "No article recorded");
    detail.append(time, topic);
    const badge = document.createElement("span");
    badge.className = `status-badge ${slot.status}`;
    badge.textContent = statusLabel(slot.status);
    row.append(marker, detail, badge);
    list.append(row);
  }
}

function renderActivity(runs) {
  const body = byId("activity-rows");
  body.replaceChildren();
  if (!runs.length) {
    const row = document.createElement("tr");
    const cell = document.createElement("td");
    cell.colSpan = 4;
    cell.className = "empty-cell";
    cell.textContent = "No publishing activity yet. Your first article will appear here.";
    row.append(cell);
    body.append(row);
    return;
  }

  for (const run of runs) {
    const row = document.createElement("tr");
    const article = document.createElement("td");
    article.className = "article-cell";
    const title = document.createElement("strong");
    title.textContent = run.title || run.topic || "Scheduled article";
    const topic = document.createElement("small");
    topic.textContent = run.topic || "Topic not selected";
    article.append(title, topic);
    const scheduled = document.createElement("td");
    scheduled.textContent = formatTime(run.scheduled_for, { dateStyle: "medium", timeStyle: "short" });
    const status = document.createElement("td");
    const badge = document.createElement("span");
    badge.className = `status-badge ${run.status}`;
    badge.textContent = statusLabel(run.status);
    status.append(badge);
    const details = document.createElement("td");
    if (run.post_url) {
      const link = document.createElement("a");
      link.href = run.post_url;
      link.target = "_blank";
      link.rel = "noopener noreferrer";
      link.textContent = "View post ↗";
      details.append(link);
    } else {
      details.textContent = run.message || "—";
    }
    row.append(article, scheduled, status, details);
    body.append(row);
  }
}

function renderAgent(report) {
  byId("agent-success-rate").textContent =
    report.success_rate === null ? "—" : `${report.success_rate}%`;
  byId("agent-run-count").textContent = report.completed_runs;
  byId("agent-failure-count").textContent = report.failed_runs;
  byId("agent-summary").textContent =
    report.completed_runs === 0
      ? "No completed runs in the last 30 days. The agent will build its baseline from verified publishing outcomes."
      : `${report.published_runs} of ${report.completed_runs} completed runs published successfully over the last 30 days.`;

  const recommendations = byId("agent-recommendations");
  recommendations.replaceChildren();
  for (const recommendation of report.recommendations) {
    const card = document.createElement("article");
    card.className = `recommendation-card ${recommendation.priority}`;
    const heading = document.createElement("strong");
    heading.textContent = recommendation.title;
    const detail = document.createElement("p");
    detail.textContent = recommendation.detail;
    const evidence = document.createElement("small");
    evidence.textContent = `Evidence: ${recommendation.evidence}`;
    card.append(heading, detail, evidence);
    recommendations.append(card);
  }

  const patterns = byId("agent-patterns");
  patterns.replaceChildren();
  if (!report.top_failure_patterns.length) {
    const note = document.createElement("p");
    note.className = "pattern-empty";
    note.textContent = report.completed_runs
      ? "No repeated failure pattern identified yet."
      : "Patterns will appear after completed runs are recorded.";
    patterns.append(note);
    return;
  }
  for (const pattern of report.top_failure_patterns) {
    const row = document.createElement("div");
    row.className = "pattern-row";
    const label = document.createElement("span");
    label.textContent = pattern.category;
    const count = document.createElement("strong");
    count.textContent = String(pattern.count);
    row.append(label, count);
    patterns.append(row);
  }
}

function addChatMessage(role, content, actions = []) {
  const history = byId("agent-chat-history");
  if (history.querySelector(".chat-welcome")) history.replaceChildren();
  const message = document.createElement("article");
  message.className = `chat-message ${role}`;
  const label = document.createElement("small");
  label.textContent = role === "user" ? "YOU" : "AUTOBLOG AGENT";
  const text = document.createElement("p");
  text.textContent = content;
  message.append(label, text);
  for (const action of actions) {
    const outcome = document.createElement("small");
    outcome.className = `chat-action ${action.ok ? "success" : "error"}`;
    outcome.textContent = `${action.tool.replaceAll("_", " ")}: ${action.message || action.error || action.status || (action.ok ? "done" : "failed")}`;
    message.append(outcome);
  }
  history.append(message);
  history.scrollTop = history.scrollHeight;
}

async function loadAgentHistory() {
  try {
    const response = await fetch("/api/agent/history", {
      headers: { Accept: "application/json" },
    });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) throw new Error("Could not load agent memory.");
    const data = await response.json();
    if (data.messages.length) {
      byId("agent-chat-history").replaceChildren();
      for (const item of data.messages) addChatMessage(item.role, item.content);
    }
  } catch (error) {
    byId("agent-chat-status").textContent = error.message;
  }
}

async function sendAgentMessage(event) {
  event.preventDefault();
  const input = byId("agent-chat-input");
  const button = byId("agent-chat-send");
  const message = input.value.trim();
  if (!message) return;

  addChatMessage("user", message);
  input.value = "";
  input.disabled = true;
  button.disabled = true;
  byId("agent-chat-status").textContent = "Agent is reviewing your request…";
  try {
    const response = await fetch("/api/agent/chat", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "X-CSRF-Token": document.querySelector('meta[name="agent-csrf-token"]').content,
      },
      body: JSON.stringify({ message }),
    });
    const data = await response.json();
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) throw new Error(data.error || `Agent request failed (${response.status})`);
    addChatMessage("assistant", data.reply, data.actions);
    byId("agent-chat-status").textContent = "Agent actions are limited by server-enforced sports, source, duplicate, schedule, and daily-cap rules.";
    await refreshDashboard();
  } catch (error) {
    addChatMessage("assistant", `I could not complete that request: ${error.message}`);
    byId("agent-chat-status").textContent = "Check your network and Groq API configuration, then try again.";
  } finally {
    input.disabled = false;
    button.disabled = false;
    input.focus();
  }
}

async function refreshDashboard() {
  try {
    const response = await fetch("/api/status", { headers: { Accept: "application/json" } });
    if (response.status === 401) {
      window.location.assign("/login");
      return;
    }
    if (!response.ok) throw new Error(`Dashboard request failed (${response.status})`);
    const data = await response.json();
    displayTimeZone = data.timezone;
    byId("published-today").textContent = data.published_today;
    byId("published-total").textContent = data.published_total;
    byId("daily-target").textContent = `/ ${data.daily_target} target (max 3)`;
    byId("daily-progress").style.width = `${Math.min(100, data.published_today / Math.max(data.daily_target, 1) * 100)}%`;
    byId("timezone").textContent = data.timezone;
    byId("scheduler-health").textContent = data.scheduler_running ? "ACTIVE" : "OFFLINE";
    byId("scheduler-health-dot").classList.toggle("offline", !data.scheduler_running);
    byId("system-live-label").textContent = data.scheduler_running
      ? "PUBLISHER ONLINE"
      : "DASHBOARD ONLY";
    byId("system-monitor-state").textContent = data.scheduler_running
      ? "ACTIVE"
      : "PAUSED";
    byId("next-run").textContent = formatTime(data.next_run_at, { hour: "2-digit", minute: "2-digit" });
    byId("next-run-date").textContent = formatTime(data.next_run_at, { weekday: "long", month: "short", day: "numeric" });
    byId("next-run-zone").textContent = `${data.timezone} · automatic`;
    byId("next-run-full").textContent = formatTime(data.next_run_at, { dateStyle: "full", timeStyle: "short" });
    byId("today-label").textContent = formatTime(data.updated_at, { weekday: "long", month: "long", day: "numeric" }).toUpperCase();
    byId("clock").textContent = formatTime(data.updated_at, { hour: "2-digit", minute: "2-digit", second: "2-digit" });
    byId("last-updated").textContent = `Updated ${formatTime(data.updated_at, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}`;
    renderSchedule(data.slots);
    renderActivity(data.runs);
    renderAgent(data.agent_report);
  } catch (error) {
    byId("last-updated").textContent = error.message;
  }
}

refreshDashboard();
loadAgentHistory();
byId("agent-chat-form").addEventListener("submit", sendAgentMessage);
window.setInterval(refreshDashboard, 15000);
