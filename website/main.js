const menu = document.querySelector("#menu");
const nav = document.querySelector("#links");
const guide = document.querySelector(".example video");
const film = document.querySelector("#cinema video");
const cinema = document.querySelector("#cinema");
const download = document.querySelector("#download");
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

document.querySelectorAll("[data-download]").forEach((button) => {
  button.onclick = () => {
    download.showModal();
  };
});
document.querySelector("#watch").onclick = () => {
  cinema.showModal();
  film.play().catch(() => film.focus());
};
cinema.onclose = () => film.pause();

document.querySelectorAll("dialog").forEach((dialog) => {
  dialog.querySelector(".close").onclick = () => dialog.close();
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
});

function selectGuide(index) {
  const button = steps[index];
  steps.forEach((step, i) => {
    step.setAttribute("aria-pressed", String(i === index));
    descriptions[i].hidden = i !== index;
  });
  const list = button.parentElement;
  list.scrollLeft = button.offsetLeft - list.offsetLeft - 12;
  guide.setAttribute("aria-label", button.textContent);
  guide.poster = "assets/" + button.dataset.file.slice(0, 2) + ".webp";
  guide.src = "assets/" + button.dataset.file + ".mp4";
}
steps.forEach((button, i) => (button.onclick = () => selectGuide(i)));
document.querySelectorAll("[data-show]").forEach((link) => {
  link.onclick = () => selectGuide(Number(link.dataset.show));
});

const root = document.documentElement;
const japaneseTitle = document.title;
const meta = document.querySelector('meta[name="description"]');
const japaneseDescription = meta.content;
const strings = Array.from(document.querySelectorAll("[data-en], [data-label]"), (element) => {
  const key = element.hasAttribute("data-label") ? "aria-label" : "textContent";
  const japanese = key === "textContent" ? element.textContent : element.getAttribute(key);
  const english = element.dataset.en ?? element.dataset.label;
  return () => {
    const text = root.lang === "ja" ? japanese : english;
    if (key === "textContent") element.textContent = text;
    else element.setAttribute(key, text);
  };
});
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

function localize() {
  refreshTheme();
  strings.forEach((update) => update());
  document.title = root.lang === "ja" ? japaneseTitle : "WinHarbor — Windows apps on Linux";
  meta.content =
    root.lang === "ja"
      ? japaneseDescription
      : "Run Windows apps and games on Linux with WinHarbor, a free and open source app. Download it, get started and check compatibility.";
  document.querySelector("#language-code").textContent = root.lang.toUpperCase();
  guide.setAttribute(
    "aria-label",
    steps.find((step) => step.getAttribute("aria-pressed") === "true").textContent.trim(),
  );
  language.title = root.lang === "ja" ? "Switch to English" : "日本語に切り替える";
  language.setAttribute("aria-label", language.title);
}

function saveChoice(name, value) {
  preferences.choices[name] = value;
  try {
    const key = "winharbor." + name;
    localStorage.setItem(key, value);
  } catch {
    /* In private browsing the selection still applies until reload. */
  }
  if (name === "language") localize();
  else refreshTheme();
}

language.onclick = () => saveChoice("language", root.lang === "ja" ? "en" : "ja");
theme.onclick = () => saveChoice("theme", root.dataset.theme === "dark" ? "light" : "dark");
preferences.dark.addEventListener("change", refreshTheme);
window.addEventListener("languagechange", localize);
localize();
