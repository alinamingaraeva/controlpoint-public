"use strict";
const root = document.querySelector("#app");
const dialog = document.querySelector("#dialog");
const content = document.querySelector("#dialog-content");
const notice = document.querySelector("#notice");
const roles = {manager: "Руководитель", employee: "Исполнитель", admin: "Администратор"};
const statuses = {new: "Новое", in_progress: "В работе", review: "На проверке", revision: "На доработке", done: "Выполнено", archived: "В архиве"};
const priorities = {low: "Низкий", normal: "Обычный", high: "Высокий"};
const historyLabels = {create: "Поручение создано", edit: "Поручение изменено", start: "Принято в работу", submit: "Результат отправлен", return: "Возвращено на доработку", approve: "Результат принят", archive: "Перенесено в архив"};
const notificationLabels = {...historyLabels, create: "Вам назначено поручение", reassign: "Вам передали поручение", submit: "Результат ждёт проверки"};
const columns = {title: "Поручение", assignee_name: "Исполнитель", due_date: "Срок", priority: "Приоритет", status: "Статус"};
const collator = new Intl.Collator("ru", {numeric: true, sensitivity: "base"});
const priorityOrder = Object.keys(priorities);
const statusOrder = Object.keys(statuses);
const demoAccounts = {"Руководитель": "director", "Анна Иванова": "ivanova", "Илья Петров": "petrov", "Администратор": "admin"};
const state = {user: null, demo: false, page: "assignments", items: [], users: [], today: "",
    notifications: {items: [], unread: []}, unread: new Map(), sort: {field: "due_date", direction: 1},
    filters: {status: "", priority: "", assignee: "", search: ""}};
let loading = false;
let refreshing = false;
let workspaceVersion = 0;
let notifiedDay = "";
let noticeTimer;
let detailVersion = 0;

