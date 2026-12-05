/* Submit page: builds the portal form from the requirement's rules and shows the
   pandas validation summary (from /stakeholder/validate) before the user submits. */
(function () {
  const form = document.getElementById("submitForm");
  const reqSelect = document.getElementById("requirement_id");
  const periodInput = document.getElementById("period");
  const fieldsBox = document.getElementById("fields");
  const summaryBox = document.getElementById("vsummary");
  const modeInput = document.getElementById("mode");
  const hint = document.getElementById("validateHint");
  const csrf = form.querySelector('input[name="csrf_token"]').value;

  const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));
  const label = n => n.replace(/_/g, " ").replace(/^./, c => c.toUpperCase());

  /* ---- mode tabs ---- */
  document.querySelectorAll(".tabs button").forEach(btn => btn.addEventListener("click", () => {
    const mode = btn.dataset.mode;
    modeInput.value = mode;
    document.querySelectorAll(".tabs button").forEach(b => b.setAttribute("aria-pressed", b === btn));
    document.getElementById("formPane").classList.toggle("hidden", mode !== "form");
    document.getElementById("filePane").classList.toggle("hidden", mode !== "file");
    summaryBox.className = "vsummary";
  }));

  /* ---- dynamic portal fields ---- */
  function inputFor(f) {
    const id = "f_" + f.name, name = "field__" + f.name, req = f.required ? "required" : "";
    let control;
    if (f.allowed) control = `<select id="${id}" name="${name}" ${req}><option value="">Choose...</option>${f.allowed.map(o => `<option>${esc(o)}</option>`).join("")}</select>`;
    else if (f.type === "date") control = `<input id="${id}" name="${name}" type="date" ${req}>`;
    else if (f.type === "month") control = `<input id="${id}" name="${name}" type="month" ${req}>`;
    else if (f.type === "email") control = `<input id="${id}" name="${name}" type="email" ${req}>`;
    else if (f.type === "number" || f.type === "integer") {
      const step = f.type === "integer" ? "1" : "any";
      const lim = f.range ? `min="${f.range.min}" max="${f.range.max}"` : "";
      control = `<input id="${id}" name="${name}" type="number" step="${step}" ${lim} ${req}>`;
    } else control = `<input id="${id}" name="${name}" ${req}>`;
    const note = f.range ? `<div class="hint">${f.range.min} to ${f.range.max}</div>` : "";
    return `<div><label for="${id}">${esc(label(f.name))}${f.required ? " *" : ""}</label>${control}${note}</div>`;
  }

  async function loadSchema() {
    summaryBox.className = "vsummary";
    const id = reqSelect.value;
    if (!id) { fieldsBox.innerHTML = ""; document.getElementById("formEmpty").classList.remove("hidden"); return; }
    const url = form.dataset.schemaUrl.replace(/\/0\/schema$/, `/${id}/schema`);
    try {
      const data = await (await fetch(url)).json();
      document.getElementById("formEmpty").classList.add("hidden");
      fieldsBox.innerHTML = data.fields.map(inputFor).join("");
      if (!periodInput.value && data.period) periodInput.value = data.period;
      document.getElementById("dueHint").textContent = data.due ? `Due ${data.due}` : "";
    } catch (e) { fieldsBox.innerHTML = '<p class="muted">Could not load the fields. Use file upload instead.</p>'; }
  }
  reqSelect.addEventListener("change", loadSchema);

  /* ---- validation summary ---- */
  function render(d) {
    if (d.error) { summaryBox.className = "vsummary show bad"; summaryBox.innerHTML = `<strong>${esc(d.error)}</strong>`; return; }
    const rows = d.issues.map(i => `<tr><td class="num">${i.row ?? "-"}</td><td>${esc(i.column)}</td><td>${esc(i.problem)}</td><td>${esc(i.value ?? "")}</td></tr>`).join("");
    summaryBox.className = "vsummary show " + (d.is_valid ? "ok" : "bad");
    summaryBox.innerHTML =
      `<div class="vnums"><div><b class="num">${d.records_read}</b>records read</div><div><b class="num">${d.missing_fields}</b>missing fields</div><div><b class="num">${d.format_errors}</b>format errors</div></div>` +
      (d.is_valid ? "<strong>All checks passed. You can submit.</strong>" :
        `<strong>Fix these before the due date (you may still submit; it will stay Pending until corrected).</strong>
         <div class="table-wrap"><table><thead><tr><th>Row</th><th>Column</th><th>Problem</th><th>Value</th></tr></thead>${rows}</table></div>` +
        (d.issues_truncated ? '<p class="hint">Only the first issues are listed.</p>' : ""));
  }

  document.getElementById("validateBtn").addEventListener("click", async () => {
    if (!reqSelect.value) { render({error: "Choose a requirement first."}); return; }
    const fd = new FormData(form);
    hint.textContent = "Validating...";
    try {
      const res = await fetch(form.dataset.validateUrl, {method: "POST", body: fd, headers: {"X-CSRF-Token": csrf}});
      render(await res.json());
    } catch (e) { render({error: "Validation failed. Check your connection and try again."}); }
    hint.textContent = "";
  });

  loadSchema();   // when arriving with ?requirement_id=... (resubmit link)
})();
