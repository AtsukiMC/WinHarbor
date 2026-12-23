(() => {
  const byId = id => document.getElementById(id);
  const account = byId("issue-account");
  const list = byId("issue-list");
  const status = byId("issue-status");
  const more = byId("issue-more");
  const t = (ja, en) => document.documentElement.lang === "ja" ? ja : en;
  let resolved = false;
  let before;
  let generation = 0;

  function element(tag, label, action) {
    const node = document.createElement(tag);
    node.textContent = label;
    if (action) node.onclick = () => action(node);
    return node;
  }

  async function update(button, url) {
    button.disabled = true;
    try {
      const response = await fetch(url, { method: "POST", headers: {"Content-Type": "application/json"}, body: "{}" });
      if (!response.ok) throw new Error();
      await load();
    } catch {
      status.textContent = t("変更できませんでした。再読み込みしてログイン状態を確認してください。",
                             "Could not save. Reload and check your sign-in.");
      button.disabled = false;
    }
  }

  function showAccount(data) {
    account.replaceChildren();
    if (data.login) {
      account.append(element("span", "@" + data.login),
        element("button", t("ログアウト", "Sign out"), button => update(button, "/api/logout")));
    } else if (data.configured) {
      const link = element("a", t("GitHub でログイン", "Sign in with GitHub"));
      link.href = "/auth/login";
      account.append(link);
    } else {
      account.textContent = t("GitHub ログインは準備中です", "GitHub sign-in is not configured yet");
    }
  }

  function report(item, owner) {
    const row = document.createElement("details");
    row.name = "reports";
    const date = new Date((item.resolved || item.created) * 1000).toLocaleDateString(document.documentElement.lang);
    const summary = element("summary", "");
    summary.append(element("span", "#" + item.id + "  " + item.title));
    const body = element("p", item.body);
    body.append(element("small", (item.resolved ? t("解決日 ", "Resolved ") : t("報告日 ", "Reported ")) + date));
    if (owner && !item.resolved) {
      body.append(element("button", t("解決済みにする", "Mark as resolved"), button => {
        if (confirm(t("解決済みにして報告者に通知しますか？", "Resolve and notify the reporter?"))) {
          update(button, "/api/issues/" + item.id + "/resolve");
        }
      }));
    }
    row.append(summary, body);
    return row;
  }

  async function load(append = false) {
    const current = ++generation;
    if (!append) {
      list.replaceChildren();
      before = null;
    }
    status.textContent = t("読み込み中…", "Loading…");
    more.hidden = true;
    try {
      const params = new URLSearchParams({status: resolved ? "resolved" : "open"});
      if (before) params.set("before", before);
      const response = await fetch("/api/issues?" + params, {cache: "no-store", signal: AbortSignal.timeout(10000)});
      if (!response.ok) throw new Error();
      const data = await response.json();
      if (generation !== current) return;
      showAccount(data);
      for (const item of data.items) list.append(report(item, data.owner));
      before = data.items.at(-1)?.id;
      more.hidden = !data.more;
      status.textContent = list.childElementCount ? "" : resolved
        ? t("解決済みの報告はまだありません。", "No resolved reports yet.")
        : t("現在、未解決の報告はありません。", "No open reports.");
      if (new URLSearchParams(location.search).get("login") === "failed") {
        status.textContent = t("ログインを完了できませんでした。", "Sign-in was not completed.");
        history.replaceState(null, "", location.pathname + location.hash);
      }
    } catch {
      if (generation !== current) return;
      status.replaceChildren(element("button", t("報告を取得できませんでした。再試行", "Could not load reports. Retry"), () => load(append)));
    }
  }

  for (const id of ["pending", "resolved"]) {
    byId(id).onclick = () => {
      resolved = id === "resolved";
      byId("pending").setAttribute("aria-pressed", String(!resolved));
      byId("resolved").setAttribute("aria-pressed", String(resolved));
      load();
    };
  }
  more.onclick = () => load(true);
  new MutationObserver(() => load()).observe(document.documentElement, {attributes:true, attributeFilter:["lang"]});
  window.addEventListener("pageshow", () => load());
  document.querySelector('a[href="#known-issues"]').addEventListener("click", () => load());
})();
