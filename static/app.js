const STATUS_LABELS = {
  new: "Новая",
  in_progress: "В работе",
  done: "Выполнена",
  cancelled: "Отменена",
};

const PRIORITY_LABELS = {
  low: "Низкий",
  medium: "Средний",
  high: "Высокий",
};

const NEXT_STATUSES = {
  new: ["in_progress", "cancelled"],
  in_progress: ["done", "cancelled"],
  done: [],
  cancelled: [],
};

const $ = (id) => document.getElementById(id);

function showNotice(text, isError = false) {
  const box = $("notice");
  box.textContent = text;
  box.className = isError ? "notice error" : "notice ok";
}

function clearNotice() {
  $("notice").className = "notice hidden";
}

async function api(path, options = {}) {
  const response = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) {
    throw new Error(data.error || `Ошибка HTTP ${response.status}`);
  }
  return data;
}

function escapeHtml(text) {
  const div = document.createElement("div");
  div.textContent = text;
  return div.innerHTML;
}

function fmtDate(iso) {
  return new Date(iso).toLocaleString("ru-RU");
}

function resetForm() {
  $("ticket-id").value = "";
  $("title").value = "";
  $("description").value = "";
  $("priority").value = "medium";
  $("assignee").value = "";
  $("form-title").textContent = "Новая заявка";
  $("submit-btn").textContent = "Создать заявку";
  $("cancel-edit").classList.add("hidden");
}

async function loadMeta() {
  const meta = await api("/api/meta");
  $("app-version").textContent = meta.version;
}

async function loadReport() {
  const report = await api("/api/report");
  $("stat-total").textContent = report.total;
  for (const status of Object.keys(STATUS_LABELS)) {
    $("stat-" + status).textContent = report.by_status[status] ?? 0;
  }
}

function ticketHtml(t) {
  const transitions = NEXT_STATUSES[t.status]
    .map(
      (next) =>
        `<button type="button" class="secondary" data-action="status" data-id="${t.id}" data-status="${next}">→ ${STATUS_LABELS[next]}</button>`
    )
    .join("");
  const assigneeText = t.assignee ? ` · Исполнитель: ${escapeHtml(t.assignee)}` : "";
  return `
    <article class="ticket" id="ticket-${t.id}">
      <div class="ticket-top">
        <div>
          <span class="ticket-title">#${t.id}. ${escapeHtml(t.title)}</span>
          <div class="ticket-meta">Создана ${fmtDate(t.created_at)} · Изменена ${fmtDate(t.updated_at)}${assigneeText}</div>
        </div>
        <div class="pills">
          <span class="pill status-${t.status}">${STATUS_LABELS[t.status]}</span>
          <span class="pill prio-${t.priority}">Приоритет: ${PRIORITY_LABELS[t.priority]}</span>
        </div>
      </div>
      ${t.description ? `<p class="ticket-desc">${escapeHtml(t.description)}</p>` : ""}
      <div class="ticket-controls">
        ${transitions}
        <button type="button" class="secondary" data-action="edit" data-id="${t.id}">Редактировать</button>
        <button type="button" class="secondary" data-action="history" data-id="${t.id}">История</button>
        <button type="button" class="danger" data-action="delete" data-id="${t.id}">Удалить</button>
      </div>
      <div class="history-box hidden" id="history-${t.id}"></div>
    </article>
  `;
}

async function loadTickets() {
  const params = new URLSearchParams();
  for (const [param, id] of [
    ["query", "filter-query"],
    ["status", "filter-status"],
    ["priority", "filter-priority"],
    ["assignee", "filter-assignee"],
  ]) {
    const value = $(id).value.trim();
    if (value) params.set(param, value);
  }
  const suffix = params.toString() ? `?${params}` : "";
  const data = await api("/api/tickets" + suffix);
  const list = $("tickets-list");
  if (!data.tickets.length) {
    list.innerHTML = `<div class="empty">По текущим фильтрам заявок не найдено.</div>`;
    return;
  }
  list.innerHTML = data.tickets.map(ticketHtml).join("");
}

