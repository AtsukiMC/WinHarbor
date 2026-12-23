// Run against a local instance of issue_service.server. See README.md.
const assert = require("node:assert/strict");
const { chromium } = require("playwright-core");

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
  for (const width of [320, 851, 1440]) {
    await page.setViewportSize({ width, height: 850 });
    for (const language of ["ja", "en"]) {
      await page.click("#language");
      await page.waitForURL(origin + "/" + language);
      assert.equal(await page.locator("html").getAttribute("lang"), language);
      assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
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
  await page.click('[data-show="games"]');
  await page.waitForURL(origin + "/en#start");
  assert.ok(await page.isVisible("#games-demo"));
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
        !demo.paused && demo.muted && track.mode === "showing" && track.cues?.length > 0;
    }, { slug, file });
    await playback.click();
    assert.ok(await video.evaluate((v) => v.paused));
  }
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.goto(origin + "/ja#file-sets");
  await page.locator("#file-sets-demo").scrollIntoViewIfNeeded();
  await page.waitForFunction(() => !document.querySelector("#file-sets-demo").paused);
  await page.click("#folders .step");
  await page.waitForFunction(() => !document.querySelector("#folders-demo").paused);
  assert.ok(await page.locator("#file-sets-demo").evaluate((v) => v.paused));
  await page.locator("header").scrollIntoViewIfNeeded();
  await page.waitForFunction(() => document.querySelector("#folders-demo").paused);
  await page.locator("#folders-demo").scrollIntoViewIfNeeded();
  await page.waitForFunction(() => !document.querySelector("#folders-demo").paused);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForFunction(() => document.querySelector("#folders-demo").paused);
  await page.locator("summary").first().click();
  await page.locator("summary").last().click();
  assert.equal(await page.locator("details[open]").count(), 1);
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
}

async function run() {
  const origin = process.argv[2] || "http://127.0.0.1:4173";
  const browser = await chromium.launch({ executablePath: process.env.CHROME, args: ["--mute-audio"] });
  try {
    await check(browser, origin);
    console.log("WinHarbor site checks passed");
  } finally {
    await browser.close();
  }
}

run().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
