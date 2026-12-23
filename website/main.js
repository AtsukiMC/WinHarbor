const menu = document.querySelector("#menu");
const nav = document.querySelector("#links");
const guide = document.querySelector(".guide");
const steps = Array.from(guide.querySelectorAll(".step"));
const compactGuide = matchMedia("(max-width: 800px)");

function showMenu(open) {
  menu.setAttribute("aria-expanded", String(open));
  nav.classList.toggle("open", open);
}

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
  if (!dialog.showModal) return;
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
  } else if (frame.top < 0 || frame.bottom > innerHeight) {
    video.scrollIntoView({ block: "center" });
  }
}

function setupGuide() {
  guide.style.setProperty("--steps", steps.length);
  for (const button of steps) {
    button.disabled = false;
    button.onclick = () => {
      const close = compactGuide.matches && button.getAttribute("aria-expanded") === "true";
      selectGuide(close ? null : button);
      if (linkedStep()) history.replaceState(null, "", close ? "#start" : "#" + button.parentElement.id);
      if (!close) revealDemo(button);
    };
  }
  selectGuide(linkedStep() || (compactGuide.matches ? null : steps[0]));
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
  document.querySelectorAll("[data-show]").forEach((link) => {
    const button = document.getElementById(link.dataset.show).querySelector(".step");
    link.href = "#start";
    link.onclick = () => {
      link.href = compactGuide.matches ? "#" + link.dataset.show : "#start";
      selectGuide(button);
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
refreshTheme();

const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
setupGuide();
const players = Array.from(document.querySelectorAll(".player"), setupPlayer);

function syncPlayback() {
  players.forEach((sync) => sync());
}

function setupPlayer(container) {
  const video = container.querySelector("video");
  const button = container.querySelector(".playback");
  let wantsPlayback = !reducedMotion.matches;
  let visible = false;

  function updateButton() {
    const label = video.paused ? button.dataset.play : button.dataset.pause;
    button.setAttribute("aria-label", label);
    button.title = label;
    button.classList.toggle("playing", !video.paused);
  }

  function sync() {
    if (!visible || video.closest("[hidden]") || document.hidden || document.querySelector("dialog[open]") || !wantsPlayback) {
      video.pause();
      return;
    }
    video.play().catch((error) => {
      // Switching clips cancels the previous play. Autoplay can also be blocked.
      if (error.name !== "AbortError") updateButton();
    });
  }

  button.onclick = () => {
    wantsPlayback = video.paused;
    sync();
  };
  video.addEventListener("play", updateButton);
  video.addEventListener("pause", updateButton);
  video.addEventListener("emptied", updateButton);
  video.addEventListener("error", () => { button.hidden = true; });
  video.addEventListener("loadstart", () => { button.hidden = video.controls; });
  reducedMotion.addEventListener("change", () => {
    if (reducedMotion.matches) wantsPlayback = false;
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
