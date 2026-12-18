// news-brief feedback: toggles on item cards + note box
(function () {
  async function post(payload) {
    const r = await fetch("/ui/feedback", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
    });
    if (!r.ok) throw new Error("HTTP " + r.status);
    return r.json();
  }

  function flash(el, text) {
    if (!el) return;
    el.textContent = text;
    el.classList.add("show");
    clearTimeout(el._t);
    el._t = setTimeout(() => el.classList.remove("show"), 1600);
  }

  function applyState(group, state) {
    group.querySelectorAll(".fb-btn").forEach((b) => {
      const kind = b.dataset.kind;
      const val = b.dataset.value;
      const cur = state ? state[kind] || "" : "";
      b.classList.toggle("on", cur === val);
    });
  }

  document.querySelectorAll(".fb").forEach((group) => {
    group.addEventListener("click", async (ev) => {
      const btn = ev.target.closest(".fb-btn");
      if (!btn) return;
      const payload = {
        brief_id: Number(group.dataset.brief),
        item_id: Number(group.dataset.item),
        kind: btn.dataset.kind,
        value: btn.classList.contains("on") ? "" : btn.dataset.value,
      };
      try {
        const res = await post(payload);
        applyState(group, res.state);
        flash(group.querySelector(".saved"), "saved");
      } catch (e) {
        flash(group.querySelector(".saved"), "failed — try again");
      }
    });
  });

  const form = document.getElementById("note-form");
  if (form) {
    form.addEventListener("submit", async (ev) => {
      ev.preventDefault();
      const ta = document.getElementById("note");
      const text = ta.value.trim();
      const saved = document.getElementById("note-saved");
      if (!text) return;
      try {
        await post({ brief_id: Number(form.dataset.brief), kind: "note", note: text });
        ta.value = "";
        flash(saved, "sent ✓");
      } catch (e) {
        flash(saved, "failed — try again");
      }
    });
  }
})();
