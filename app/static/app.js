const state = {
  trip: null,
  token: null,
  memberToken: null,
  queue: [],
  deckStatus: "ready",
  deckFilter: "day",
  busy: false,
  dragging: false,
  done: new Set(),
  pack: null,
  filterCat: "all",
  filterDay: "all",
};

const SOURCE = {
  osm: "OpenStreetMap",
  google_places: "Google Places",
  ticketmaster: "Ticketmaster",
  seed: "Idea",
  prompt: "Private dare",
};

document.addEventListener("DOMContentLoaded", render);

if ("serviceWorker" in navigator) {
  window.addEventListener("load", () => {
    navigator.serviceWorker.register("/sw.js").catch(() => {});
  });
}
document.addEventListener("keydown", (event) => {
  if (event.target.closest("input, textarea, select")) return;
  if (!document.getElementById("top-card") || state.busy) return;
  if (event.key === "ArrowLeft") choose("no");
  if (event.key === "ArrowRight") choose("yes");
  if (event.key === "ArrowUp") {
    event.preventDefault();
    choose("love");
  }
});

async function render() {
  const route = parseRoute();
  document.body.dataset.screen = route.name === "swipe" ? "swipe" : "page";
  const app = document.getElementById("app");
  if (route.name === "home") {
    await paintHome();
    maybeShowInstallHint();
    return;
  }
  state.token = route.token;
  state.memberToken = localStorage.getItem(memberKey(route.token));
  app.innerHTML = `<div class="shell"><p class="wordmark">Coincide</p><p>Opening the trip…</p></div>`;
  try {
    state.trip = await api(`/api/trips/${route.token}`, { token: state.memberToken });
  } catch (error) {
    app.innerHTML = `<div class="shell"><p class="wordmark">Coincide</p><h1>That link doesn't go anywhere.</h1><p class="lede">${esc(error.message)}</p><a class="primary" href="/">Start a trip</a></div>`;
    return;
  }
  if (!state.trip.joined) {
    app.innerHTML = joinHtml();
    bindJoin();
    maybeShowInstallHint();
    return;
  }
  document.title = `${state.trip.name} · Coincide`;
  if (route.name === "matches") {
    state.pack = await api(`/api/trips/${route.token}/matches`, { token: state.memberToken });
    paintMatches();
    maybeShowInstallHint();
    return;
  }
  const deck = await api(`/api/trips/${route.token}/cards`, { token: state.memberToken });
  state.deckStatus = deck.deck_status;
  state.queue = deck.cards.filter((card) => !state.done.has(card.id));
  paintSwipe();
  pollDeck();
}

function parseRoute() {
  const parts = location.pathname.split("/").filter(Boolean);
  if (parts[0] === "t" && parts[1]) {
    return { name: parts[2] === "matches" ? "matches" : "swipe", token: decodeURIComponent(parts[1]) };
  }
  return { name: "home" };
}

function memberKey(token) {
  return `coincide.member.${token}`;
}

async function paintHome() {
  const app = document.getElementById("app");
  let session = { passcode_required: false, unlocked: true };
  try {
    session = await api("/api/session");
  } catch (_error) {
    // If the check fails, show the form; the server still enforces the passcode.
  }
  if (session.passcode_required && !session.unlocked) {
    app.innerHTML = gateHtml();
    bindGate();
    return;
  }
  app.innerHTML = homeHtml();
  bindHome();
}

function gateHtml() {
  return `
    <div class="shell home">
      <p class="wordmark">Coincide</p>
      <h1>Plan the trip you'll all actually like.</h1>
      <p class="lede">Starting a trip needs the family code. Joining a trip from a link never does.</p>
      <form class="stack" id="gate-form">
        <label>Code<input name="passcode" type="password" required maxlength="200" autocomplete="current-password" autocapitalize="off" autocorrect="off" spellcheck="false" aria-describedby="gate-error"></label>
        <p class="gate-error" id="gate-error" role="alert"></p>
        <button class="primary" type="submit">Unlock</button>
      </form>
      <p class="note">Got a share link? Just open it.</p>
    </div>`;
}

