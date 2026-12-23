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
  const sets = page.locator("#sets-demo");
  const setsButton = page.locator('[aria-controls="sets-demo"]');
  await sets.scrollIntoViewIfNeeded();
  assert.ok(await sets.evaluate((video) => video.paused && video.muted && video.loop && !video.controls));
  await setsButton.click();
  await page.waitForFunction(() => {
    const video = document.querySelector("#sets-demo");
    return !video.paused && video.currentTime > 0 && video.textTracks[0].cues?.length > 0;
  });
  await setsButton.click();
  await page.waitForFunction(() => document.querySelector("#sets-demo").paused);
  await page.click('[data-show="3"]');
  await page.waitForURL(origin + "/en#start");
  await page.locator('[aria-controls="demo"]').scrollIntoViewIfNeeded();
  assert.equal(await page.locator("#demo").evaluate((video) => video.paused), true);
  await page.click('[aria-controls="demo"]');
  for (const step of await page.locator(".steps button").all()) {
    await step.click();
    const file = await step.getAttribute("data-file");
    await page.waitForFunction((file) => {
      const demo = document.querySelector("#demo");
      const track = demo.textTracks[0];
      const suffix = "?v=" + demo.dataset.revision;
      return demo.currentSrc.endsWith(file + ".mp4" + suffix) && demo.currentTime > 0 &&
        demo.poster.endsWith(file.slice(0, 2) + ".webp" + suffix) &&
        demo.querySelector("track").src.endsWith(file + ".vtt" + suffix) &&
        !demo.paused && demo.muted && track.mode === "showing" && track.cues?.length > 0;
    }, file);
    assert.equal(await step.getAttribute("aria-pressed"), "true");
    assert.equal(await page.locator(".example p:visible").count(), 1);
  }
  await page.click('[aria-controls="demo"]');
  await page.waitForFunction(() => document.querySelector("#demo").paused);
  await page.emulateMedia({ reducedMotion: "no-preference" });
  await page.reload();
  await page.locator('[aria-controls="demo"]').scrollIntoViewIfNeeded();
  await page.waitForFunction(() => !document.querySelector("#demo").paused);
  await sets.scrollIntoViewIfNeeded();
  await page.waitForFunction(() => !document.querySelector("#sets-demo").paused);
  await page.waitForFunction(() => document.querySelector("#demo").paused);
  await page.locator("#demo").scrollIntoViewIfNeeded();
  await page.waitForFunction(() => document.querySelector("#sets-demo").paused);
  await page.waitForFunction(() => !document.querySelector("#demo").paused);
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.waitForFunction(() => document.querySelector("#demo").paused);
  await page.locator("summary").first().click();
  await page.locator("summary").last().click();
  assert.equal(await page.locator("details[open]").count(), 1);
  assert.deepEqual(failures, []);

  const basic = await browser.newPage({ javaScriptEnabled: false });
  await basic.goto(origin + "/ja");
  assert.equal(await basic.locator("html").getAttribute("lang"), "ja");
  assert.equal(await basic.locator("video[controls]").count(), 2);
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
