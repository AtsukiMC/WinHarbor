const menu = document.querySelector("#menu");
const nav = document.querySelector("#links");
const guide = document.querySelector("#demo");
const steps = Array.from(document.querySelectorAll(".steps button"));
const descriptions = document.querySelectorAll(".example p");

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

function selectGuide(index) {
  const button = steps[index];
  steps.forEach((step, i) => {
    step.setAttribute("aria-pressed", String(i === index));
    descriptions[i].hidden = i !== index;
  });
  const list = button.parentElement;
  list.scrollLeft = button.offsetLeft - list.offsetLeft - 12;
  guide.setAttribute("aria-label", button.textContent.trim());
  const file = button.dataset.file;
  const suffix = "?v=" + guide.dataset.revision;
  guide.poster = "assets/" + file.slice(0, 2) + ".webp" + suffix;
  const track = guide.querySelector("track");
  if (track) track.src = "assets/" + file + ".vtt" + suffix;
  guide.src = "assets/" + file + ".mp4" + suffix;
  syncPlayback();
}
steps.forEach((button, i) => (button.onclick = () => selectGuide(i)));
document.querySelectorAll("[data-show]").forEach((link) => {
  link.href = "#start";
  link.onclick = () => selectGuide(Number(link.dataset.show));
});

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
    if (!visible || document.hidden || document.querySelector("dialog[open]") || !wantsPlayback) {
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
