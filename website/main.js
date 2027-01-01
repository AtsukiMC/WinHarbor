const menu = document.querySelector("#menu");
const nav = document.querySelector("#links");
const guide = document.querySelector(".guide");
const steps = Array.from(document.querySelectorAll(".guide .step"));
const compactGuide = matchMedia("(max-width: 800px)");

function showMenu(open) {
  menu.setAttribute("aria-expanded", String(open));
  nav.classList.toggle("open", open);
}

// Keep the next Tab stop after the menu button inside the open navigation.
function placeNavigation() {
  const active = document.activeElement;
  const inNav = nav.contains(active);
  showMenu(false);
  if (compactGuide.matches) menu.after(nav);
  else document.querySelector("header .brand").after(nav);
  if (inNav) (compactGuide.matches ? menu : active).focus({ preventScroll: true });
  else if (!compactGuide.matches && active === menu) nav.querySelector("a").focus({ preventScroll: true });
}

placeNavigation();
compactGuide.addEventListener("change", placeNavigation);
menu.parentElement.addEventListener("focusout", (event) => {
  // CSS can hide the focused control before the media-query change is dispatched.
  if (!event.relatedTarget && nav.contains(event.target) && compactGuide.matches && menu.nextElementSibling !== nav) {
    menu.focus({ preventScroll: true });
  } else if (!event.relatedTarget && event.target === menu && !compactGuide.matches && menu.nextElementSibling === nav) {
    nav.querySelector("a").focus({ preventScroll: true });
  }
  if (!menu.parentElement.contains(event.relatedTarget)) showMenu(false);
});
menu.onclick = () => showMenu(!nav.classList.contains("open"));
document.addEventListener("click", (event) => {
  if (!menu.contains(event.target)) showMenu(false);
});
document.addEventListener("keydown", (event) => {
  if (event.key === "Escape" && nav.classList.contains("open")) {
    showMenu(false);
    menu.focus();
  }
});

function bindDialog(selector, dialog) {
  if (!dialog?.showModal) return;
  document.querySelectorAll(selector).forEach((trigger) => {
    trigger.setAttribute("aria-haspopup", "dialog");
    trigger.onclick = (event) => {
      if (trigger.matches("a") && (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey)) return;
      dialog.showModal();
      event.preventDefault();
      syncPlayback();
    };
  });
  dialog.addEventListener("close", syncPlayback);
  dialog.querySelector(".close").onclick = (event) => {
    event.preventDefault();
    dialog.close();
  };
  dialog.onclick = (event) => {
    if (event.target !== dialog) return;
    const rect = dialog.getBoundingClientRect();
    if (
      event.clientX < rect.left ||
      event.clientX > rect.right ||
      event.clientY < rect.top ||
      event.clientY > rect.bottom
    )
      dialog.close();
  };
}

bindDialog("[data-download]", document.querySelector("#download"));
bindDialog("[data-preview]", document.querySelector("#screenshot"));

function selectGuide(selected) {
  for (const button of steps) {
    const example = document.getElementById(button.getAttribute("aria-controls"));
    button.setAttribute("aria-expanded", String(button === selected));
    example.hidden = button !== selected;
    if (example.hidden) example.querySelector("video").pause();
  }
}

function linkedStep() {
  return steps.find((button) => button.parentElement.id === location.hash.slice(1));
}

function revealDemo(button) {
  const example = document.getElementById(button.getAttribute("aria-controls"));
  const video = example.querySelector("video");
  const frame = video.getBoundingClientRect();
  const row = button.getBoundingClientRect();
  if (compactGuide.matches && frame.bottom - row.top + 12 <= innerHeight) {
    if (row.top < 0 || example.getBoundingClientRect().bottom > innerHeight) {
      button.scrollIntoView({ block: "start" });
    }
  } else if (button.matches(":focus-visible")) {
    // Keep the keyboard focus outline visible while bringing as much of the video as possible into view.
    const outline = 9; // 3px outline + 5px offset, with room for pixel rounding.
    const minScroll = row.bottom + outline - innerHeight;
    const maxScroll = row.top - outline;
    if (frame.top < 0 || frame.bottom > innerHeight || minScroll > 0 || maxScroll < 0) {
      const centerVideo = (frame.top + frame.bottom - innerHeight) / 2;
      window.scrollBy({ top: Math.max(minScroll, Math.min(maxScroll, centerVideo)) });
    }
  } else if (frame.top < 0 || frame.bottom > innerHeight) {
    video.scrollIntoView({ block: "center" });
  }
}

