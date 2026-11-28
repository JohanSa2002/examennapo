"use strict";

// Menú en pantallas pequeñas
const toggle = document.querySelector(".nav-toggle");
if (toggle) {
  toggle.addEventListener("click", () => {
    const open = toggle.getAttribute("aria-expanded") !== "true";
    toggle.setAttribute("aria-expanded", String(open));
    document.getElementById("menu").classList.toggle("open", open);
  });
}

// Avisos: se cierran solos (los errores permanecen más tiempo)
document.querySelectorAll(".toast").forEach((toast) => {
  const remove = () => toast.remove();
  toast.querySelector(".toast-close").addEventListener("click", remove);
  setTimeout(remove, toast.classList.contains("toast-error") ? 12000 : 6000);
});

// Confirmación de acciones destructivas y spinner al enviar formularios
document.addEventListener("submit", (event) => {
  const form = event.target;
  if (form.dataset.confirm && !window.confirm(form.dataset.confirm)) {
    event.preventDefault();
    return;
  }
  if (form.method === "post") {
    if (form.dataset.sending) {
      event.preventDefault();
      return;
    }
    form.dataset.sending = "1";
    const button = event.submitter;
    if (button) button.classList.add("loading");
  }
});
// Al volver con "atrás" los botones deben quedar disponibles
window.addEventListener("pageshow", () => {
  document.querySelectorAll("form[data-sending]").forEach((f) => delete f.dataset.sending);
  document.querySelectorAll(".btn.loading").forEach((b) => b.classList.remove("loading"));
});

// Total estimado de una reserva (el cálculo definitivo se hace en el servidor)
const quote = document.querySelector("form[data-quote]");
if (quote) {
  const update = () => {
    const price = Number(quote.dataset.price);
    const baseDays = Number(quote.dataset.baseDays);
    const people = Number(quote.elements.people.value);
    const days = Number(quote.elements.duration_days.value);
    const total = (price * days / baseDays) * people;
    quote.querySelector("[data-quote-total]").textContent =
      people > 0 && days > 0 ? `B/. ${total.toFixed(2)}` : "—";
  };
  quote.addEventListener("input", update);
  update();
}

// Actualización en tiempo real
function poll(url, render, interval) {
  const tick = async () => {
    if (!document.hidden) {
      try {
        const response = await fetch(url, { headers: { Accept: "application/json" } });
        const type = response.headers.get("content-type") || "";
        if (response.ok && type.includes("json")) render(await response.json());
      } catch (error) {
        console.warn("Sin conexión para actualizar", error);
      }
    }
    setTimeout(tick, interval);
  };
  setTimeout(tick, interval);
}

const live = document.querySelector("[data-live]");
if (live) {
  poll(live.dataset.live, (data) => {
    live.querySelectorAll("[data-key]").forEach((node) => {
      node.textContent = data[node.dataset.key];
    });
  }, 3000);
}

const replication = document.querySelector("[data-replication]");
if (replication) {
  const setCount = (key, value) => {
    const cell = document.querySelector(`[data-count="${key}"]`);
    if (cell) cell.textContent = value ?? "—";
  };
  poll(replication.dataset.replication, (data) => {
    Object.entries(data.origin).forEach(([table, total]) => setCount(`origin:${table}`, total));
    data.replicas.forEach((replica) => {
      const card = replication.querySelector(`[data-replica="${replica.name}"]`);
      const state = card.querySelector("[data-state]");
      state.textContent = replica.connected ? "Conectada"
        : replica.configured || replica.error ? "Con error" : "Sin configurar";
      state.className = replica.connected ? "ok" : "bad";
      card.querySelector("[data-pending]").textContent = replica.pending ?? "—";
      card.querySelector("[data-last]").textContent = replica.last_success_at
        ? new Date(replica.last_success_at).toLocaleTimeString("es-PA") : "—";
      card.querySelector("[data-error]").textContent = replica.error ?? "";
      Object.keys(data.origin).forEach((table) =>
        setCount(`${replica.name}:${table}`, replica.counts[table]));
    });
  }, 2000);
}