function bindGate() {
  const form = document.getElementById("gate-form");
  const error = document.getElementById("gate-error");
  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = form.querySelector("button");
    button.disabled = true;
    error.textContent = "";
    try {
      await api("/api/unlock", { method: "POST", body: { passcode: form.elements.passcode.value } });
      form.reset();
      await paintHome();
    } catch (err) {
      error.textContent = err.message;
      form.elements.passcode.value = "";
      form.elements.passcode.focus();
      button.disabled = false;
    }
  });
}

function homeHtml() {
  const start = new Date();
  start.setDate(start.getDate() + 14);
  const end = new Date(start);
  end.setDate(end.getDate() + 2);
  return `
    <div class="shell home">
      <p class="wordmark">Coincide</p>
      <h1>Plan the trip you'll all actually like.</h1>
      <p class="lede">Make a deck for the city. Everyone swipes. You keep the overlap.</p>
      <form class="stack" id="create-form">
        <label>Your name<input name="display_name" required maxlength="40" placeholder="Alex" autocomplete="name"></label>
        <label>Trip name<input name="name" required maxlength="80" placeholder="Anniversary weekend"></label>
        <label>City<input name="destination" required maxlength="80" placeholder="Lisbon"></label>
        <div class="dates">
          <label>Starts<input name="start_date" type="date" required value="${iso(start)}"></label>
          <label>Ends<input name="end_date" type="date" required value="${iso(end)}"></label>
        </div>
        <button class="primary" type="submit">Create the deck</button>
      </form>
      <p class="note">No account. You get a link to send around.</p>
    </div>`;
}

function bindHome() {
  document.getElementById("create-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const form = event.currentTarget;
    const button = form.querySelector("button");
    button.disabled = true;
    const data = Object.fromEntries(new FormData(form));
    try {
      const body = await api("/api/trips", { method: "POST", body: data });
      localStorage.setItem(memberKey(body.trip.share_token), body.member_token);
      location.assign(`/t/${body.trip.share_token}`);
    } catch (error) {
      if (error.status === 401 && error.message === "passcode_required") {
        await paintHome();
        return;
      }
      toast(error.message);
      button.disabled = false;
    }
  });
}

function joinHtml() {
  const trip = state.trip;
  return `
    <div class="shell home">
      <p class="wordmark">Coincide</p>
      <p class="kicker">${esc(trip.destination)}</p>
      <h1>${esc(trip.name)}</h1>
      <p class="lede">${esc(formatRange(trip.start_date, trip.end_date))}. ${trip.member_count} already in. Add your name and swipe the same deck.</p>
      <form class="stack" id="join-form">
        <label>Your name<input name="display_name" required maxlength="40" placeholder="Sam" autocomplete="name"></label>
        <button class="primary" type="submit">Start swiping</button>
      </form>
    </div>`;
}

function bindJoin() {
  document.getElementById("join-form").addEventListener("submit", async (event) => {
    event.preventDefault();
    const button = event.currentTarget.querySelector("button");
    button.disabled = true;
    const data = Object.fromEntries(new FormData(event.currentTarget));
    try {
      const body = await api(`/api/trips/${state.token}/join`, { method: "POST", body: data });
      localStorage.setItem(memberKey(state.token), body.member_token);
      location.assign(`/t/${state.token}`);
    } catch (error) {
      toast(error.message);
      button.disabled = false;
    }
  });
}

