// Run against a local instance of issue_service.server. See README.md.
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

async function waitForVideoPlayback(page, selector, expectedPaused, label) {
  try {
    await page.waitForFunction(
      ({ selector, expectedPaused }) => {
        const video = document.querySelector(selector);
        return Boolean(video) && video.paused === expectedPaused;
      },
      { selector, expectedPaused }
    );
  } catch (error) {
    const state = await page.evaluate(async (selector) => {
      const video = document.querySelector(selector);
      const activeStep = document.querySelector('.guide .step[aria-expanded="true"]');
      const rect = video ? video.getBoundingClientRect() : null;
      const intersection = video && "IntersectionObserver" in window
        ? await new Promise((resolve) => {
            const observer = new IntersectionObserver(([entry]) => {
              observer.disconnect();
              resolve({
                isIntersecting: entry.isIntersecting,
                intersectionRatio: entry.intersectionRatio,
                rootBounds: entry.rootBounds
                  ? {
                      top: entry.rootBounds.top,
                      right: entry.rootBounds.right,
                      bottom: entry.rootBounds.bottom,
                      left: entry.rootBounds.left,
                      width: entry.rootBounds.width,
                      height: entry.rootBounds.height,
                    }
                  : null,
              });
            });
            observer.observe(video);
          })
        : null;
      return {
        url: location.href,
        hash: location.hash,
        visibilityState: document.visibilityState,
        reducedMotion: matchMedia("(prefers-reduced-motion: reduce)").matches,
        openDialog: Boolean(document.querySelector("dialog[open]")),
        activePanel: activeStep ? activeStep.parentElement?.id || activeStep.getAttribute("aria-controls") : null,
        videoFound: Boolean(video),
        exampleHidden: video ? Boolean(video.closest("[hidden]")) : null,
        video: video
          ? {
              paused: video.paused,
              muted: video.muted,
              ended: video.ended,
              readyState: video.readyState,
              networkState: video.networkState,
              currentTime: video.currentTime,
              currentSrc: video.currentSrc,
              error: video.error ? { code: video.error.code, message: video.error.message } : null,
            }
          : null,
        rect: rect
          ? {
              top: rect.top,
              right: rect.right,
              bottom: rect.bottom,
              left: rect.left,
              width: rect.width,
              height: rect.height,
              viewportWidth: innerWidth,
              viewportHeight: innerHeight,
            }
          : null,
        intersection,
      };
    }, selector);
    const detail = new Error(
      `${label} (expected ${selector}.paused === ${expectedPaused}): ${JSON.stringify(state)}`
    );
    detail.cause = error;
    throw detail;
  }
}

