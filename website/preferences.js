// Apply the browser defaults before the stylesheet loads, including on return visits.
const preferences = (() => {
  const root = document.documentElement;
  const dark = matchMedia("(prefers-color-scheme: dark)");
  const stored = (key, supported) => {
    try {
      const choice = localStorage.getItem("winharbor." + key);
      if (supported.includes(choice)) return choice;
    } catch {
      /* Storage may be disabled. Keep the choice for this page. */
    }
    return "auto";
  };
  const choices = {
    language: stored("language", ["en", "ja"]),
    theme: stored("theme", ["light", "dark"]),
  };
  function apply() {
    const languages = navigator.languages?.length ? navigator.languages : [navigator.language];
    const preferred = languages
      .map((tag) => tag.toLowerCase().split("-")[0])
      .find((language) => ["ja", "en"].includes(language));
    if (!root.hasAttribute("data-home")) {
      root.lang = choices.language === "auto" ? preferred || "en" : choices.language;
    }
    root.dataset.theme = choices.theme === "auto" ? (dark.matches ? "dark" : "light") : choices.theme;
    document.querySelector('meta[name="theme-color"]').content =
      root.dataset.theme === "dark" ? "#091629" : "#e4ebec";
  }
  // An explicit /ja or /en URL takes precedence over a saved preference.
  if (location.pathname === "/" && choices.language !== "auto" && choices.language !== root.lang) {
    location.replace("/" + choices.language + location.hash);
  }
  apply();
  return { choices, apply, dark };
})();