function paintSwipe() {
  const trip = state.trip;
  const shareUrl = `${location.origin}/t/${trip.share_token}`;
  const showing = visibleQueue();
  const card = showing[0];
  const next = showing[1];
  const adult = trip.adult_mode
    ? `<p class="adult-line">After dark is on for this trip. Those cards are 18+ and private.</p>`
    : "";
  const settings = trip.is_creator
    ? `<button class="texty" type="button" id="adult-toggle">${trip.adult_mode ? "After dark is on" : "After dark"}</button>`
    : "";
  document.body.dataset.screen = "swipe";
  document.getElementById("app").innerHTML = `
    <div class="shell swipe">
      <div class="top">
        <div>
          <p class="kicker">${esc(trip.destination)} · ${esc(formatRange(trip.start_date, trip.end_date))}</p>
          <h1>${esc(trip.name)}</h1>
        </div>
        <div class="top-actions">
          <a href="/t/${esc(trip.share_token)}/matches">Matches</a>
          ${settings}
        </div>
      </div>
      ${adult}
      ${deckSwitchHtml()}
      <div class="share-line">
        <input id="share-url" readonly value="${esc(shareUrl)}" aria-label="Share link">
        <button class="texty" type="button" id="copy-link">Copy</button>
      </div>
      <p class="note" id="deck-note">${deckNote()}</p>
      <div class="stage" id="stage">
        ${next ? `<article class="card under art-${esc(next.category)}"></article>` : ""}
        ${card ? cardHtml(card) : emptyHtml()}
      </div>
      ${card ? voteBar() : ""}
    </div>
    ${dialogHtml()}`;
  document.getElementById("copy-link").addEventListener("click", copyLink);
  const toggle = document.getElementById("adult-toggle");
  if (toggle) toggle.addEventListener("click", onAdultButton);
  const top = document.getElementById("top-card");
  if (top) bindCard(top);
  document.querySelectorAll("[data-vote]").forEach((button) => {
    button.addEventListener("click", () => choose(button.dataset.vote));
  });
  document.querySelectorAll("[data-deck]").forEach((button) => {
    button.addEventListener("click", () => {
      state.deckFilter = button.dataset.deck;
      paintSwipe();
    });
  });
  const dialog = document.getElementById("adult-dialog");
  if (dialog) {
    dialog.querySelector("[value='cancel']").addEventListener("click", () => dialog.close());
    dialog.querySelector("form").addEventListener("submit", submitAdult);
  }
}

function cardHtml(card) {
  const image = safeUrl(card.image_url);
  const map = safeUrl(card.map_url);
  const art = image ? `<img alt="${esc(card.title)}" src="${esc(image)}">` : "";
  const mapLink = map ? `<a class="map" href="${esc(map)}" target="_blank" rel="noopener">Open the map</a>` : "";
  return `
    <article class="card" id="top-card">
      <div class="stamp yes">Yes</div>
      <div class="stamp no">No</div>
      <div class="stamp love">Love</div>
      <div class="art art-${esc(card.category)}">
        ${art}
        <span class="pill">${esc(card.category_label)}${card.adult ? " · 18+" : ""}</span>
        <span class="source">${esc(SOURCE[card.source] || "Place")}</span>
      </div>
      <div class="body">
        <h2>${esc(card.title)}</h2>
        <p>${esc(card.description)}</p>
        ${card.address ? `<p class="address">${esc(card.address)}</p>` : ""}
        ${mapLink}
      </div>
    </article>`;
}

function voteBar() {
  const left = visibleQueue().length;
  return `
    <div class="vote-bar">
      <button class="vote no" type="button" data-vote="no">No</button>
      <button class="vote love" type="button" data-vote="love">Love</button>
      <button class="vote yes" type="button" data-vote="yes">Yes</button>
    </div>
    <p class="hint">${left} still in the deck. Swipe right for yes, left for no, up for love.</p>`;
}

function emptyHtml() {
  return `
    <div class="empty" id="empty-deck">
      <h2>${state.deckStatus === "enriching" ? "Still finding places." : "You're through this deck."}</h2>
      <p class="lede">A match needs a yes or a love from everyone on the trip.</p>
      <a class="primary" href="/t/${esc(state.trip.share_token)}/matches">See matches</a>
    </div>`;
}

function dialogHtml() {
  if (!state.trip.is_creator) return "";
  return `
    <dialog id="adult-dialog">
      <form method="dialog" class="stack">
        <h2>After dark</h2>
        <p>Adds a separate deck for consenting adults: couples spas, private hot-tub suites, lingerie shops, burlesque or comedy, cocktail bars, private cabins, and at-home dares. Nothing suggests sex in a public place.</p>
        <label class="check"><input type="checkbox" name="confirm_18" required> I confirm everyone on this trip is 18 or older.</label>
        <div class="dialog-actions">
          <button class="ghost" type="button" value="cancel">Cancel</button>
          <button class="primary" type="submit">Turn it on</button>
        </div>
      </form>
    </dialog>`;
}

function visibleQueue() {
  if (state.trip && state.trip.adult_mode && state.deckFilter === "night") {
    return state.queue.filter((card) => card.adult);
  }
  return state.queue.filter((card) => !card.adult);
}

