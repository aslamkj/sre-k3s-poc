const state = {
  filter: "all",
  tasks: [],
};

const apiBadge = document.getElementById("api-badge");
const dbBadge = document.getElementById("db-badge");
const podBadge = document.getElementById("pod-badge");
const statTotal = document.getElementById("stat-total");
const statOpen = document.getElementById("stat-open");
const statDone = document.getElementById("stat-done");
const statLatency = document.getElementById("stat-latency");
const taskList = document.getElementById("task-list");
const feedback = document.getElementById("form-feedback");
const versionInfo = document.getElementById("version-info");

function setFeedback(msg, isError = false) {
  feedback.textContent = msg;
  feedback.className = `feedback ${isError ? "err" : "ok"}`;
  if (msg) {
    setTimeout(() => {
      if (feedback.textContent === msg) feedback.textContent = "";
    }, 3500);
  }
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

async function fetchInfo() {
  const start = performance.now();
  try {
    const res = await fetch("/api/info", { cache: "no-store" });
    const elapsed = Math.round(performance.now() - start);
    statLatency.textContent = `${elapsed} ms`;
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    const data = await res.json();
    apiBadge.textContent = "API: healthy";
    apiBadge.className = "badge badge-ok";
    const dbOk = data.database === "connected";
    dbBadge.textContent = `DB: ${data.database}`;
    dbBadge.className = `badge ${dbOk ? "badge-ok" : "badge-err"}`;
    podBadge.textContent = `Pod: ${data.pod}`;
    versionInfo.textContent = `Version: ${data.version} · Env: ${data.environment}`;
  } catch (err) {
    apiBadge.textContent = "API: unreachable";
    apiBadge.className = "badge badge-err";
    dbBadge.textContent = "DB: unknown";
    dbBadge.className = "badge badge-err";
    statLatency.textContent = "ERR";
  }
}

async function fetchTasks() {
  try {
    const query = state.filter === "all" ? "" : `?status=${state.filter}`;
    const [tasksRes, statsRes] = await Promise.all([
      fetch(`/api/tasks${query}`, { cache: "no-store" }),
      fetch("/api/stats", { cache: "no-store" }),
    ]);

    if (!tasksRes.ok) throw new Error(`Tasks HTTP ${tasksRes.status}`);
    const taskData = await tasksRes.json();
    state.tasks = taskData.items || [];
    renderTasks();

    if (statsRes.ok) {
      const stats = await statsRes.json();
      statTotal.textContent = stats.total;
      statOpen.textContent = stats.open;
      statDone.textContent = stats.done;
    }
  } catch (err) {
    taskList.innerHTML = `<p class="empty-state">Unable to load tasks (${escapeHtml(err.message)}). Check API/DB health.</p>`;
  }
}

function renderTasks() {
  if (!state.tasks.length) {
    taskList.innerHTML = '<p class="empty-state">No tasks in this view.</p>';
    return;
  }

  taskList.innerHTML = state.tasks
    .map((task) => {
      const isDone = task.status === "done";
      const nextStatus = isDone ? "open" : "done";
      const toggleLabel = isDone ? "Reopen" : "Complete";
      return `
        <article class="task-item ${isDone ? "done" : ""}">
          <div class="task-main">
            <span class="task-title">${escapeHtml(task.title)}</span>
            <div class="task-meta">
              <span class="pill pill-${escapeHtml(task.priority)}">${escapeHtml(task.priority)}</span>
              <span>Owner: ${escapeHtml(task.owner)}</span>
              <span>#${task.id}</span>
            </div>
          </div>
          <div class="task-actions">
            <button class="btn-ghost" onclick="toggleTask(${task.id}, '${nextStatus}')">${toggleLabel}</button>
            <button class="btn-ghost btn-del" onclick="deleteTask(${task.id})">Delete</button>
          </div>
        </article>
      `;
    })
    .join("");
}

async function toggleTask(id, status) {
  try {
    const res = await fetch(`/api/tasks/${id}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    await fetchTasks();
  } catch (err) {
    setFeedback(`Failed to update task: ${err.message}`, true);
  }
}

async function deleteTask(id) {
  try {
    const res = await fetch(`/api/tasks/${id}`, { method: "DELETE" });
    if (!res.ok && res.status !== 204) throw new Error(`HTTP ${res.status}`);
    setFeedback(`Deleted task #${id}`);
    await fetchTasks();
  } catch (err) {
    setFeedback(`Failed to delete task: ${err.message}`, true);
  }
}

document.getElementById("task-form").addEventListener("submit", async (e) => {
  e.preventDefault();
  const titleEl = document.getElementById("task-title");
  const priorityEl = document.getElementById("task-priority");
  const ownerEl = document.getElementById("task-owner");
  const title = titleEl.value.trim();
  if (!title) return;

  try {
    const res = await fetch("/api/tasks", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title,
        priority: priorityEl.value,
        owner: ownerEl.value.trim() || "sre-team",
      }),
    });
    if (!res.ok) throw new Error(`HTTP ${res.status}`);
    titleEl.value = "";
    setFeedback("Task created");
    await fetchTasks();
  } catch (err) {
    setFeedback(`Failed to create task: ${err.message}`, true);
  }
});

document.querySelectorAll(".filter-btn").forEach((btn) => {
  btn.addEventListener("click", () => {
    document.querySelectorAll(".filter-btn").forEach((b) => b.classList.remove("active"));
    btn.classList.add("active");
    state.filter = btn.dataset.filter;
    fetchTasks();
  });
});

document.getElementById("refresh-btn").addEventListener("click", () => {
  fetchInfo();
  fetchTasks();
});

fetchInfo();
fetchTasks();
setInterval(fetchInfo, 10000);
