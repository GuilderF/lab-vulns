"use strict";
try { document.documentElement.dataset.theme = localStorage.getItem("vl-theme") || "light"; } catch {}
const query = document.getElementById("search"), severity = document.getElementById("severity");
function filter() {
  let count = 0;
  for (const row of document.querySelectorAll(".report")) {
    row.hidden = Boolean((severity.value && row.dataset.severity !== severity.value) ||
      !row.dataset.search.toLocaleLowerCase("pt-BR").includes(query.value.trim().toLocaleLowerCase("pt-BR")));
    if (!row.hidden) count++;
  }
  document.getElementById("count").textContent = count ? count + " relatório(s)" : "Nenhum relatório para exibir.";
}
query.oninput = severity.onchange = filter;
filter();