function deckSwitchHtml() {
  if (!state.trip.adult_mode) return "";
  const dayOn = state.deckFilter !== "night";
  return `
    <div class="filters">
      <button type="button" class="chip ${dayOn ? "on" : ""}" data-deck="day">Daytime</button>
      <button type="button" class="chip ${dayOn ? "" : "on"}" data-deck="night">After dark</button>
    </div>`;
}

function deckNote() {
  const names = (state.trip.members || []).map((person) => person.name).join(", ");
  const finding = state.deckStatus === "enriching" ? ` Finding more places in ${state.trip.destination}.` : "";
  return `${names}.${finding}`;
}

function bindCard(card) {
  const stage = document.getElementById("stage");
  let startX = 0;
  let startY = 0;
  let dx = 0;
  let dy = 0;
  let active = false;
  let pointerId = null;
  stage.addEventListener("touchmove", (event) => {
    if (active) event.preventDefault();
  }, { passive: false });
  card.addEventListener("pointerdown", (event) => {
    if (event.target.closest("a, button") || state.busy) return;
    active = true;
    state.dragging = true;
    pointerId = event.pointerId;
    startX = event.clientX;
    startY = event.clientY;
    dx = 0;
    dy = 0;
    card.setPointerCapture(event.pointerId);
  });
  card.addEventListener("pointermove", (event) => {
    if (!active || event.pointerId !== pointerId) return;
    dx = event.clientX - startX;
    dy = event.clientY - startY;
    card.style.transform = `translate(${dx}px, ${dy}px) rotate(${dx / 18}deg)`;
    setStamps(card, dx, dy);
  });
  const end = (event) => {
    if (!active || (event && event.pointerId !== pointerId)) return;
    active = false;
    state.dragging = false;
    const choice = decide(dx, dy);
    if (choice) choose(choice);
    else {
      card.style.transition = "transform .35s cubic-bezier(.2,.8,.2,1)";
      card.style.transform = "";
      setStamps(card, 0, 0);
      window.setTimeout(() => { card.style.transition = ""; }, 360);
    }
  };
  card.addEventListener("pointerup", end);
  card.addEventListener("pointercancel", end);
}

function setStamps(card, dx, dy) {
  const yes = card.querySelector(".stamp.yes");
  const no = card.querySelector(".stamp.no");
  const love = card.querySelector(".stamp.love");
  if (!yes) return;
  yes.style.opacity = String(clamp(dx / 110));
  no.style.opacity = String(clamp(-dx / 110));
  love.style.opacity = String(clamp(-dy / 120));
}

function decide(dx, dy) {
  const ax = Math.abs(dx);
  const ay = Math.abs(dy);
  if (dy < -96 && ay > ax * 1.05) return "love";
  if (ax > 88 && ax >= ay) return dx > 0 ? "yes" : "no";
  return null;
}

function choose(vote) {
  if (state.busy) return;
  const card = document.getElementById("top-card");
  if (!card) return;
  state.busy = true;
  const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  if (reduced) {
    finishVote(vote);
    return;
  }
  const motion = {
    yes: "translate(125%, -6%) rotate(16deg)",
    no: "translate(-125%, -6%) rotate(-16deg)",
    love: "translate(0, -120%) rotate(-6deg)",
  };
  card.style.transition = "transform .42s cubic-bezier(.2,.7,.2,1)";
  card.style.transform = motion[vote];
  let settled = false;
  const done = () => {
    if (settled) return;
    settled = true;
    finishVote(vote);
  };
  card.addEventListener("transitionend", done, { once: true });
  window.setTimeout(done, 520);
}

async function finishVote(vote) {
  const card = visibleQueue()[0];
  if (!card) {
    state.busy = false;
    return;
  }
  try {
    await api(`/api/trips/${state.token}/swipes`, {
      method: "POST",
      token: state.memberToken,
      body: { card_id: card.id, vote },
    });
    state.done.add(card.id);
    state.queue = state.queue.filter((item) => item.id !== card.id);
  } catch (error) {
    toast(error.message);
  } finally {
    state.busy = false;
    state.dragging = false;
    paintSwipe();
    pollDeck();
  }
}

