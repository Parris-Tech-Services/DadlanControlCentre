// Read-only production verification. Use an isolated browser context.
const { chromium } = require("playwright-core");
const assert = require("node:assert/strict");
const url = "https://dadlan-inkbird.vercel.app/";
(async () => {
  const browser = await chromium.launch({
    executablePath: process.env.CHROMIUM_PATH,
  });
  try {
    const context = await browser.newContext();
    const page = await context.newPage(),
      errors = [];
    page.on("pageerror", (e) => errors.push(e.message));
    await page.goto(url);
    await page.waitForFunction(
      () =>
        navigator.serviceWorker.controller &&
        document.querySelectorAll("#lab~section svg").length === 6 &&
        archiveOK &&
        !busy,
    );
    const report = () =>
      page.evaluate(() =>
        [
          "labAudit",
          "labStats",
          "labPaths",
          "labCache",
          "labMode",
          "continuityState",
          "continuityDetail",
          "gapSummary",
        ].map((id) => document.getElementById(id).textContent),
      );
    console.log(await report());
    await page.click("#settings");
    await page.check("#labDirect");
    assert.match(await page.innerText("#labMode"), /Direct-only/);
    console.log((await report()).slice(0, 2));
    await page.uncheck("#labDirect");
    await page.selectOption("#labTheme", "light");
    await page.keyboard.press("Escape");
    await page.selectOption("#labDays", "30");
    await page.selectOption("#labPair", "out");
    await page.waitForFunction(
      () => document.querySelector("#labStats strong")?.textContent > 0,
    );
    const download = page.waitForEvent("download");
    await page.click("#labExport");
    const file = await download;
    const csv = require("fs").readFileSync(await file.path(), "utf8");
    assert.equal(csv.trim().split("\n").length, 721);
    console.log((await report()).slice(0, 2));
    await page.setViewportSize({ width: 375, height: 812 });
    await page.reload();
    await page.waitForFunction(
      () =>
        archiveOK &&
        !busy &&
        document.querySelectorAll("#lab~section svg").length === 6,
    );
    assert.equal(await page.inputValue("#labPair"), "out");
    assert(
      await page.evaluate(
        () =>
          document.documentElement.classList.contains("light") &&
          document.body.scrollWidth <= innerWidth,
      ),
    );
    await context.setOffline(true);
    await page.reload();
    await page.waitForSelector("#offlineNotice", { timeout: 12000 });
    assert.match(await page.innerText("#labCache"), /[1-9]\d* office hours/);
    assert.match(await page.innerText("#labForecast"), /withheld/);
    console.log(await page.innerText("#labCache"));
    await context.setOffline(false);
    if (await page.isVisible("#retryFeeds")) await page.click("#retryFeeds");
    await page.waitForFunction(
      () =>
        archiveOK &&
        !busy &&
        document.querySelectorAll("#lab~section svg").length === 6,
    );
    await page.click("#settings");
    await page.uncheck("#labStore");
    assert.equal(
      await page.evaluate(() => localStorage.getItem("climate.cache")),
      null,
    );
    assert.deepEqual(errors, []);
    console.log(
      "PASS · mobile, reload, CSV, offline, reconnect, cache clearing",
    );
  } finally {
    await browser.close();
  }
})();