const escape = (value) => String(value ?? "").replace(/[&<>"']/g, (char) => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[char]));
const displayDate = (date) => date ? new Intl.DateTimeFormat("ru-RU", {dateStyle: "medium", timeZone: "UTC"}).format(new Date(date.slice(0, 10))) : "—";
const displayTime = (date) => new Intl.DateTimeFormat("ru-RU", {dateStyle: "short", timeStyle: "short", timeZone: "Europe/Moscow"}).format(new Date(`${date.replace(" ", "T")}Z`));
const initials = (name) => name.split(/\s+/).slice(0, 2).map((part) => part[0]).join("").toUpperCase();
const overdue = (item) => item.due_date < state.today && !["done", "archived"].includes(item.status);
const pill = (value, labels) => `<span class="pill ${escape(value)}">${escape(labels[value])}</span>`;
const brand = `<div class="brand"><span class="mark" aria-hidden="true">✓</span><div>ControlPoint<small>Управление поручениями</small></div></div>`;
const formError = `<div class="form-error" role="alert" hidden></div>`;
const option = (value, label, selected) => `<option value="${escape(value)}"${String(value) === String(selected) ? " selected" : ""}>${escape(label)}</option>`;
const options = (values, selected) => Object.entries(values).map(([id, label]) => option(id, label, selected)).join("");

async function api(url, method = "GET", data, headers = {}) {
    const response = await fetch(url, {
        method, headers: {...headers, ...(data === undefined ? {} : {"Content-Type": "application/json"})},
        body: data === undefined ? undefined : JSON.stringify(data),
    });
    const body = await response.json().catch(() => ({}));
    if (!response.ok) {
        const error = new Error(typeof body.detail === "string" ? body.detail : "Сервер не смог выполнить запрос.");
        error.status = response.status;
        throw error;
    }
    return body;
}

function safeError(error) {
    return error.status ? error.message : "Не удалось связаться с сервером. Проверьте запуск приложения и повторите попытку.";
}

function toast(message) {
    notice.textContent = message;
    clearTimeout(noticeTimer);
    noticeTimer = setTimeout(() => { notice.textContent = ""; }, 4200);
}

async function submit(form, operation, trigger = form.querySelector('[type="submit"]')) {
    if (form.getAttribute("aria-busy") === "true") return;
    const alert = form.querySelector(".form-error");
    const buttons = Array.from(form.querySelectorAll("button"));
    form.setAttribute("aria-busy", "true");
    if (alert) alert.hidden = true;
    const original = trigger?.textContent;
    buttons.forEach((button) => { button.disabled = true; });
    if (trigger) trigger.textContent = "Подождите…";
    try {
        await operation();
    } catch (error) {
        if (alert) {
            alert.textContent = safeError(error);
            alert.hidden = false;
        } else {
            toast(safeError(error));
        }
    } finally {
        form.removeAttribute("aria-busy");
        buttons.forEach((button) => { button.disabled = false; });
        if (trigger) trigger.textContent = original;
    }
}

function showLogin() {
    state.user = null;
    root.innerHTML = `<div class="login">
        <aside class="login-story">${brand}<div><h1>Поручения руководителя</h1>
        <p>Назначайте исполнителей, следите за сроками и принимайте результаты в одном месте.</p></div>
        <small>Учебный проект · Музей-заповедник</small></aside>
        <main class="login-form"><h2>Вход в систему</h2><p class="subtle">Введите данные своей учётной записи.</p>
        <form id="login">${formError}
            <label>Email<input name="email" type="email" autocomplete="username" placeholder="name@example.com" maxlength="254" required></label>
            <label>Пароль<input name="password" type="password" autocomplete="current-password" minlength="8" maxlength="128" required></label>
            <button type="submit" class="primary">Войти</button>
        </form>
        ${state.demo ? `<details class="demo-accounts" open><summary>Демонстрационные аккаунты</summary>
            <p class="subtle">Выберите аккаунт и введите локальный пароль из файла .env.</p>
            <div class="actions">${Object.entries(demoAccounts).map(([name, login]) => `<button class="secondary" type="button" data-demo="${login}">${name}</button>`).join("")}</div></details>` : ""}
        </main></div>`;
    const form = root.querySelector("#login");
    for (const button of root.querySelectorAll("[data-demo]")) button.onclick = () => {
        form.elements.email.value = `${button.dataset.demo}@demo.local`;
        form.elements.password.focus();
    };
    form.onsubmit = (event) => {
        event.preventDefault();
        submit(form, async () => {
            state.user = await api("/api/login", "POST", Object.fromEntries(new FormData(form)));
            defaultPage();
            await loadWorkspace();
        });
    };
}

function defaultPage() {
    state.page = state.user.role === "admin" ? "users" : "assignments";
    state.filters = {status: "", priority: "", assignee: "", search: ""};
    state.sort = {field: "due_date", direction: 1};
    state.notifications = {items: [], unread: []};
    state.unread = new Map();
    state.today = "";
}

function shell() {
    const user = state.user;
    const manager = user.role === "manager";
    const admin = user.role === "admin";
    const pages = admin ? [["users", "♙", "Пользователи"]] : [
        ["assignments", "▦", manager ? "Все поручения" : "Мои поручения"],
        ["archive", "▤", "Архив"],
    ];
    root.innerHTML = `<div class="shell">
        <aside class="sidebar">${brand}<nav aria-label="Разделы">
            ${pages.map(([id, icon, name]) => `<button class="nav-item" data-page="${id}"${state.page === id ? ' aria-current="page"' : ""}><span class="nav-icon" aria-hidden="true">${icon}</span>${name}</button>`).join("")}
        </nav><div class="profile"><span class="avatar" aria-hidden="true">${escape(initials(user.name))}</span>
            <div><strong>${escape(user.name)}</strong><small>${roles[user.role]}</small></div>
            <button class="nav-item" id="logout">Выйти</button>
        </div></aside>
        <main class="workspace"><div class="topline"><span class="subtle">Рабочее пространство</span>
            <div class="topline-actions"><span class="subtle" id="workspace-date"></span>
                ${admin ? "" : '<button type="button" class="secondary inbox-toggle" id="inbox-toggle" aria-label="Уведомления">Уведомления <span class="inbox-count" hidden></span></button>'}</div>
        </div><div id="workspace-view"></div></main></div>`;
    for (const button of root.querySelectorAll("[data-page]")) button.onclick = () => {
        if (state.page === button.dataset.page) return;
        state.page = button.dataset.page;
        state.filters = {status: "", priority: "", assignee: "", search: ""};
        loadWorkspace();
    };
    root.querySelector("#inbox-toggle")?.addEventListener("click", () => showInbox());
    updateTopline();
    root.querySelector("#logout").onclick = async (event) => {
        const button = event.currentTarget;
        button.disabled = true;
        try {
            await api("/api/logout", "POST");
            showLogin();
        } catch (error) {
            if (error.status === 401) showLogin();
            else toast(safeError(error));
            button.disabled = false;
        }
    };
}

async function loadWorkspace() {
    if (loading) return;
    loading = true;
    workspaceVersion++;
    const user = state.user;
    shell();
    root.querySelector("#workspace-view").innerHTML = `<p class="empty" role="status">Загружаем данные…</p>`;
    for (const button of root.querySelectorAll("[data-page]")) button.disabled = true;
    try {
        if (user.role === "admin") {
            const users = await api("/api/users");
            if (state.user !== user) return;
            state.users = users;
        }
        else {
            const requests = [api("/api/assignments"), api("/api/notifications")];
            if (user.role === "manager") requests.push(api("/api/users"));
            const [listing, notifications, users = []] = await Promise.all(requests);
            if (state.user !== user) return;
            applyUpdates(listing, notifications);
            state.users = users;
        }
        if (!state.user) return;
        shell();
        renderWorkspace();
        remindToday();
    } catch (error) {
        if (!state.user) return;
        if (error.status === 401) {
            if (dialog.open) dialog.close();
            showLogin();
        } else {
            const view = root.querySelector("#workspace-view");
            view.innerHTML = `<div class="empty"><p role="alert">${escape(safeError(error))}</p><button class="link-button" id="retry">Повторить</button></div>`;
            view.querySelector("#retry").onclick = loadWorkspace;
        }
    } finally {
        loading = false;
        for (const button of root.querySelectorAll("[data-page]")) button.disabled = false;
    }
}

function renderWorkspace() {
    const view = root.querySelector("#workspace-view");
    const manager = state.user.role === "manager";
    if (state.page === "users") {
        view.innerHTML = `<div class="heading"><div><h1>Пользователи</h1><p class="subtle">Учётные записи и права доступа</p></div>
            <button class="primary" id="add-user">＋ Добавить пользователя</button></div>
            <section class="panel table-wrap"><table aria-label="Пользователи"><thead><tr><th>Имя</th><th>Email</th><th>Роль</th><th>Действие</th></tr></thead>
            <tbody>${state.users.map((user) => `<tr><td>${escape(user.name)}</td><td>${escape(user.email)}</td><td>${pill(user.role, roles)}</td>
            <td><button class="title-link" data-user="${user.id}">Изменить<span hidden> ${escape(user.name)}</span></button></td></tr>`).join("")}</tbody></table></section>`;
        view.querySelector("#add-user").onclick = () => userForm();
        for (const button of view.querySelectorAll("[data-user]")) button.onclick = () => userForm(state.users.find((u) => u.id === Number(button.dataset.user)));
        return;
    }
    const archive = state.page === "archive";
    const heading = archive ? "Архив поручений" : manager ? "Панель руководителя" : "Мои поручения";
    const subtitle = archive ? "История архивных поручений" : "Статусы, сроки и результаты поручений";
    view.innerHTML = `<div class="heading"><div><h1>${heading}</h1><p class="subtle">${subtitle}</p></div>
        ${manager && !archive ? '<button class="primary" id="create-assignment">＋ Новое поручение</button>' : ""}</div>
        ${archive ? "" : '<div id="workspace-summary"></div>'}
        <section class="panel" aria-label="Реестр поручений"><div class="panel-heading"><h2>Поручения</h2><span class="subtle" id="count" aria-live="polite"></span></div>
        <div class="filters">
            <input id="search" type="search" aria-label="Поиск поручений" placeholder="Поиск по названию или исполнителю" value="${escape(state.filters.search)}">
            ${archive ? "" : `<select id="status" aria-label="Статус">${option("", "Все статусы", state.filters.status)}${options({new: statuses.new, in_progress: statuses.in_progress, review: statuses.review, revision: statuses.revision, done: statuses.done, overdue: "Просрочено"}, state.filters.status)}</select>`}
            <select id="priority" aria-label="Приоритет">${option("", "Приоритеты", state.filters.priority)}${options(priorities, state.filters.priority)}</select>
            ${manager ? `<select id="assignee" aria-label="Исполнитель">${option("", "Исполнители", state.filters.assignee)}${state.users.map((u) => option(u.id, u.name, state.filters.assignee)).join("")}</select>` : ""}
        </div><div id="results"></div></section>`;
    view.querySelector("#create-assignment")?.addEventListener("click", () => assignmentForm());
    for (const key of ["search", "status", "priority", "assignee"]) {
        view.querySelector(`#${key}`)?.addEventListener("input", (event) => {
            state.filters[key] = event.target.value;
            renderRows();
        });
    }
    renderSummary();
    renderRows();
}

function renderSummary() {
    const summary = root.querySelector("#workspace-summary");
    if (!summary) return;
    const active = state.items.filter((item) => item.status !== "archived");
    summary.innerHTML = state.user.role === "manager" ? statistics(active) : dailyBrief(active);
    for (const button of summary.querySelectorAll("[data-stat]")) button.onclick = () => {
        state.filters.status = button.dataset.stat;
        root.querySelector("#status").value = state.filters.status;
        renderRows();
    };
    bindAssignmentLinks(summary);
}

function statistics(items) {
    const count = (status) => items.filter((item) => item.status === status).length;
    const cards = [["", "Всего поручений", items.length], ["in_progress", "В работе", count("in_progress")],
        ["review", "На проверке", count("review")], ["overdue", "Просрочено", items.filter(overdue).length]];
    const groups = Object.entries(statuses).filter(([id]) => id !== "archived").map(([id, name]) => [id, name, count(id)]);
    return `<section class="stats" aria-label="Показатели">${cards.map(([id, name, value]) => `<button class="stat" data-stat="${id}" aria-pressed="false"><span class="stat-label"><span class="dot ${id}"></span>${name}</span><strong>${value}</strong></button>`).join("")}</section>
        <section class="panel distribution"><h2>Распределение по статусам</h2><div class="bar" aria-hidden="true">${groups.filter(([, , n]) => n).map(([id, , n]) => `<span class="${id}" style="flex:${n}"></span>`).join("")}</div>
        <div class="legend">${groups.map(([, name, n]) => `<span>${name} · ${n}</span>`).join("")}</div></section>`;
}

function renderRows() {
    const {status, priority, assignee, search} = state.filters;
    const query = search.trim().toLocaleLowerCase("ru");
    const archive = state.page === "archive";
    const items = state.items.filter((item) => (item.status === "archived") === archive
        && (!status || (status === "overdue" ? overdue(item) : item.status === status))
        && (!priority || item.priority === priority)
        && (!assignee || String(item.assignee_id) === assignee)
        && (!query || `${item.title} ${item.assignee_name} ${item.id}`.toLocaleLowerCase("ru").includes(query)));
    const {field, direction} = state.sort;
    items.sort((a, b) => {
        const order = field === "priority" ? priorityOrder : field === "status" ? statusOrder : null;
        const comparison = order ? order.indexOf(a[field]) - order.indexOf(b[field]) : collator.compare(a[field], b[field]);
        return direction * comparison || a.id - b.id;
    });
    root.querySelector("#count").textContent = `Найдено: ${items.length}`;
    for (const card of root.querySelectorAll("[data-stat]")) card.setAttribute("aria-pressed", String(card.dataset.stat === status));
    const results = root.querySelector("#results");
    const scrollLeft = results.querySelector(".table-wrap")?.scrollLeft ?? 0;
    const focused = document.activeElement?.dataset ?? {};
    const focusTarget = results.contains(document.activeElement) && (focused.sort !== undefined ? ["sort", focused.sort] :
        focused.open !== undefined ? ["open", focused.open] : null);
    const headers = Object.entries(columns).map(([key, label]) => {
        const selected = key === field;
        const indicator = selected ? (direction === 1 ? "↑" : "↓") : "↕";
        const next = selected && direction === 1 ? "по убыванию" : "по возрастанию";
        return `<th scope="col"${selected ? ` aria-sort="${direction === 1 ? "ascending" : "descending"}"` : ""}>
            <button type="button" class="sort-button" data-sort="${key}" aria-label="${label}, сортировать ${next}">${label}<span aria-hidden="true">${indicator}</span></button></th>`;
    }).join("");
    results.innerHTML = items.length ? `<div class="table-wrap"><table aria-label="Поручения"><thead><tr>${headers}</tr></thead>
        <tbody>${items.map((item) => {
        const unread = state.unread.get(item.id);
        const label = unread && state.user.role === "employee" ? {create: "Новое поручение", reassign: "Вам передано", return: "На доработку"}[unread.event] : null;
        return `<tr${unread ? ' class="unread-row"' : ""}><td><span class="task-id">№ ${item.id}</span><button class="title-link" data-open="${item.id}">${escape(item.title)}</button>
        ${unread ? `<span class="pill unread-pill">${label || (state.user.role === "manager" && unread.event === "submit" ? "Ждёт проверки" : "Есть обновления")}</span>` : ""}</td>
        <td><span class="assignee"><span class="avatar" aria-hidden="true">${escape(initials(item.assignee_name))}</span>${escape(item.assignee_name)}</span></td>
        <td class="date">${displayDate(item.due_date)}${overdue(item) ? '<br><span class="pill overdue">Просрочено</span>' : ""}</td>
        <td>${pill(item.priority, priorities)}</td><td>${pill(item.status, statuses)}</td></tr>`;
    }).join("")}</tbody></table></div>` :
        `<p class="empty">${archive ? "Архивных поручений по этим условиям нет." : "Поручения по этим условиям не найдены."}</p>`;
    bindAssignmentLinks(results);
    for (const button of results.querySelectorAll("[data-sort]")) button.onclick = () => {
        state.sort = {field: button.dataset.sort, direction: field === button.dataset.sort ? -direction : 1};
        renderRows();
    };
    const table = results.querySelector(".table-wrap");
    if (table) table.scrollLeft = scrollLeft;
    if (focusTarget) results.querySelector(`[data-${focusTarget[0]}="${focusTarget[1]}"]`)?.focus({preventScroll: true});
}

function bindAssignmentLinks(container) {
    for (const button of container.querySelectorAll("[data-open]")) {
        button.onclick = () => openDetail(Number(button.dataset.open));
    }
}

function dailyBrief(active) {
    const groups = [
        ["revision", "На доработку", active.filter((item) => item.status === "revision")],
        ["new", "Новые", active.filter((item) => item.status === "new")],
        ["in_progress", "В работе", active.filter((item) => item.status === "in_progress")],
    ];
    const actionable = groups.flatMap(([, , items]) => items);
    const due = actionable.filter((item) => item.due_date <= state.today).length;
    return `<section class="panel daily" aria-labelledby="daily-title">
        <div class="daily-heading"><div><h2 id="daily-title">Дела на день</h2><p class="subtle">${displayDate(state.today)}</p></div>
            ${due ? `<span class="pill overdue">Сегодня или просрочено: ${due}</span>` : ""}</div>
        ${actionable.length ? `<div class="daily-groups">${groups.map(([status, title, items]) => `<div class="daily-group ${status}">
                <h3>${title} <span>${items.length}</span></h3>
                ${items.length ? `<ul>${items.map((item) => `<li><button class="title-link" data-open="${item.id}">${escape(item.title)}</button>
                    <span class="subtle">${overdue(item) ? "Просрочено · " : item.due_date === state.today ? "Сегодня · " : ""}${displayDate(item.due_date)}</span></li>`).join("")}</ul>`
                    : '<p class="subtle">Нет поручений</p>'}</div>`).join("")}</div>`
            : '<p class="subtle daily-empty">Новых поручений и задач в работе или на доработке пока нет.</p>'}
        </section>`;
}

function remindToday() {
    if (state.user.role !== "employee" || !state.today || state.page !== "assignments") return;
    const key = `controlpoint:daily:${state.user.id}`;
    const stamp = `${key}:${state.today}`;
    if (notifiedDay === stamp) return;
    notifiedDay = stamp;
    try {
        if (localStorage.getItem(key) === state.today) return;
        localStorage.setItem(key, state.today);
    } catch { /* The daily panel remains available when storage is disabled. */ }
    if (state.items.some((item) => ["new", "in_progress", "revision"].includes(item.status))) {
        toast("Дела на день готовы. Сводка в разделе «Мои поручения».");
    }
}

function updateTopline() {
    const date = root.querySelector("#workspace-date");
    if (date) date.textContent = [state.demo ? "Демонстрационные данные" : "", state.today ? displayDate(state.today) : ""].filter(Boolean).join(" · ");
    const button = root.querySelector("#inbox-toggle");
    if (!button) return;
    const count = state.notifications.unread.reduce((total, entry) => total + entry.count, 0);
    const badge = button.querySelector(".inbox-count");
    badge.hidden = count === 0;
    badge.textContent = count > 99 ? "99+" : String(count);
    button.setAttribute("aria-label", count ? `Уведомления, непрочитанных: ${count}` : "Уведомления");
}

function applyUpdates(listing, notifications) {
    const itemsChanged = state.today !== listing.today || JSON.stringify(state.items) !== JSON.stringify(listing.items);
    const inboxChanged = JSON.stringify(state.notifications) !== JSON.stringify(notifications);
    state.today = listing.today;
    state.items = listing.items;
    state.notifications = notifications;
    state.unread = new Map(notifications.unread.map((entry) => [entry.assignment_id, entry]));
    updateTopline();
    if (itemsChanged) renderSummary();
    if ((itemsChanged || inboxChanged) && root.querySelector("#results")) renderRows();
    if (inboxChanged && dialog.open && content.querySelector("#inbox-list")) renderInbox();
}

function showInbox() {
    ++detailVersion;
    showDialog("Уведомления", '<div id="inbox-list"></div>');
    renderInbox();
    refreshWorkspace();
}

function renderInbox() {
    const list = content.querySelector("#inbox-list");
    const entries = state.notifications.items;
    const focusedId = document.activeElement?.dataset.notification;
    list.innerHTML = entries.length ? `<ul class="inbox-list">${entries.map((item) =>
        `<li><button type="button" class="inbox-entry${item.read_at ? "" : " unread"}" data-open="${item.assignment_id}" data-notification="${item.id}">
            <span class="inbox-entry-text"><strong>${escape(notificationLabels[item.event])}</strong>
                <span>${escape(item.title)}</span><small>${escape(item.actor_name)} · ${displayTime(item.created_at)}</small></span>
            ${item.read_at ? "" : '<span class="pill unread-pill">Новое</span>'}</button></li>`).join("")}</ul>`
        : '<p class="subtle">Уведомлений пока нет.</p>';
    bindAssignmentLinks(list);
    if (focusedId) list.querySelector(`[data-notification="${focusedId}"]`)?.focus({preventScroll: true});
}

async function refreshWorkspace() {
    const user = state.user;
    if (!user || user.role === "admin" || loading || refreshing) return;
    const version = workspaceVersion;
    refreshing = true;
    try {
        const [listing, notifications] = await Promise.all([api("/api/assignments"), api("/api/notifications")]);
        if (state.user !== user || workspaceVersion !== version) return;
        const previous = state.notifications.items[0]?.id ?? 0;
        const arrived = notifications.items.find((item) => item.id > previous && !item.read_at);
        applyUpdates(listing, notifications);
        remindToday();
        if (arrived && !dialog.open) toast(notificationLabels[arrived.event] + " · " + arrived.title);
    } catch {
        // A temporary connection failure leaves the workspace and drafts available.
    } finally {
        refreshing = false;
    }
}

function showDialog(title, body) {
    content.innerHTML = `<div class="dialog-head"><h2 id="dialog-title">${escape(title)}</h2><button class="icon" id="close-dialog" aria-label="Закрыть">×</button></div><div class="dialog-body">${body}</div>`;
    if (!dialog.open) dialog.showModal();
    content.querySelector("#close-dialog").onclick = () => dialog.close();
}

function assignmentForm(item) {
    showDialog(item ? "Редактирование поручения" : "Новое поручение", `<form>${formError}
        <label>Название<input name="title" maxlength="160" value="${escape(item?.title)}" required></label>
        <label>Описание<textarea name="description" maxlength="4000" required>${escape(item?.description)}</textarea></label>
        <label>Исполнитель<select name="assignee_id" required>${option("", "Выберите сотрудника", item?.assignee_id ?? "")}
        ${state.users.map((user) => option(user.id, user.name, item?.assignee_id)).join("")}</select></label>
        <div class="field-row"><label>Срок<input name="due_date" type="date" value="${escape(item?.due_date ?? state.today)}" required></label>
        <label>Приоритет<select name="priority">${options(priorities, item?.priority ?? "normal")}</select></label></div>
        <div class="actions"><button type="submit" class="primary">${item ? "Сохранить" : "Создать поручение"}</button><button type="button" class="secondary" id="cancel">Отмена</button></div></form>`);
    const form = content.querySelector("form");
    content.querySelector("#cancel").onclick = item ? () => openDetail(item.id) : () => dialog.close();
    form.onsubmit = (event) => {
        event.preventDefault();
        submit(form, async () => {
            const payload = Object.fromEntries(new FormData(form));
            payload.assignee_id = Number(payload.assignee_id);
            const result = await api(item ? `/api/assignments/${item.id}` : "/api/assignments", item ? "PUT" : "POST", payload);
            await loadWorkspace();
            if (dialog.open) await openDetail(result.id);
            toast(item ? "Изменения сохранены." : "Поручение создано.");
        });
    };
}

function userForm(user) {
    showDialog(user ? "Редактирование пользователя" : "Новый пользователь", `<form>${formError}
        <label>Имя<input name="name" maxlength="100" value="${escape(user?.name)}" required></label>
        ${user ? `<p class="subtle">${escape(user.email)}</p>` : '<label>Email<input name="email" type="email" maxlength="254" required></label><label>Пароль<input name="password" type="password" autocomplete="new-password" minlength="8" maxlength="128" required></label>'}
        <label>Роль<select name="role">${options(roles, user?.role ?? "employee")}</select></label>
        <div class="actions"><button type="submit" class="primary">Сохранить</button></div></form>`);
    const form = content.querySelector("form");
    form.onsubmit = (event) => {
        event.preventDefault();
        submit(form, async () => {
            await api(user ? `/api/users/${user.id}` : "/api/users", user ? "PUT" : "POST", Object.fromEntries(new FormData(form)));
            if (dialog.open) dialog.close();
            await loadWorkspace();
            toast("Пользователь сохранён.");
        });
    };
}

async function openDetail(id) {
    const version = ++detailVersion;
    const user = state.user;
    const seenThrough = state.unread.get(id)?.latest_id;
    showDialog(`Поручение № ${id}`, '<p role="status">Загружаем карточку…</p>');
    try {
        const item = await api(`/api/assignments/${id}`);
        if (!dialog.open || detailVersion !== version) return;
        renderDetail(item);
        if (seenThrough) {
            try {
                await api(`/api/assignments/${id}/notifications/read`, "PUT", {through_id: seenThrough});
                if (state.user === user) {
                    workspaceVersion++;
                    const notifications = await api("/api/notifications");
                    if (state.user === user) applyUpdates({items: state.items, today: state.today}, notifications);
                }
            } catch {
                // Refresh will reconcile the unread marker once the connection is back.
            }
        }
    } catch (error) {
        if (!dialog.open || detailVersion !== version) return;
        showDialog(`Поручение № ${id}`, `<p class="form-error" role="alert">${escape(safeError(error))}</p><button class="link-button" id="retry-detail">Повторить</button>`);
        content.querySelector("#retry-detail").onclick = () => openDetail(id);
    }
}

function detailActions(item) {
    const status = item.status;
    if (state.user.role === "employee") {
        if (status === "new") return [["start", "Взять в работу", "primary"]];
        if (["in_progress", "revision"].includes(status)) return [["submit", "Отправить результат", "primary"]];
        return [];
    }
    if (status === "archived") return [];
    const actions = status === "review" ? [["approve", "Принять результат", "primary"], ["return", "Вернуть на доработку", "secondary"]] : [];
    if (status !== "done") actions.push(["edit", "Редактировать", "secondary"]);
    actions.push(["archive", "Архивировать", "secondary"]);
    if (status === "review" && state.demo) actions.push(["failure", "Показать откат транзакции", "link-button"]);
    return actions;
}

function renderDetail(item) {
    const actions = detailActions(item);
    showDialog(item.title, `<div class="actions"><span class="subtle">№ ${item.id}</span>${pill(item.status, statuses)}${pill(item.priority, priorities)}
        ${overdue(item) ? '<span class="pill overdue">Просрочено</span>' : ""}</div>
        <div class="meta"><div><span>Исполнитель</span>${escape(item.assignee_name)}</div><div><span>Срок</span>${displayDate(item.due_date)}</div>
        <div><span>Постановщик</span>${escape(item.creator_name)}</div><div><span>Создано</span>${displayTime(item.created_at)}</div></div>
        <p class="description">${escape(item.description)}</p>
        ${actions.length ? `<form class="detail-section">${formError}<div class="actions">${actions.map(([key, title, style]) => `<button class="${style}" type="button" data-action="${key}">${title}</button>`).join("")}</div></form>` : ""}
        <section class="detail-section"><h3>Результаты выполнения</h3>${item.results.length ? item.results.map((entry) => `<div class="entry"><p class="subtle">${escape(entry.author_name)} · ${displayTime(entry.created_at)}</p><p class="description">${escape(entry.body)}</p></div>`).join("") : '<p class="subtle">Результаты пока не отправлены.</p>'}</section>
        <section class="detail-section"><h3>История изменений</h3>${item.history.map((entry) => `<div class="entry"><strong>${historyLabels[entry.action]}</strong><p class="subtle">${escape(entry.author_name)} · ${displayTime(entry.created_at)}</p>${entry.note ? `<p class="description">${escape(entry.note)}</p>` : ""}</div>`).join("")}</section>`);
    const form = content.querySelector("form");
    for (const button of content.querySelectorAll("[data-action]")) button.onclick = () => {
        const action = button.dataset.action;
        if (action === "edit") assignmentForm(item);
        else if (["return", "submit", "archive"].includes(action)) actionForm(item, action);
        else submit(form, () => performAction(item, action), button);
    };
}

function actionForm(item, action) {
    const titles = {return: "Возврат на доработку", submit: "Результат выполнения", archive: "Архивирование поручения"};
    showDialog(titles[action], `<form>${formError}${action === "archive" ? `<p class="description">Поручение «${escape(item.title)}» будет доступно в архиве.</p>` :
        `<label>${action === "return" ? "Замечание руководителя" : "Текст результата"}<textarea name="note" maxlength="4000" required></textarea></label>`}
        <div class="actions"><button class="${action === "archive" ? "danger" : "primary"}" type="submit">${action === "archive" ? "Архивировать" : "Отправить"}</button>
        <button class="secondary" id="cancel" type="button">Отмена</button></div></form>`);
    const form = content.querySelector("form");
    content.querySelector("#cancel").onclick = () => openDetail(item.id);
    form.onsubmit = (event) => {
        event.preventDefault();
        submit(form, () => performAction(item, action, form.elements.note?.value ?? ""));
    };
}

async function performAction(item, action, note = "") {
    const demo = action === "failure";
    await api(`/api/assignments/${item.id}/actions/${demo ? "approve" : action}`, "POST", {note},
        demo ? {"X-ControlPoint-Demo-Failure": "1"} : {});
    await loadWorkspace();
    if (dialog.open) await openDetail(item.id);
    toast(historyLabels[action] ?? "Поручение обновлено.");
}

async function start() {
    try {
        state.demo = (await api("/api/config")).demo;
        state.user = await api("/api/me");
        defaultPage();
        await loadWorkspace();
    } catch (error) {
        if (error.status === 401) {
            showLogin();
        } else {
            root.innerHTML = `<div class="empty"><p role="alert">${escape(safeError(error))}</p><button class="link-button" id="restart">Повторить</button></div>`;
            root.querySelector("#restart").onclick = start;
        }
    }
}

start();
setInterval(() => { if (!document.hidden) refreshWorkspace(); }, 12000);
document.addEventListener("visibilitychange", () => { if (!document.hidden) refreshWorkspace(); });