let pollTimer = 0;
function pollDeck() {
  window.clearTimeout(pollTimer);
  if (state.deckStatus !== "enriching") return;
  pollTimer = window.setTimeout(async () => {
    if (state.busy || state.dragging) {
      pollDeck();
      return;
    }
    try {
      const deck = await api(`/api/trips/${state.token}/cards`, { token: state.memberToken });
      state.deckStatus = deck.deck_status;
      const current = visibleQueue()[0];
      state.queue = deck.cards.filter((card) => !state.done.has(card.id));
      const next = visibleQueue()[0];
      if (!current || !next || current.id !== next.id || deck.deck_status !== "enriching") {
        if (document.body.dataset.screen === "swipe" && state.trip.joined) paintSwipe();
      }
    } catch (_error) {
      state.deckStatus = "ready";
    }
    pollDeck();
  }, 1600);
}

async function onAdultButton() {
  if (state.trip.adult_mode) {
    try {
      state.deckFilter = "day";
      state.trip = await api(`/api/trips/${state.token}/settings`, {
        method: "PATCH",
        token: state.memberToken,
        body: { adult_mode: false },
      });
      await refreshDeck();
    } catch (error) {
      toast(error.message);
    }
    return;
  }
  document.getElementById("adult-dialog").showModal();
}

async function submitAdult(event) {
  event.preventDefault();
  const confirmed = event.currentTarget.confirm_18.checked;
  try {
    state.deckFilter = "night";
    state.trip = await api(`/api/trips/${state.token}/settings`, {
      method: "PATCH",
      token: state.memberToken,
      body: { adult_mode: true, confirm_18: confirmed },
    });
    document.getElementById("adult-dialog").close();
    await refreshDeck();
  } catch (error) {
    toast(error.message);
  }
}

async function refreshDeck() {
  const deck = await api(`/api/trips/${state.token}/cards`, { token: state.memberToken });
  state.deckStatus = deck.deck_status;
  state.queue = deck.cards.filter((card) => !state.done.has(card.id));
  paintSwipe();
  pollDeck();
}

function paintMatches() {
  const trip = state.trip;
  const pack = state.pack;
  document.body.dataset.screen = "page";
  const categories = ["all", "activity", "food", "spot", "event"];
  if ((pack.matches || []).some((item) => item.card.adult) || trip.adult_mode) categories.push("after_dark");
  const filtered = pack.matches.filter((item) => {
    const categoryOk = state.filterCat === "all" || item.card.category === state.filterCat;
    const dayOk = state.filterDay === "all"
      || (state.filterDay === "unscheduled" && !item.day)
      || item.day === state.filterDay;
    return categoryOk && dayOk;
  });
  const shareUrl = `${location.origin}/t/${trip.share_token}`;
  document.getElementById("app").innerHTML = `
    <div class="shell wide">
      <div class="top">
        <div>
          <p class="wordmark">Coincide</p>
          <p class="kicker">${esc(trip.destination)}</p>
          <h1>Matches</h1>
        </div>
        <div class="top-actions">
          <a href="/t/${esc(trip.share_token)}">Back to swipes</a>
        </div>
      </div>
      <p class="lede">${esc((pack.members || []).map((person) => person.name).join(" · "))} — a match needs a yes or a love from each of you. Love ranks above yes.</p>
      <div class="share-line">
        <input readonly value="${esc(shareUrl)}" aria-label="Share link">
        <button class="texty" type="button" id="copy-link">Copy</button>
      </div>
      <div class="filters" id="cat-filters">
        ${categories.map((category) => `<button type="button" class="chip ${state.filterCat === category ? "on" : ""}" data-cat="${category}">${esc(categoryLabel(category))}</button>`).join("")}
      </div>
      <div class="filters" id="day-filters">
        <button type="button" class="chip ${state.filterDay === "all" ? "on" : ""}" data-day-filter="all">Any day</button>
        <button type="button" class="chip ${state.filterDay === "unscheduled" ? "on" : ""}" data-day-filter="unscheduled">Unscheduled</button>
        ${pack.days.map((day) => `<button type="button" class="chip ${state.filterDay === day ? "on" : ""}" data-day-filter="${day}">${esc(formatDay(day))}</button>`).join("")}
      </div>
      <div class="layout">
        <section>
          <h2>${filtered.length ? `${filtered.length} in common` : "Nothing in common yet"}</h2>
          <div class="match-list">
            ${filtered.map(matchHtml).join("") || `<p class="lede">Keep swiping. When everyone agrees, the card lands here.</p>`}
          </div>
        </section>
        <section>
          <h2>Itinerary</h2>
          <p class="note">Drag a match onto a day, or use the day menu.</p>
          <div class="day-scroller">
            ${pack.days.map((day) => dayHtml(day, pack.matches)).join("")}
          </div>
        </section>
      </div>
    </div>`;
  document.getElementById("copy-link").addEventListener("click", copyLink);
  document.querySelectorAll("[data-cat]").forEach((button) => {
    button.addEventListener("click", () => {
      state.filterCat = button.dataset.cat;
      paintMatches();
    });
  });
  document.querySelectorAll("[data-day-filter]").forEach((button) => {
    button.addEventListener("click", () => {
      state.filterDay = button.dataset.dayFilter;
      paintMatches();
    });
  });
  document.querySelectorAll(".match select").forEach((select) => {
    select.addEventListener("change", () => schedule(select.dataset.for, select.value || null));
  });
  document.querySelectorAll("[data-clear]").forEach((button) => {
    button.addEventListener("click", () => schedule(button.dataset.clear, null));
  });
  document.querySelectorAll(".handle").forEach((handle) => {
    handle.addEventListener("pointerdown", (event) => startDrag(event, handle.closest(".match")));
  });
}