function setupGuide() {
  guide.style.setProperty("--steps", steps.length);
  function rememberGuide(button, url = location.href, { push = false } = {}) {
    const state = { ...history.state, guide: button ? button.parentElement.id : null };
    if (push) history.pushState(state, "", url);
    else history.replaceState(state, "", url);
  }
  function initialStep() {
    const linked = linkedStep();
    if (linked) return linked;
    if (history.state && Object.prototype.hasOwnProperty.call(history.state, "guide")) {
      if (history.state.guide === null) return compactGuide.matches ? null : steps[0];
      const saved = steps.find((button) => button.parentElement.id === history.state.guide);
      if (saved) return saved;
    }
    return compactGuide.matches ? null : steps[0];
  }
  for (const button of steps) {
    button.disabled = false;
    button.onclick = () => {
      const close = compactGuide.matches && button.getAttribute("aria-expanded") === "true";
      const next = close ? null : button;
      selectGuide(next);
      const nextUrl = linkedStep() ? (close ? "#start" : "#" + button.parentElement.id) : location.href;
      rememberGuide(next, nextUrl);
      if (!close) revealDemo(button);
    };
  }
  selectGuide(initialStep());
  compactGuide.addEventListener("change", () => {
    if (!compactGuide.matches && !guide.querySelector('[aria-expanded="true"]')) selectGuide(steps[0]);
  });
  // Desktop anchors point to a row, but its video starts at the top of the list.
  function followGuideLink() {
    const button = linkedStep();
    if (!button) return;
    selectGuide(button);
    if (!compactGuide.matches) guide.scrollIntoView({ behavior: "instant" });
  }
  window.addEventListener("load", followGuideLink);
  window.addEventListener("hashchange", followGuideLink);
  window.addEventListener("popstate", () => selectGuide(initialStep()));
  document.querySelectorAll("[data-show]").forEach((link) => {
    const button = document.getElementById(link.dataset.show).querySelector(".step");
    link.href = "#" + link.dataset.show;
    link.onclick = (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      const target = compactGuide.matches ? "#" + link.dataset.show : "#start";
      selectGuide(button);
      rememberGuide(button, target, { push: location.hash !== target });
      button.focus({ preventScroll: true });
      (compactGuide.matches ? button : guide).scrollIntoView({ behavior: "instant" });
    };
  });
}

const root = document.documentElement;
const theme = document.querySelector("#theme");
const language = document.querySelector("#language");

function refreshTheme() {
  preferences.apply();
  const isDark = root.dataset.theme === "dark";
  theme.title =
    root.lang === "ja"
      ? isDark
        ? "ライトモードに切り替える"
        : "ダークモードに切り替える"
      : isDark
        ? "Switch to light mode"
        : "Switch to dark mode";
  theme.setAttribute("aria-label", theme.title);
}

function saveChoice(name, value) {
  preferences.choices[name] = value;
  try {
    localStorage.setItem("winharbor." + name, value);
  } catch {
    /* In private browsing the selection still applies until reload. */
  }
}

language.onclick = () => {
  saveChoice("language", language.hreflang);
  language.hash = location.hash;
};
theme.onclick = () => {
  saveChoice("theme", root.dataset.theme === "dark" ? "light" : "dark");
  refreshTheme();
};
preferences.dark.addEventListener("change", refreshTheme);
window.addEventListener("pageshow", (event) => {
  if (!event.persisted) return;
  preferences.reloadTheme();
  refreshTheme();
});
refreshTheme();