async function refreshAll() {
  await Promise.all([loadReport(), loadTickets()]);
}

$("ticket-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  clearNotice();
  const id = $("ticket-id").value;
  const payload = {
    title: $("title").value,
    description: $("description").value,
    priority: $("priority").value,
    assignee: $("assignee").value,
  };
  try {
    if (id) {
      await api(`/api/tickets/${id}`, { method: "PATCH", body: JSON.stringify(payload) });
      showNotice(`Заявка #${id} обновлена`);
    } else {
      const created = await api("/api/tickets", { method: "POST", body: JSON.stringify(payload) });
      showNotice(`Заявка #${created.ticket.id} создана`);
    }
    resetForm();
    await refreshAll();
  } catch (err) {
    showNotice(err.message, true);
  }
});

$("cancel-edit").addEventListener("click", () => {
  resetForm();
  clearNotice();
});

$("tickets-list").addEventListener("click", async (event) => {
  const btn = event.target.closest("button[data-action]");
  if (!btn) return;
  clearNotice();
  const id = btn.dataset.id;
  const action = btn.dataset.action;
  try {
    if (action === "status") {
      await api(`/api/tickets/${id}/status`, {
        method: "PATCH",
        body: JSON.stringify({ status: btn.dataset.status }),
      });
      showNotice(`Статус заявки #${id} обновлён`);
      await refreshAll();
    } else if (action === "edit") {
      const { ticket } = await api(`/api/tickets/${id}`);
      $("ticket-id").value = ticket.id;
      $("title").value = ticket.title;
      $("description").value = ticket.description;
      $("priority").value = ticket.priority;
      $("assignee").value = ticket.assignee || "";
      $("form-title").textContent = `Редактирование заявки #${ticket.id}`;
      $("submit-btn").textContent = "Сохранить изменения";
      $("cancel-edit").classList.remove("hidden");
      $("title").focus();
    } else if (action === "history") {
      const box = $(`history-${id}`);
      if (!box.classList.contains("hidden")) {
        box.classList.add("hidden");
        return;
      }
      const { history } = await api(`/api/tickets/${id}/history`);
      box.innerHTML = history.length
        ? history
            .map(
              (item) =>
                `<div>${fmtDate(item.changed_at)}: <b>${STATUS_LABELS[item.previous_status]}</b> → <b>${STATUS_LABELS[item.new_status]}</b></div>`
            )
            .join("")
        : "<div>Переходов статуса ещё не было.</div>";
      box.classList.remove("hidden");
    } else if (action === "delete") {
      if (!confirm(`Удалить заявку #${id} вместе с историей?`)) return;
      await api(`/api/tickets/${id}`, { method: "DELETE" });
      if ($("ticket-id").value === id) resetForm();
      showNotice(`Заявка #${id} удалена`);
      await refreshAll();
    }
  } catch (err) {
    showNotice(err.message, true);
  }
});

for (const id of ["filter-query", "filter-status", "filter-priority", "filter-assignee"]) {
  $(id).addEventListener("input", () => loadTickets().catch((e) => showNotice(e.message, true)));
  $(id).addEventListener("change", () => loadTickets().catch((e) => showNotice(e.message, true)));
}

$("reset-filters").addEventListener("click", () => {
  $("filter-query").value = "";
  $("filter-status").value = "";
  $("filter-priority").value = "";
  $("filter-assignee").value = "";
  loadTickets().catch((e) => showNotice(e.message, true));
});

$("reload-btn").addEventListener("click", () => refreshAll().catch((e) => showNotice(e.message, true)));

(async function init() {
  try {
    await loadMeta();
    await refreshAll();
  } catch (err) {
    showNotice(err.message, true);
  }
})();