function matchHtml(item) {
  const card = item.card;
  const score = `${item.loves} love · ${item.yeses} yes`;
  const options = [`<option value="">Unscheduled</option>`]
    .concat(state.pack.days.map((day) => `<option value="${day}" ${item.day === day ? "selected" : ""}>${esc(formatDay(day))}</option>`))
    .join("");
  return `
    <article class="match" data-id="${card.id}">
      <button class="handle" type="button" aria-label="Drag ${esc(card.title)} to a day">⋮⋮</button>
      <div>
        <header>
          <span class="kicker">${esc(card.category_label)} · #${item.rank}</span>
          <span class="score">${esc(score)}</span>
        </header>
        <h3>${esc(card.title)}</h3>
        <p>${esc(card.description)}</p>
      </div>
      <label>Day<select data-for="${card.id}">${options}</select></label>
    </article>`;
}

function dayHtml(day, matches) {
  const items = matches
    .filter((item) => item.day === day)
    .filter((item) => state.filterCat === "all" || item.card.category === state.filterCat)
    .sort((a, b) => (a.position || 0) - (b.position || 0));
  const rows = items.map((item) => `
    <li><span>${esc(item.card.title)}</span><button type="button" data-clear="${item.card.id}" aria-label="Remove ${esc(item.card.title)}">×</button></li>
  `).join("");
  return `
    <div class="day" data-day="${day}">
      <header><span>${esc(formatDay(day))}</span><span>${items.length}</span></header>
      <ul>${rows || `<li><span>Drop a match here</span></li>`}</ul>
    </div>`;
}

function startDrag(event, match) {
  event.preventDefault();
  const ghost = document.createElement("div");
  ghost.className = "match ghost-card";
  ghost.textContent = match.querySelector("h3").textContent;
  document.body.appendChild(ghost);
  const move = (ev) => {
    ghost.style.left = `${ev.clientX}px`;
    ghost.style.top = `${ev.clientY}px`;
    document.querySelectorAll(".day").forEach((day) => day.classList.remove("drop"));
    const hit = document.elementFromPoint(ev.clientX, ev.clientY);
    const day = hit && hit.closest(".day");
    if (day) day.classList.add("drop");
  };
  const up = async (ev) => {
    document.removeEventListener("pointermove", move);
    document.removeEventListener("pointerup", up);
    ghost.remove();
    const hit = document.elementFromPoint(ev.clientX, ev.clientY);
    const day = hit && hit.closest(".day");
    document.querySelectorAll(".day").forEach((node) => node.classList.remove("drop"));
    if (day) await schedule(match.dataset.id, day.dataset.day);
  };
  move(event);
  document.addEventListener("pointermove", move);
  document.addEventListener("pointerup", up);
}

async function schedule(cardId, day) {
  try {
    await api(`/api/trips/${state.token}/itinerary`, {
      method: "PUT",
      token: state.memberToken,
      body: { card_id: Number(cardId), day },
    });
    state.pack = await api(`/api/trips/${state.token}/matches`, { token: state.memberToken });
    paintMatches();
  } catch (error) {
    toast(error.message);
  }
}