function setupCompatibility() {
  const field = document.getElementById("app-search");
  const empty = document.getElementById("no-records");
  // Match character widths and kana in the same way as the desktop app.
  const normalize = (text) => text.normalize("NFKC").toLowerCase()
    .replace(/[ァ-ヶ]/g, (kana) => String.fromCharCode(kana.charCodeAt(0) - 0x60));
  const task = document.getElementById("task-filter");
  const count = document.getElementById("matches");
  const entries = Array.from(document.querySelectorAll("#app-records details"), (section) => ({
    section,
    name: normalize(section.dataset.name),
    keywords: normalize(section.dataset.keywords),
    results: section.querySelectorAll("dd strong"),
  }));

  function filter(event) {
    if (event && task && location.hash.startsWith("#app-")) {
      history.replaceState({ ...history.state, comparison: null }, "", location.pathname + location.search);
    }
    const query = normalize(field.value).trim();
    const terms = query.split(/\s+/);
    const matches = [];
    let exact;
    for (const { section, name, keywords, results } of entries) {
      const verified = !task?.value || results[task.value].classList.contains("verified");
      section.hidden = !verified || !terms.every((term) => keywords.includes(term));
      section.open = false;
      if (section.hidden) continue;
      matches.push(section);
      if (name === query) exact = section;
    }
    if (count) count.value = matches.length + " / " + entries.length;
    empty.hidden = matches.length !== 0;
    if (exact) exact.open = true;
    else if (matches.length === 1) matches[0].open = true;
    if (event && task) rememberComparison();
  }

  function rememberComparison() {
    history.replaceState({ ...history.state, comparison: {
      hash: location.hash,
      query: field.value,
      task: task.value,
      open: entries.filter(({ section }) => section.open).map(({ section }) => section.id),
    } }, "");
  }

  function restoreComparison() {
    const saved = history.state?.comparison;
    if (!saved || saved.hash !== location.hash) return;
    field.value = saved.query;
    task.value = saved.task;
    filter();
    for (const { section } of entries) section.open = !section.hidden && saved.open.includes(section.id);
  }

  function revealRecord() {
    const match = entries.find(({ section }) => section.id === location.hash.slice(1));
    if (!match) return;
    field.value = "";
    task.value = "";
    filter();
    match.section.open = true;
    match.section.scrollIntoView({ behavior: "instant" });
  }

  // Pass the view once, within this tab, without sending a search to the server.
  const transferKey = "winharbor.comparison";
  if (task) {
    language.addEventListener("click", (event) => {
      if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
      rememberComparison();
      try {
        const token = crypto.randomUUID();
        sessionStorage.setItem(transferKey, JSON.stringify({
          token, path: language.pathname, view: history.state.comparison,
        }));
        language.hash = "comparison-" + token;
      } catch {
        // The language link still works when storage is disabled.
      }
    });
  }

  // A rebuilt history entry may restore the controls after the first filter.
  // A cached page already has the matching rows and any manually opened details.
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) return;
    if (task) {
      try {
        const raw = sessionStorage.getItem(transferKey);
        sessionStorage.removeItem(transferKey);
        const saved = raw && JSON.parse(raw);
        if (saved?.path === location.pathname && location.hash === "#comparison-" + saved.token &&
            typeof saved.view.query === "string" && typeof saved.view.task === "string" &&
            Array.isArray(saved.view.open)) {
          history.replaceState({ ...history.state, comparison: saved.view }, "", location.pathname + location.search + saved.view.hash);
          restoreComparison();
          return;
        }
      } catch {
        // Fall back to the normal page state.
      }
    }
    if (!field.value && !task?.value) return;
    filter();
    if (task) revealRecord();
  });
  field.addEventListener("input", filter);
  field.parentElement.hidden = false;
  filter();
  if (task) {
    task.closest(".filters").hidden = false;
    task.addEventListener("change", filter);
    // Save the view before a same-page link clears the filters. History entries
    // reached through a copied URL have no saved view and still reveal the record.
    for (const { section } of entries) {
      section.querySelector(".permalink").addEventListener("click", (event) => {
        if (event.metaKey || event.ctrlKey || event.shiftKey || event.altKey || event.button !== 0) return;
        rememberComparison();
      });
    }
    // Editing a result link removes its fragment. Back and Forward can then
    // move between two searches with the same URL, without a hashchange.
    window.addEventListener("popstate", restoreComparison);
    window.addEventListener("hashchange", () => {
      if (history.state?.comparison?.hash !== location.hash) revealRecord();
    });
    revealRecord();
  }
}

if (document.querySelector("#app-search")) setupCompatibility();

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
if (guide) setupGuide();
const players = Array.from(document.querySelectorAll(".player"), setupPlayer);

function syncPlayback() {
  players.forEach((sync) => sync());
}

function setupPlayer(container) {
  const video = container.querySelector("video");
  const button = container.querySelector(".playback");
  const errorMessage = container.querySelector(".video-error");
  let wantsPlayback = !reducedMotion.matches;
  let pausedByVisitor = false;
  let visible = false;

  function updateButton() {
    const label = video.error ? button.dataset.retry : video.paused ? button.dataset.play : button.dataset.pause;
    button.setAttribute("aria-label", label);
    button.title = label;
    button.classList.toggle("playing", !video.paused);
  }

  function sync({ fromButton = false } = {}) {
    // With native controls there is no visibility observer. An explicit retry can still start playback.
    const canPlay = wantsPlayback && (visible || fromButton);
    if (!canPlay || video.error || video.closest("[hidden]") || document.hidden || document.querySelector("dialog[open]")) {
      video.pause();
      return;
    }
    video.play().catch((error) => {
      // Switching clips cancels the previous play. Autoplay can also be blocked.
      if (error.name !== "AbortError") updateButton();
    });
  }

  button.onclick = () => {
    wantsPlayback = video.paused || !!video.error;
    pausedByVisitor = !wantsPlayback;
    if (video.error) video.load();
    sync({ fromButton: true });
  };
  video.addEventListener("play", updateButton);
  video.addEventListener("pause", updateButton);
  video.addEventListener("emptied", updateButton);
  video.addEventListener("error", () => {
    wantsPlayback = false;
    errorMessage.textContent = errorMessage.dataset.error;
    updateButton();
    button.hidden = false;
  });
  video.addEventListener("loadstart", () => {
    errorMessage.textContent = "";
    updateButton();
    button.hidden = video.controls;
  });
  reducedMotion.addEventListener("change", () => {
    wantsPlayback = !reducedMotion.matches && !pausedByVisitor;
    sync();
  });

  if ("IntersectionObserver" in window) {
    const observer = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      sync();
    });
    observer.observe(video);
    video.controls = false;
    updateButton();
    button.hidden = false;
  }
  return sync;
}

document.addEventListener("visibilitychange", syncPlayback);
root.classList.add("enhanced");
