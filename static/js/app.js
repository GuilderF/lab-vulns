(() => {
  const $ = (s, el = document) => el.querySelector(s);
  const logEl = $("#log"), tasksEl = $("#tasks"), filterEl = $("#log-filter");
  const tasks = new Map();
  let selectedTaskId = null;
  const STATES = ["idle", "running", "done", "error"];

  const esc = (t) => String(t ?? "").replace(/[&<>"']/g, (c) =>
    ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const time = (ts) => new Date(ts * 1000).toLocaleTimeString("pt-BR");

  // ---------- tema ----------
  const setTheme = (t) => {
    document.documentElement.dataset.bsTheme = t;
    localStorage.setItem("vl-theme", t);
    $("#theme i").className = t === "dark" ? "bi bi-sun" : "bi bi-moon";
  };
  setTheme(localStorage.getItem("vl-theme") || "light");
  $("#theme").onclick = () => setTheme(document.documentElement.dataset.bsTheme === "dark" ? "light" : "dark");

  // ---------- agentes ----------
  function renderAgent(a) {
    const card = $(`#agent-${a.key}`);
    if (!card) return;
    STATES.forEach((s) => card.classList.remove(`is-${s}`));
    card.classList.add(`is-${a.state}`);
    const badge = $(".state", card);
    badge.className = `badge state state-${a.state}`;
    badge.textContent = ({idle:"aguardando",running:"analisando",done:"concluído",error:"erro"})[a.state] || a.state;
    $(".model", card).textContent = a.model;
    $(".provider", card).textContent = a.provider;
    const modelResult = $(".model-result", card);
    if (a.fallback_used) {
      modelResult.textContent = `Fallback da API: ${a.model} → ${a.served_model || "modelo desconhecido"}${a.refused ? " · recusa" : ""}`;
      modelResult.className = "small mt-1 model-result fw-semibold text-warning";
    } else if (a.refused) {
      modelResult.textContent = `Recusa de ${a.served_model || a.model} · sem fallback`;
      modelResult.className = "small mt-1 model-result fw-semibold text-danger";
    } else if (a.key === "reviewer" && a.served_model) {
      modelResult.textContent = `Modelo da resposta: ${a.served_model} · sem fallback`;
      modelResult.className = "small mt-1 model-result fw-semibold text-info";
    } else if (a.served_model && a.served_model !== a.model) {
      modelResult.textContent = `Modelo da resposta: ${a.served_model}`;
      modelResult.className = "small mt-1 model-result fw-semibold text-info";
    } else {
      modelResult.textContent = "";
      modelResult.className = "small mt-1 model-result d-none";
    }
    $(".last-msg", card).textContent = a.last_message || "Aguardando tarefas";
    $(".done-count", card).textContent = a.tasks_done;
    $(".sim-flag", card).classList.toggle("d-none", !a.simulated);
    const fallbackAlert = $("#vl-fallback-alert");
    if (fallbackAlert) {
      const notices = [...document.querySelectorAll(".agent-card .model-result")]
        .filter((el) => !el.classList.contains("d-none") && el.textContent.includes("Fallback"))
        .map((el) => el.textContent);
      fallbackAlert.hidden = notices.length === 0;
      fallbackAlert.textContent = notices.length ? `Fallback detectado: ${notices.join(" · ")}` : "";
    }
  }

  // ---------- log ----------
  function addLog(e) {
    const div = document.createElement("div");
    div.className = `log-entry lvl-${e.level}`;
    div.dataset.task = e.task_id;
    const body = e.level === "output" || e.message.includes("\n")
      ? `<pre>${esc(e.message)}</pre>` : `<span>${esc(e.message)}</span>`;
    div.innerHTML = `<span class="meta">${time(e.ts)}${e.task_id ? " · #" + e.task_id : ""}</span>` +
      `<span class="who">${esc(e.agent)}</span>${body}`;
    if (filterEl.value && String(e.task_id) !== filterEl.value) div.hidden = true;
    logEl.appendChild(div);
    while (logEl.children.length > 800) logEl.firstChild.remove();
    if ($("#autoscroll").checked) logEl.scrollTop = logEl.scrollHeight;
  }

  filterEl.onchange = () => {
    [...logEl.children].forEach((d) => { d.hidden = !!filterEl.value && d.dataset.task !== filterEl.value; });
  };
  $("#clear").onclick = () => { logEl.innerHTML = ""; };

  // ---------- tarefas ----------
  const STATUS = {
    queued: ["secondary", "na fila"], running: ["primary", "rodando"],
    awaiting_approval: ["warning", "aguarda confirmação"],
    awaiting_decision: ["warning", "aguarda decisão"],
    done: ["success", "concluída"], error: ["danger", "erro"],
  };
  function showTask(id) {
    selectedTaskId = id;
    const task = tasks.get(id);
    if (!task) return;
    $("#vl-result-meta").textContent = `Tarefa #${task.id} · ${task.status}`;
    $("#vl-result").textContent = task.result ||
      (task.status === "running"
        ? (task.target === "active_run" ? "Execução ativa em andamento…" : "Revisão em andamento…")
        : "Aguardando resposta…");
    $("#vl-copy-result").disabled = !task.result;
    const stages = $("#vl-review-stages");
    stages.replaceChildren();
    const stageNames = [
      ["scope_snapshot", "Escopo oficial"], ["proposal", "Proposta"],
      ["human_approval", "Confirmação local"], ["saved_evidence", "Arquivos salvos"],
      ["reviewer", "Revisor"], ["auditor", "Auditor"],
      ["consolidator", "Consolidação"], ["executor", "Executor externo"],
      ["human_decision", "Decisão humana"],
    ];
    for (const [key, label] of stageNames) {
      if (!task.workflow || !task.workflow[key]) continue;
      const chip = document.createElement("span");
      chip.className = `vl-review-stage ${task.workflow[key]}`;
      chip.textContent = `${label}: ${{ pending: "pendente", running: "em andamento", done: "concluído", error: "erro" }[task.workflow[key]] || task.workflow[key]}`;
      stages.appendChild(chip);
    }
    const guided = task.target === "guided_review";
    const external = task.target === "external_plan";
    const approval = guided && task.status === "awaiting_approval";
    const decision = guided && task.status === "awaiting_decision";
    $("#vl-guided-actions").hidden = !(approval || decision);
    $("#vl-approval-action").hidden = !approval;
    $("#vl-decision-action").hidden = !decision;
    $("#vl-action-message").textContent = "";
    const externalBox = $("#vl-external-actions");
    externalBox.hidden = !(external && (task.status === "awaiting_approval" || task.status === "awaiting_execution"));
    const actionList = $("#vl-external-action-list");
    actionList.replaceChildren();
    for (const action of (task.actions || [])) {
      const row = document.createElement("label");
      row.className = "d-flex gap-2 align-items-start border-bottom py-2";
      const checkbox = document.createElement("input");
      checkbox.type = "checkbox"; checkbox.value = action.id;
      checkbox.disabled = action.approval === "approved" || task.status !== "awaiting_approval";
      checkbox.checked = action.approval === "approved";
      const text = document.createElement("span");
      text.textContent = [`${action.id} · ${action.method} ${action.url}`,
        action.body_len ? `body ${action.body_len}B sha256:${String(action.body_sha256).slice(0, 12)}` : "",
        action.reason || "", action.approval].filter(Boolean).join(" · ");
      text.title = JSON.stringify(action.headers || {});
      row.append(checkbox, text); actionList.appendChild(row);
    }
    $("#vl-approve-actions").disabled = !(external && task.status === "awaiting_approval");
    $("#vl-execute-actions").hidden = !(external && task.status === "awaiting_execution");
    $("#vl-external-message").textContent = external && task.status === "awaiting_execution"
      ? "Todas as ações foram aprovadas; execução externa está suspensa neste build."
      : "";
    [...tasksEl.children].forEach((item) => item.classList.toggle("vl-task-selected", item.id === `task-${id}`));
  }
  function renderTask(t) {
    tasks.set(t.id, t);
    $(".empty", tasksEl)?.remove();
    let li = $(`#task-${t.id}`);
    if (!li) {
      li = document.createElement("li");
      li.id = `task-${t.id}`;
      li.className = "list-group-item px-0";
      li.onclick = () => { filterEl.value = String(t.id); filterEl.onchange(); showTask(t.id); };
      tasksEl.prepend(li);
      const opt = new Option(`Tarefa #${t.id}`, t.id);
      filterEl.add(opt);
    }
    const [color, label] = STATUS[t.status] || ["secondary", t.status];
    const target = t.target === "guided_review" ? "fluxo guiado local" :
      (t.target === "review_pipeline" ? "revisão local direta" :
        (t.target === "external_plan" ? "plano de coleta passiva" :
          (t.target === "active_run" ? "lane ativa" : t.target)));
    li.innerHTML = `<div class="d-flex justify-content-between small mb-1">
        <span class="fw-semibold">#${t.id} · ${esc(target)}</span>
        <span class="badge text-bg-${color}">${label}</span></div>
      <div class="small text-secondary task-text">${esc(t.text)}</div>`;
    if (selectedTaskId === t.id) showTask(t.id);
  }

  // ---------- conexão ----------
  const conn = $("#conn");
  const socket = io({ transports: ["websocket", "polling"] });
  socket.on("connect", () => { conn.innerHTML = '<span class="dot dot-ok"></span> conectado'; });
  socket.on("disconnect", () => { conn.innerHTML = '<span class="dot dot-err"></span> desconectado'; });
  socket.on("snapshot", (s) => {
    s.agents.forEach(renderAgent);
    logEl.innerHTML = "";
    s.logs.forEach(addLog);
    s.tasks.forEach(renderTask);
    if (s.tasks.length) showTask(s.tasks[s.tasks.length - 1].id);
    const b = $("#cmd-badge");
    b.textContent = s.commands_enabled ? "Execução de comandos: ATIVA" : "Execução de comandos: desativada";
    b.className = `badge rounded-pill ${s.commands_enabled ? "text-bg-warning" : "text-bg-light border"}`;
  });
  socket.on("agent_status", renderAgent);
  socket.on("log", addLog);
  socket.on("task_update", renderTask);

  $("#vl-copy-result").onclick = () => navigator.clipboard?.writeText($("#vl-result").textContent);

  async function guidedAction(path, body, button) {
    if (!selectedTaskId) return;
    const msg = $("#vl-action-message");
    button.disabled = true;
    try {
      const r = await fetch(`/api/tasks/${selectedTaskId}/${path}`, {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      renderTask(data);
      showTask(data.id);
    } catch (err) {
      msg.className = "small mt-2 text-danger";
      msg.textContent = err.message;
    } finally {
      button.disabled = false;
    }
  }
  $("#vl-approve-local").onclick = (ev) => guidedAction("approve", { confirm_local_review: true }, ev.currentTarget);
  $("#vl-save-decision").onclick = (ev) => guidedAction("decision", {
    decision: $("#vl-decision").value, note: $("#vl-decision-note").value,
  }, ev.currentTarget);
  $("#vl-approve-actions").onclick = (ev) => {
    const action_ids = [...document.querySelectorAll("#vl-external-action-list input:checked")].map((el) => el.value);
    guidedAction("approve-actions", {
      confirm_passive_collection: true, action_ids, note: $("#vl-external-note").value,
    }, ev.currentTarget);
  };
  $("#vl-execute-actions").onclick = (ev) => guidedAction("execute-actions", {
    confirm_execute: true,
  }, ev.currentTarget);

  // ---------- formulário ----------
  $("#task-form").onsubmit = async (ev) => {
    ev.preventDefault();
    const msg = $("#form-msg"), btn = $("button[type=submit]", ev.target);
    btn.disabled = true;
    try {
      const r = await fetch("/api/tasks", {
        method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ text: $("#text").value, agent: $("#agent").value }),
      });
      const data = await r.json();
      if (!r.ok) throw new Error(data.error || r.statusText);
      msg.className = "small mt-2 text-success";
      msg.textContent = `Tarefa #${data.id} enviada.`;
      $("#text").value = "";
    } catch (err) {
      msg.className = "small mt-2 text-danger";
      msg.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };

  // ---------- lane ativa ----------
  const activeProfile = $("#vl-active-profile");
  const activeOpts = $("#vl-active-nmap-opts");
  const toggleActiveOpts = () => {
    activeOpts.classList.toggle("d-none", activeProfile.value !== "nmap_tcp");
  };
  activeProfile.onchange = toggleActiveOpts;
  toggleActiveOpts();

  function activeSpec() {
    return {
      profile: activeProfile.value,
      target: $("#vl-active-target").value.trim(),
      ports: $("#vl-active-ports").value.trim() || "1-1000",
      rate: $("#vl-active-rate").value.trim() || "300",
      host_timeout: $("#vl-active-host-timeout").value.trim() || "300",
    };
  }

  async function activePost(path, body) {
    const r = await fetch(path, {
      method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(data.error || r.statusText);
    return data;
  }

  $("#vl-active-validate").onclick = async (ev) => {
    const msg = $("#vl-active-msg"), preview = $("#vl-active-preview"), btn = ev.currentTarget;
    btn.disabled = true;
    msg.className = "small mt-2";
    msg.textContent = "";
    try {
      const data = await activePost("/api/active/validate", activeSpec());
      preview.textContent = (data.preview || []).join(" ");
      msg.className = "small mt-2 text-success";
      msg.textContent = "validado contra o snapshot oficial";
    } catch (err) {
      preview.textContent = "";
      msg.className = "small mt-2 text-danger";
      msg.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };

  $("#vl-active-run").onclick = async (ev) => {
    const spec = activeSpec(), msg = $("#vl-active-msg"), btn = ev.currentTarget;
    if (!spec.target) {
      msg.className = "small mt-2 text-danger";
      msg.textContent = "informe o alvo";
      return;
    }
    if (!window.confirm(`Executar ${spec.profile} contra ${spec.target}?\n\nA execução sai pelo netns do Kali e fica registrada em evidência.`)) return;
    btn.disabled = true;
    try {
      const data = await activePost("/api/active/run", { ...spec, confirm: true });
      msg.className = "small mt-2 text-success";
      msg.textContent = `Tarefa #${data.id} criada; acompanhe na lista.`;
    } catch (err) {
      msg.className = "small mt-2 text-danger";
      msg.textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  };
})();