async function copyLink() {
  const url = `${location.origin}/t/${state.token}`;
  try {
    await navigator.clipboard.writeText(url);
    toast("Link copied");
  } catch (_error) {
    toast(url);
  }
}

function categoryLabel(category) {
  return {
    all: "All",
    activity: "Activities",
    food: "Food",
    spot: "Spots",
    event: "Events",
    after_dark: "After dark",
  }[category] || category;
}

function formatRange(start, end) {
  return `${formatDay(start)} – ${formatDay(end)}`;
}

function formatDay(isoDate) {
  const date = new Date(`${isoDate}T12:00:00`);
  return date.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" });
}

function iso(date) {
  const month = String(date.getMonth() + 1).padStart(2, "0");
  const day = String(date.getDate()).padStart(2, "0");
  return `${date.getFullYear()}-${month}-${day}`;
}

function clamp(value) {
  return Math.max(0, Math.min(1, value));
}

function esc(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;",
    "<": "&lt;",
    ">": "&gt;",
    '"': "&quot;",
    "'": "&#39;",
  }[char]));
}

function safeUrl(url) {
  if (!url) return "";
  try {
    const parsed = new URL(url, location.origin);
    if (parsed.protocol === "https:" || parsed.protocol === "http:") return parsed.href;
  } catch (_error) {
    return "";
  }
  return "";
}

async function api(path, options = {}) {
  const headers = {};
  if (options.body) headers["Content-Type"] = "application/json";
  if (options.token) headers["X-Member-Token"] = options.token;
  const response = await fetch(path, {
    method: options.method || "GET",
    headers,
    body: options.body ? JSON.stringify(options.body) : undefined,
  });
  let data = {};
  try {
    data = await response.json();
  } catch (_error) {
    data = {};
  }
  if (!response.ok) {
    const error = new Error(detailMessage(data));
    error.status = response.status;
    throw error;
  }
  return data;
}

function detailMessage(data) {
  if (!data || data.detail == null) return "Something went wrong";
  if (typeof data.detail === "string") return data.detail;
  if (Array.isArray(data.detail)) {
    return data.detail.map((item) => item.msg || "Check that field").join(" ");
  }
  return "Something went wrong";
}

let toastTimer = 0;
function toast(message) {
  const node = document.getElementById("toast");
  node.textContent = message;
  node.classList.add("show");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => node.classList.remove("show"), 2400);
}


// "Add to Home Screen" hint for iPhone/iPad Safari. Shown once; dismissing hides it for good.
const HINT_KEY = "coincide.installHintDismissed";

function isIosSafari() {
  const ua = navigator.userAgent || "";
  const ios = /iPhone|iPad|iPod/.test(ua) || (navigator.platform === "MacIntel" && navigator.maxTouchPoints > 1);
  const otherBrowser = /CriOS|FxiOS|EdgiOS|OPiOS|GSA\//.test(ua);
  return ios && !otherBrowser && /Safari/.test(ua);
}

function maybeShowInstallHint() {
  if (document.getElementById("install-hint")) return;
  if (!isIosSafari() || navigator.standalone) return;
  try {
    if (localStorage.getItem(HINT_KEY)) return;
  } catch (_error) {
    return;
  }
  const hint = document.createElement("aside");
  hint.id = "install-hint";
  hint.setAttribute("role", "note");
  hint.innerHTML = `
    <img src="/static/icons/icon-192.png" alt="" width="40" height="40">
    <p><strong>Keep Coincide on your phone.</strong> Tap <svg class="share-glyph" viewBox="0 0 24 24" width="16" height="16" aria-hidden="true"><path d="M12 3v12M8 7l4-4 4 4M6 11H5a1 1 0 0 0-1 1v8a1 1 0 0 0 1 1h14a1 1 0 0 0 1-1v-8a1 1 0 0 0-1-1h-1" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/></svg> Share, then <strong>Add to Home Screen</strong>.</p>
    <button type="button" aria-label="Dismiss">Not now</button>`;
  hint.querySelector("button").addEventListener("click", () => {
    try {
      localStorage.setItem(HINT_KEY, "1");
    } catch (_error) {
      // Private mode: it just comes back next visit.
    }
    hint.remove();
  });
  document.body.appendChild(hint);
}
