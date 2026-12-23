if (document.documentElement.lang === "en") {
  document.querySelectorAll("[data-en]").forEach(node => node.textContent = node.dataset.en);
  document.title = document.querySelector("h1").textContent + " · WinHarbor";
}

const logout = document.querySelector("#logout");
if (logout) {
  logout.onclick = async () => {
    logout.disabled = true;
    try {
      const response = await fetch("/api/logout", {
        method: "POST", headers: {"Content-Type": "application/json"}, body: "{}",
      });
      if (!response.ok && response.status !== 401) throw new Error();
      location.replace("/login");
    } catch {
      document.querySelector('[role="alert"]').hidden = false;
      logout.disabled = false;
    }
  };
}