async function check(browser, origin) {
  const failures = [];
  const page = await browser.newPage({ locale: "en-US", reducedMotion: "reduce" });
  page.setDefaultTimeout(5000);
  page.on("pageerror", (error) => failures.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 400) failures.push(response.url());
  });
  await page.goto(origin + "/");
  assert.equal(await page.locator("html").getAttribute("lang"), "en");
  const app = JSON.parse(await page.locator('script[type="application/ld+json"]').textContent());
  assert.equal(app.name, "WinHarbor");
  assert.equal(app.url, origin + "/en");
  assert.ok(app.downloadUrl.endsWith("/tag/v" + app.softwareVersion));
  assert.equal(await page.locator("#compatibility a").filter({ hasText: "Share your test" }).count(), 1);
  for (const width of [320, 851, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    for (const language of ["ja", "en"]) {
      await page.click("#language");
      await page.waitForURL(origin + "/" + language);
      assert.equal(await page.locator("html").getAttribute("lang"), language);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      const search = page.locator("#app-search");
      const visible = page.locator("#app-records details:visible");
      const initial = await visible.count();
      const count = page.getByRole("status").and(page.locator("#matches"));
      const checkCount = async () => {
        assert.equal(await count.textContent(), (await visible.count()) + " / " + initial);
        assert.equal(await search.evaluate((field) => field === document.activeElement), true);
      };
      assert.ok(initial >= 13);
      await search.fill("ＤＩＳＣＯＲＤ 1.0.9274");
      assert.equal(await visible.count(), 1);
      await checkCount();
      const field = await search.boundingBox();
      assert.ok((await count.boundingBox()).y >= field.y + field.height + 8,
        "The search focus outline should not overlap the result count");
      assert.ok(await visible.evaluate((entry) => entry.open));
      assert.equal(await visible.locator("dt").count(), 6);
      assert.equal(await visible.locator("dd .verified").count(), 2);
      assert.equal(await visible.locator("dd .untested").count(), 4);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      for (const [extension, name] of [["pdf", "SumatraPDF"], ["xlsx", "LibreOffice"]]) {
        await search.fill(extension);
        const matches = await visible.locator("summary").allTextContents();
        assert.ok(matches.some((entry) => entry.includes(name)));
        await search.fill("." + extension);
        assert.deepEqual(await visible.locator("summary").allTextContents(), matches);
      }
      await search.fill("ＳＵＰＥＲＴＵＸ");
      assert.ok(await visible.count() > 1);
      await checkCount();
      assert.equal(await page.locator("#app-records details[open] summary span").textContent(), "SuperTux");
      await search.fill("さくら");
      assert.ok(await visible.evaluate((entry) => entry.textContent.includes("2.4.3")));
      await search.fill("<unknown>");
      assert.equal(await visible.count(), 0);
      assert.ok(await page.isVisible("#no-records"));
      await checkCount();
      await search.fill("");
      assert.equal(await visible.count(), initial);
      await checkCount();
      assert.ok(!(await page.isVisible("#no-records")));
      const preview = page.locator("[data-preview]");
      await preview.click();
      const image = page.locator("#screenshot img");
      await image.evaluate((img) => img.decode());
      assert.equal(await image.getAttribute("src"), await preview.locator("img").getAttribute("src"));
      assert.equal(page.url(), origin + "/" + language);
      if (width === 320) await page.click("#screenshot .close");
      else if (width === 851) await page.keyboard.press("Escape");
      else await page.mouse.click(4, 4);
      await page.waitForSelector("#screenshot", { state: "hidden" });
      assert.ok(await preview.evaluate((link) => link === document.activeElement));
      await page.click(".hero [data-download]");
      assert.equal(await page.locator("dialog[open] .packages a").count(), 4);
      await page.keyboard.press("Escape");
    }
  }
  await page.click("#theme");
  assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
  const demos = {
    setup: "01-setup", zip: "02-zip", editor: "03-editor", "file-sets": "file-sets",
    folders: "folders", games: "04-games", running: "running", support: "05-support",
  };
  assert.equal(await page.locator("#start .step").count(), Object.keys(demos).length);
  await page.locator('[data-show="file-sets"]').press("Enter");
  await page.waitForURL(origin + "/en#start");
  assert.ok(await page.isVisible("#file-sets .step:focus"));
  assert.ok(await page.isVisible("#file-sets-demo"));
  await page.reload();
  assert.equal(await page.locator("#file-sets .step").getAttribute("aria-expanded"), "true");
  assert.ok(await page.isVisible("#file-sets-demo"));
  await page.click('[data-show="games"]');
  await page.waitForURL(origin + "/en#start");
  assert.ok(await page.isVisible("#games-demo"));
  // Feature card links keep their target guide hash for new tabs and copied links.
  const gamesHref = await page.locator('[data-show="games"]').getAttribute("href");
  assert.equal(gamesHref, "#games");
  const copiedPage = await browser.newPage({ reducedMotion: "reduce" });
  try {
    await copiedPage.goto(origin + "/en" + gamesHref);
    assert.equal(await copiedPage.locator("#games .step").getAttribute("aria-expanded"), "true");
    assert.ok(await copiedPage.isVisible("#games-demo"));
  } finally {
    await copiedPage.close();
  }
  // A direct guide link takes priority over saved history state.
  await page.goto(origin + "/en#file-sets");
  assert.equal(await page.locator("#file-sets .step").getAttribute("aria-expanded"), "true");
  assert.ok(await page.isVisible("#file-sets-demo"));
  // Selected regular step survives tutorial navigation and Back without a guide hash.
  await page.goto(origin + "/en");
  await page.click("#editor .step");
  assert.equal(await page.locator("#editor .step").getAttribute("aria-expanded"), "true");
  await page.click("#editor-example .tutorial-link");
  await page.waitForURL(origin + "/en/guides/open-with");
  await page.goBack();
  await page.waitForURL(origin + "/en");
  assert.equal(await page.locator("#editor .step").getAttribute("aria-expanded"), "true");
  assert.ok(await page.isVisible("#editor-demo"));
  for (const [slug, file] of Object.entries(demos)) {
    const step = page.locator("#" + slug + " .step");
    await step.click();
    const video = page.locator("#" + slug + "-demo");
    const playback = page.locator('[aria-controls="' + slug + '-demo"]');
    assert.equal(await step.getAttribute("aria-expanded"), "true");
    assert.equal(await page.locator(".example p:visible").count(), 1);
    assert.ok(await video.evaluate((v) => v.paused && v.muted && v.loop && !v.controls));
    await playback.click();
    await page.waitForFunction(({ slug, file }) => {
      const demo = document.getElementById(slug + "-demo");
      const track = demo.textTracks[0];
      const suffix = "?v=" + demo.dataset.revision;
      const poster = /^0\d-/.test(file) ? file.slice(0, 2) : file;
      return demo.currentSrc.endsWith(file + ".mp4" + suffix) && demo.currentTime > 0 &&
        demo.poster.endsWith(poster + ".webp" + suffix) &&
        demo.querySelector("track").src.endsWith(file + ".vtt" + suffix) &&
        demo.videoWidth === 1280 && demo.videoHeight === 720 &&
        !demo.paused && demo.muted && track.mode === "showing" && track.cues?.length > 0 &&
        track.cues[0].startTime === 0 &&
        Math.abs(track.cues[track.cues.length - 1].endTime - demo.duration) < 0.05;
    }, { slug, file });
    await playback.click();
    assert.ok(await video.evaluate((v) => v.paused));
  }
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(origin + "/ja#file-sets", { waitUntil: "load" });
  await page.waitForFunction(() => {
    const step = document.querySelector("#file-sets .step");
    return !matchMedia("(prefers-reduced-motion: reduce)").matches &&
      step?.getAttribute("aria-expanded") === "true" &&
      !document.querySelector("#file-sets-demo")?.closest("[hidden]");
  });
  await page.locator("#file-sets-demo").scrollIntoViewIfNeeded();
  await waitForVideoPlayback(page, "#file-sets-demo", false, "File set demo did not autoplay after opening /ja#file-sets");
  await page.click("#folders .step");
  await waitForVideoPlayback(page, "#folders-demo", false, "Folders demo did not autoplay after selecting its step");
  assert.ok(await page.locator("#file-sets-demo").evaluate((v) => v.paused));
  await page.locator("header").scrollIntoViewIfNeeded();
  await waitForVideoPlayback(page, "#folders-demo", true, "Folders demo did not pause outside the viewport");
  await page.locator("#folders-demo").scrollIntoViewIfNeeded();
  await waitForVideoPlayback(page, "#folders-demo", false, "Folders demo did not resume in the viewport");
  await page.emulateMedia({ reducedMotion: "reduce" });
  await waitForVideoPlayback(page, "#folders-demo", true, "Folders demo did not pause under reduced motion");
  await page.locator("#faq summary").first().click();
  await page.locator("#faq summary").last().click();
  assert.equal(await page.locator("#faq details[open]").count(), 1);
  assert.deepEqual(failures, []);

  const phone = await browser.newPage({
    viewport: { width: 360, height: 780 }, hasTouch: true, reducedMotion: "reduce",
  });
  phone.setDefaultTimeout(5000);
  await phone.goto(origin + "/ja#start");
  assert.equal(await phone.locator(".example:visible").count(), 0);
  for (const slug of Object.keys(demos)) {
    await phone.tap("#" + slug + " .step");
    assert.equal(await phone.locator(".example:visible").count(), 1);
    assert.ok(await phone.locator("#" + slug).evaluate((heading) => {
      const rect = heading.getBoundingClientRect();
      const panel = heading.nextElementSibling.getBoundingClientRect();
      return rect.left >= 0 && rect.right <= innerWidth && rect.top >= -1 &&
        Math.abs(rect.bottom - panel.top) < 1 && panel.width <= innerWidth;
    }));
  }
  await phone.tap("#support .step");
  assert.equal(await phone.locator(".example:visible").count(), 0);
  await phone.tap("#editor .step");
  await phone.tap("#editor-example .tutorial-link");
  await phone.waitForURL(origin + "/ja/guides/open-with");
  await phone.goBack();
  await phone.waitForURL(origin + "/ja#start");
  assert.equal(await phone.locator("#editor .step").getAttribute("aria-expanded"), "true");
  assert.ok(await phone.isVisible("#editor-demo"));
  await phone.tap("#editor .step");
  await phone.reload();
  assert.equal(await phone.locator(".example:visible").count(), 0);
  await phone.tap('[data-show="editor"]');
  await phone.waitForURL(origin + "/ja#editor");
  assert.ok(await phone.isVisible("#editor-demo"));
  await phone.setViewportSize({ width: 1024, height: 768 });
  await phone.waitForFunction(() => {
    const step = document.querySelector("#editor").getBoundingClientRect();
    return document.querySelector("#editor-demo").getBoundingClientRect().left > step.right;
  });
  for (const width of [844, 740]) {
    await phone.setViewportSize({ width, height: 390 });
    const slug = width === 844 ? "support" : "running";
    await phone.locator("#" + slug).evaluate((row) => row.scrollIntoView({ block: "center" }));
    await phone.tap("#" + slug + " .step");
    assert.ok(await phone.locator("#" + slug + "-demo").evaluate((video) => {
      const rect = video.getBoundingClientRect();
      return rect.top >= 0 && rect.bottom <= innerHeight && rect.height > 0;
    }), "The selected video should fit in landscape at width " + width);
  }
  await phone.close();

  const basic = await browser.newPage({ javaScriptEnabled: false });
  await basic.goto(origin + "/ja");
  assert.equal(await basic.locator("html").getAttribute("lang"), "ja");
  assert.equal(await basic.locator("video[controls]:visible").count(), Object.keys(demos).length);
  assert.ok(!(await basic.isVisible("#app-search")));
  await basic.locator("#app-records summary").first().click();
  await basic.waitForSelector("#app-records dt:visible");
  assert.equal(await basic.locator("#app-records dt:visible").count(), 6);
  await basic.click("[data-preview]");
  await basic.waitForSelector("#screenshot[open]");
  assert.equal(basic.url(), origin + "/ja");
  await basic.click("#screenshot .close");
  await basic.waitForSelector("#screenshot", { state: "hidden" });
  const download = basic.locator(".hero [data-download]");
  assert.ok(await download.isVisible());
  assert.equal(await download.getAttribute("href"), "https://github.com/AtsukiMC/WinHarbor/releases/latest");
  await basic.click("#language");
  await basic.waitForURL(origin + "/en");
  assert.equal(await basic.locator("html").getAttribute("lang"), "en");
  for (const width of [320, 390]) {
    await basic.setViewportSize({ width, height: 800 });
    for (const language of ["ja", "en"]) {
      await basic.goto(origin + "/" + language);
      assert.ok(await basic.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
      assert.ok(await basic.locator("#menu").isHidden());
      for (const href of ["#features", "#start", "#compatibility", "#faq"]) {
        const link = basic.locator(`#links a[href="${href}"]`);
        assert.ok(await link.isVisible(), `${href} should be visible without JS at ${width}px (${language})`);
      }
      await basic.locator("#links a").first().focus();
      assert.ok(await basic.locator("#links a").first().evaluate((el) => el === document.activeElement));
    }
  }
}

async function checkGuideVideoRetry(browser, origin) {
  for (const width of [320, 1440]) {
    for (const [lang, retryLabel, errorText] of [
      ["en", "Retry demo", "The video could not load."],
      ["ja", "動画を再試行", "動画を読み込めませんでした。"],
    ]) {
      const page = await browser.newPage({ reducedMotion: "reduce", viewport: { width, height: 820 } });
      try {
        page.setDefaultTimeout(6000);
        let requests = 0;
        let navigations = 0;
        page.on("framenavigated", frame => { if (frame === page.mainFrame()) navigations++; });
        await page.route("**/assets/*.mp4?*", route => {
          requests++;
          return requests === 1 ? route.abort("failed") : route.continue();
        });
        const url = origin + "/" + lang + "/guides/run-exe";
        await page.goto(url);
        const video = page.locator(".player video");
        const playback = page.locator(".playback");
        await video.scrollIntoViewIfNeeded();
        assert.ok(await video.evaluate(v => v.paused && !v.controls));
        await playback.click();
        await page.waitForFunction(() => document.querySelector(".player video").error !== null);
        assert.ok(await playback.isVisible(), "Retry must remain visible after a network error");
        assert.equal(await playback.getAttribute("aria-label"), retryLabel);
        assert.ok((await page.locator(".video-error").textContent()).includes(errorText));
        await playback.focus();
        await page.keyboard.press("Enter");
        await page.waitForFunction(() => document.querySelector(".player video").currentTime > 0);
        assert.equal(page.url(), url);
        assert.equal(navigations, 1, "Retry should not reload the page");
        assert.ok(requests >= 2);
        assert.equal(await page.locator(".video-error").textContent(), "");
        assert.ok(await video.evaluate(v => !v.paused && !v.controls && !v.error));
        await playback.click();
        assert.ok(await video.evaluate(v => v.paused));
        await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
        await page.waitForFunction(() => document.querySelector(".player video").getBoundingClientRect().bottom < 0);
        await video.scrollIntoViewIfNeeded();
        assert.ok(await video.evaluate(v => v.paused), "Manual pause should survive visibility changes");
      } finally {
        await page.close();
      }
    }
  }
}

async function checkNativeVideoRetry(browser, origin) {
  const page = await browser.newPage({ reducedMotion: "reduce" });
  try {
    page.setDefaultTimeout(6000);
    await page.addInitScript(() => { delete window.IntersectionObserver; });
    let requests = 0;
    await page.route("**/assets/*.mp4?*", route => ++requests < 3 ? route.abort("failed") : route.continue());
    await page.goto(origin + "/en/guides/run-exe");
    const video = page.locator(".player video");
    const retry = page.locator(".playback");
    assert.ok(await video.evaluate(v => v.controls && v.paused));
    await assert.rejects(video.evaluate(v => v.play()));
    for (let attempt = 1; attempt <= 2; attempt++) {
      await page.waitForFunction(() => document.querySelector(".player video").error !== null);
      assert.equal(requests, attempt);
      await retry.click();
    }
    await page.waitForFunction(() => document.querySelector(".player video").currentTime > 0);
    assert.ok(await video.evaluate(v => v.controls && !v.error && !v.paused));
    assert.ok(await retry.isHidden());
    assert.equal(await page.locator(".video-error").textContent(), "");
  } finally {
    await page.close();
  }
}

async function checkMotionPreference(browser, origin) {
  for (const lang of ["en", "ja"]) {
    const page = await browser.newPage({ reducedMotion: "reduce" });
    try {
      page.setDefaultTimeout(6000);
      await page.goto(origin + "/" + lang + "/guides/open-with");
      const video = page.locator(".player video");
      const playback = page.locator(".playback");
      // Wait for the page to handle each change before checking the player.
      const setMotion = async (reducedMotion) => {
        await page.evaluate(() => {
          window.motionChanged = new Promise((resolve) => matchMedia("(prefers-reduced-motion: reduce)")
            .addEventListener("change", () => resolve(), { once: true }));
        });
        await page.emulateMedia({ reducedMotion });
        await page.evaluate(() => window.motionChanged);
      };
      const playing = () => page.waitForFunction(() => {
        const demo = document.querySelector(".player video");
        return !demo.paused && demo.currentTime > 0;
      });
      const paused = () => video.evaluate((v) => v.paused);

      await video.scrollIntoViewIfNeeded();
      assert.ok(await paused());
      await setMotion("no-preference");
      await playing();
      await setMotion("reduce");
      assert.ok(await paused(), "Reduced motion should stop autoplay");
      await setMotion("no-preference");
      await playing();

      await page.click(".tutorial [data-download]");
      await setMotion("reduce");
      await setMotion("no-preference");
      assert.ok(await paused(), "An obscured clip should stay paused");
      await page.keyboard.press("Escape");
      await playing();

      await playback.click();
      assert.ok(await paused());
      await setMotion("reduce");
      await setMotion("no-preference");
      assert.ok(await paused(), "A deliberate pause should survive preference changes");

      await playback.click();
      await playing();
      await setMotion("reduce");
      await setMotion("no-preference");
      await playing();
    } finally {
      await page.close();
    }
  }
}

async function checkGuides(browser, origin) {
  await checkGuideVideoRetry(browser, origin);
  await checkNativeVideoRetry(browser, origin);
  await checkMotionPreference(browser, origin);
  const page = await browser.newPage({ reducedMotion: "reduce" });
  const failures = [];
  page.setDefaultTimeout(6000);
  page.on("pageerror", error => failures.push(error.message));
  page.on("response", response => {
    if (response.status() >= 400) failures.push(response.url());
  });
  for (const width of [320, 851, 1440]) {
    await page.setViewportSize({ width, height: 820 });
    for (const topic of ["run-exe", "open-with", "file-sets"]) {
      await page.goto(origin + "/ja/guides/" + topic);
      for (const lang of ["ja", "en"]) {
        if (lang === "en") {
          await page.click("#language");
          await page.waitForURL(origin + "/en/guides/" + topic);
        }
        assert.equal(await page.locator(".walkthrough li").count(), 3);
        assert.equal(await page.locator(".samples a[download]").count(), topic === "run-exe" ? 0 : 2);
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
        await page.locator(".player video").scrollIntoViewIfNeeded();
        await page.click(".playback");
        await page.waitForFunction(() => document.querySelector("video").currentTime > 0);
        await page.click(".tutorial [data-download]");
        assert.equal(await page.locator("#download[open] .packages a").count(), 4);
        assert.ok(await page.locator("video").evaluate(video => video.paused && video.muted));
        await page.keyboard.press("Escape");
      }
    }
  }
  await page.click(".return");
  await page.waitForURL(origin + "/en#start");
  await page.click("#editor .step");
  await page.click("#editor-example .tutorial-link");
  await page.waitForURL(origin + "/en/guides/open-with");
  assert.deepEqual(failures, []);
  await page.close();

  const basic = await browser.newPage({ javaScriptEnabled: false });
  await basic.goto(origin + "/ja/guides/file-sets");
  assert.ok(await basic.isVisible("video[controls]"));
  assert.ok(await basic.isVisible(".samples [download]"));
  await basic.click("#language");
  await basic.waitForURL(origin + "/en/guides/file-sets");
  await basic.close();
}

async function checkComparison(browser, origin) {
  const page = await browser.newPage({ reducedMotion: "reduce" });
  page.setDefaultTimeout(6000);
  const failures = [];
  page.on("pageerror", (error) => failures.push(error.message));
  const visible = page.locator(".matrix details:visible");
  const field = page.locator("#app-search");
  const task = page.locator("#task-filter");
  for (const lang of ["en", "ja"]) {
    await page.goto(origin + "/" + lang + "/compatibility");
    const total = await visible.count();
    assert.ok(total > 0);
    for (const width of [320, 851, 1070, 1440]) {
      await page.setViewportSize({ width, height: 850 });
      await page.emulateMedia({ colorScheme: width < 900 ? "dark" : "light" });
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
    }
    await field.fill("openttd");
    assert.ok(await visible.count() > 1);
    assert.deepEqual(await visible.evaluateAll((rows) => rows.filter((row) => row.open).map((row) => row.id)),
      ["app-openttd"]);
    await field.fill("SuperTux");
    await task.selectOption("4");
    assert.ok(await page.isVisible("#app-openttd[open]"));
    assert.ok(!(await page.isVisible("#app-supertux")));
    await field.fill("");
    // For every operation, compare the filter against the detailed test notes.
    for (let i = 0; i < 6; ++i) {
      const expected = await page.locator(".matrix details").evaluateAll((rows, index) =>
        rows.filter((row) => row.querySelectorAll("dd strong")[index].classList.contains("verified"))
          .map((row) => row.id), i);
      await task.selectOption(String(i));
      assert.deepEqual(await visible.evaluateAll((rows) => rows.map((row) => row.id)), expected);
      assert.equal(await page.locator("#matches").textContent(), expected.length + " / " + total);
      assert.equal(await page.isVisible("#no-records"), expected.length === 0);
    }
    await task.selectOption("4");
    await field.fill("ＸＬＳＸ");
    assert.ok(await page.isVisible("#app-libreoffice[open]"));
    await field.fill("nonexistent example");
    assert.ok(await page.isVisible("#no-records"));
    await task.selectOption("");
    await field.fill("");
    assert.equal(await visible.count(), total);
  }

  await page.goto(origin + "/en#compatibility");
  await field.fill("Notepad++");
  await page.click("#app-records details[open] .permalink");
  await page.waitForURL(origin + "/en/compatibility#app-notepad-plus-plus");
  await page.reload();
  assert.ok(await page.isVisible("#app-notepad-plus-plus[open] dd"));
  await page.click("#language");
  await page.waitForURL(origin + "/ja/compatibility#app-notepad-plus-plus");
  assert.ok(await page.isVisible("#app-notepad-plus-plus[open] dd"));
  await field.fill("さくらえでぃた");
  await page.waitForURL(origin + "/ja/compatibility");
  assert.ok(await page.isVisible("#app-sakura-editor[open] dd"));

  // A rebuilt history entry can restore form values after the initial filtering.
  const state = () => page.evaluate(() => ({
    search: document.querySelector("#app-search").value,
    task: document.querySelector("#task-filter")?.value,
    matches: document.querySelector("#matches")?.value,
    empty: !document.querySelector("#no-records").hidden,
    rows: Array.from(document.querySelectorAll("#app-records details:not([hidden])"),
      (row) => [row.dataset.name, row.open]),
  }));
  for (const lang of ["en", "ja"]) {
    const path = "/" + lang + "/compatibility";
    await page.goto(origin + path);
    await field.fill("Notepad++");
    await task.selectOption("4");
    const before = await state();
    assert.deepEqual(before.rows, [["Notepad++", true]]);
    await page.click("#app-notepad-plus-plus .permalink");
    await page.waitForURL(origin + path + "#app-notepad-plus-plus");
    assert.ok(await page.isVisible("#app-notepad-plus-plus[open] dd"));
    await page.goBack();
    await page.waitForURL(origin + path);
    await page.waitForFunction(() => document.querySelector("#app-search").value === "Notepad++");
    assert.deepEqual(await state(), before);
    await field.fill("nonexistent example");
    const edited = await state();
    await page.goForward();
    assert.ok(await page.isVisible("#app-notepad-plus-plus[open] dd"));
    await page.goBack();
    await page.waitForFunction(() => document.querySelector("#app-search").value === "nonexistent example");
    assert.deepEqual(await state(), edited);
    await field.fill("nonexistent example");
    await page.goto(origin + path + "#app-notepad-plus-plus");
    assert.ok(await page.isVisible("#app-notepad-plus-plus[open] dd"));
    assert.equal(await field.inputValue(), "");
    assert.equal(await task.inputValue(), "");

    // Search again from a permalink. Both history entries now have the same URL.
    await field.fill("Discord");
    const second = await state();
    assert.equal(page.url(), origin + path);
    await page.goBack();
    assert.deepEqual(await state(), edited);
    await page.goForward();
    assert.deepEqual(await state(), second);
  }
  for (const [path, link, query, operation] of [
    ["/en", "/en/compatibility", "Notepad++"],
    ["/ja", "/ja/compatibility", "nonexistent example"],
    ["/en/compatibility", "/en/guides/open-with", "Notepad++", "4"],
    ["/ja/compatibility", "/ja/guides/open-with", "nonexistent example", ""],
    ["/en/compatibility", "/en/guides/open-with", "", "4"],
  ]) {
    await page.goto(origin + path);
    await field.fill(query);
    if (operation) await task.selectOption(operation);
    const before = await state();
    if (query === "Notepad++") assert.deepEqual(before.rows, [["Notepad++", true]]);
    if (query === "nonexistent example") assert.ok(before.empty);
    await page.click(`a[href="${link}"]`);
    await page.goBack();
    assert.equal(page.url(), origin + path);
    assert.deepEqual(await state(), before);
  }
  assert.deepEqual(failures, []);
  await page.close();

  const basic = await browser.newPage({ javaScriptEnabled: false });
  await basic.goto(origin + "/ja/compatibility");
  assert.ok(await basic.isHidden("#task-filter"));
  await basic.click("#app-libreoffice summary");
  await basic.waitForSelector("#app-libreoffice[open] dd", { state: "visible", timeout: 5000 });
  await basic.close();
}

async function checkDownload(browser, origin) {
  const page = await browser.newPage({
    viewport: { width: 740, height: 320 }, hasTouch: true, reducedMotion: "reduce",
  });
  page.setDefaultTimeout(5000);
  const failures = [];
  page.on("pageerror", (error) => failures.push(error.message));
  page.on("response", (response) => {
    if (response.status() >= 400) failures.push(response.url());
  });
  const checkClose = async () => {
    const state = await page.evaluate(() => {
      const dialog = document.querySelector("#download");
      const body = dialog.querySelector(".download-body");
      const close = dialog.querySelector(".close");
      const c = close.getBoundingClientRect();
      const view = body.getBoundingClientRect();
      const hit = (a, b) => a.left < b.right && a.right > b.left && a.top < b.bottom && a.bottom > b.top;
      const overlap = (r) => hit(c, {
        left: Math.max(r.left, view.left), right: Math.min(r.right, view.right),
        top: Math.max(r.top, view.top), bottom: Math.min(r.bottom, view.bottom),
      });
      const ring = (r) => ({ left: r.left - 8, right: r.right + 8, top: r.top - 8, bottom: r.bottom + 8 });
      const active = dialog.contains(document.activeElement) && document.activeElement !== close
        ? document.activeElement.getBoundingClientRect() : null;
      const outline = active && ring(active);
      return {
        visibleFocus: !outline || (outline.top >= view.top && outline.bottom <= view.bottom &&
          outline.left >= view.left && outline.right <= view.right),
        inView: c.top >= 0 && c.bottom <= innerHeight && c.left >= 0 && c.right <= innerWidth,
        clearLinks: !Array.from(dialog.querySelectorAll("a")).some((link) => overlap(ring(link.getBoundingClientRect()))),
        clearFocus: !active || !overlap(ring(active)),
      };
    });
    assert.ok(state.inView, "The close button should stay in view");
    assert.ok(state.clearLinks, "The close button should not cover links");
    assert.ok(state.visibleFocus, "The scroll area should show the entire focus outline");
    assert.ok(state.clearFocus, "The close button should not cover the focus indicator");
  };
  for (const language of ["ja", "en"]) {
    await page.goto(origin + "/" + language);
    const opener = page.locator(".hero [data-download]");
    await opener.click();
    await page.waitForSelector("#download[open]");
    await checkClose();
    for (let i = 0; i < 5; i++) {
      await page.keyboard.press("Tab");
      await checkClose();
    }
    assert.ok(await page.evaluate(() => document.activeElement.textContent.includes(".tar.gz")));
    assert.ok(await page.locator("#download .download-body").evaluate((el) => el.scrollTop > 0));
    await page.keyboard.press("Tab");
    assert.ok(await page.locator("#download .more").evaluate(link => link === document.activeElement));
    await checkClose();
    await page.keyboard.press("Escape");
    await page.waitForSelector("#download", { state: "hidden" });
    assert.ok(await opener.evaluate((link) => link === document.activeElement));
    await opener.click();
    await page.locator("#download .download-body").evaluate((el) => { el.scrollTop = el.scrollHeight; });
    await checkClose();
    await page.tap("#download .close");
    await page.waitForSelector("#download", { state: "hidden" });
    assert.ok(!(await page.isVisible("#download")));
    assert.ok(await opener.evaluate((link) => link === document.activeElement));
  }
  assert.deepEqual(failures, []);
  await page.close();
}

async function checkNavigation(browser, origin) {
  const page = await browser.newPage({ reducedMotion: "reduce" });
  const menu = page.locator("#menu");
  const tabThroughLinks = async () => {
    for (const hash of ["#features", "#start", "#compatibility", "#faq"]) {
      await page.keyboard.press("Tab");
      assert.equal(await page.evaluate(() => document.querySelector("#links a:focus-visible")?.hash), hash);
    }
  };
  page.setDefaultTimeout(5000);
  for (const language of ["ja", "en"]) {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto(origin + "/" + language);
    await menu.press("Enter");
    assert.equal(await menu.getAttribute("aria-expanded"), "true");
    await tabThroughLinks();
    await page.keyboard.press("Escape");
    assert.equal(await menu.getAttribute("aria-expanded"), "false");
    assert.ok(await page.isHidden("#links"));
    assert.ok(await page.isVisible("#menu:focus"));

    await page.keyboard.press("Enter");
    await page.locator("#links a").last().focus();
    await page.keyboard.press("Tab");
    assert.ok(await page.isVisible(".hero [data-download]:focus"));
    assert.equal(await menu.getAttribute("aria-expanded"), "false");

    for (const open of [false, true]) {
      await page.setViewportSize({ width: 800, height: 844 });
      await page.waitForSelector("#menu + #links", { state: "attached" });
      await menu.focus();
      if (open) await page.keyboard.press("Enter");
      assert.equal(await menu.getAttribute("aria-expanded"), String(open));
      await page.setViewportSize({ width: 801, height: 844 });
      await page.waitForSelector("header .brand + #links");
      assert.ok(await menu.isHidden());
      assert.ok(await page.isVisible('#links a[href$="#features"]:focus'));
      assert.equal(await menu.getAttribute("aria-expanded"), "false");
      await page.keyboard.press("Tab");
      assert.ok(await page.isVisible('#links a[href$="#start"]:focus'));
    }

    await page.setViewportSize({ width: 800, height: 844 });
    await page.waitForSelector("#menu + #links", { state: "attached" });
    const download = page.locator(".hero [data-download]");
    await download.focus();
    await page.setViewportSize({ width: 801, height: 844 });
    await page.waitForSelector("header .brand + #links");
    assert.ok(await download.evaluate(link => link === document.activeElement));

    await page.setViewportSize({ width: 800, height: 844 });
    await page.waitForSelector("#menu + #links", { state: "attached" });
    await menu.press("Enter");
    await page.keyboard.press("Tab");
    await page.keyboard.press("Tab");
    const guide = page.locator('#links a[href$="#start"]');
    assert.ok(await guide.evaluate(link => link === document.activeElement));
    await page.setViewportSize({ width: 801, height: 844 });
    await page.waitForSelector("header .brand + #links");
    assert.ok(await menu.isHidden());
    assert.ok(await guide.evaluate(link => link === document.activeElement));
    await page.keyboard.press("Tab");
    assert.ok(await page.isVisible('#links a[href$="#compatibility"]:focus'));
    await page.focus("header .brand");
    await tabThroughLinks();

    await page.setViewportSize({ width: 800, height: 844 });
    await page.waitForSelector("#menu:focus");
    assert.ok(await page.isHidden("#links"));
    assert.equal(await menu.getAttribute("aria-expanded"), "false");
  }
  await page.close();
}

async function checkGuideFocus(browser, origin) {
  for (const language of ["en", "ja"]) {
    for (const width of [844, 740]) {
      const page = await browser.newPage({ viewport: { width, height: 390 }, reducedMotion: "reduce" });
      page.setDefaultTimeout(5000);
      await page.goto(origin + "/" + language + "#start");
      const step = page.locator("#support .step");
      for (let i = 0; i < 30 && !(await step.evaluate(button => button === document.activeElement)); i++) {
        await page.keyboard.press("Tab");
      }
      assert.ok(await step.evaluate(button => button.matches(":focus-visible")));
      await page.keyboard.press("Enter");
      assert.equal(await step.getAttribute("aria-expanded"), "true");
      const rect = await step.evaluate(button => {
        const { top, bottom } = button.getBoundingClientRect();
        return { top, bottom, viewport: innerHeight, focused: button === document.activeElement };
      });
      assert.ok(rect.focused && rect.top >= 8 && rect.bottom <= rect.viewport - 8,
        language + " at " + width + ": focused guide control should remain in view (" + JSON.stringify(rect) + ")");
      assert.ok(await page.locator("#support-demo").evaluate(video => {
        const rect = video.getBoundingClientRect();
        return rect.height > 0 && rect.top < innerHeight && rect.bottom > 0;
      }), "The selected video should be at least partly visible");
      await page.keyboard.press("Tab");
      assert.ok(await page.evaluate(() => document.activeElement?.matches(":focus-visible") &&
        document.activeElement !== document.querySelector("#support .step")));
      await page.close();

      const touch = await browser.newPage({
        viewport: { width, height: 390 }, hasTouch: true, reducedMotion: "reduce",
      });
      await touch.goto(origin + "/" + language + "#start");
      await touch.tap("#support .step");
      assert.ok(await touch.locator("#support-demo").evaluate(video => {
        const rect = video.getBoundingClientRect();
        return rect.top >= 0 && rect.bottom <= innerHeight && rect.height > 0;
      }), language + " at " + width + ": the video should still fit after a touch");
      await touch.close();
    }
  }
}

// A page from the back/forward cache keeps its scripts, so it has to look up a theme chosen elsewhere.
async function checkCachedTheme(origin) {
  const browser = await chromium.launch({
    executablePath: process.env.CHROME,
    ignoreDefaultArgs: ["--disable-back-forward-cache"],
  });
  try {
    const page = await browser.newPage({ colorScheme: "light", reducedMotion: "reduce" });
    page.setDefaultTimeout(5000);
    const theme = () => page.locator("html").getAttribute("data-theme");
    const color = () => page.locator('meta[name="theme-color"]').getAttribute("content");
    await page.goto(origin + "/en");
    assert.equal(await theme(), "light");
    const light = await color();
    await page.locator("#app-search").fill("Notepad++");
    await page.evaluate(() => {
      window.addEventListener("pageshow", (event) => { window.restored = event.persisted; });
    });
    await page.click('a[href="/en/compatibility"]');
    await page.waitForURL(origin + "/en/compatibility");
    await page.click("#theme");
    const dark = await color();
    assert.notEqual(dark, light);
    // A cached page has no load event, which page.goBack() would wait for.
    await page.evaluate(() => { history.back(); });
    await page.waitForURL(origin + "/en", { waitUntil: "commit" });
    await page.waitForFunction(() => window.restored !== undefined);
    assert.equal(await page.evaluate(() => window.restored), true, "The page should come from the back/forward cache");
    assert.equal(await theme(), "dark");
    assert.equal(await color(), dark);
    assert.equal(await page.locator("#theme").getAttribute("aria-label"), "Switch to light mode");
    assert.equal(await page.locator("html").getAttribute("lang"), "en");
    assert.equal(await page.locator("#app-search").inputValue(), "Notepad++");
    await page.click("#theme");
    assert.equal(await theme(), "light");
  } finally {
    await browser.close();
  }
}

async function run() {
  const origin = process.argv[2] || "http://127.0.0.1:4173";
  const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ["--mute-audio"] });
  try {
    await checkGuideFocus(browser, origin);
    await check(browser, origin);
    await checkDownload(browser, origin);
    await checkGuides(browser, origin);
    await checkComparison(browser, origin);
    await checkNavigation(browser, origin);
    await checkCachedTheme(origin);
    console.log("WinHarbor site checks passed");
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
