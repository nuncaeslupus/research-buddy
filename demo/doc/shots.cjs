// Photographs the page that `research-buddy build` makes from heat-pump_v1.4.md.
// Usage: node demo/doc/shots.cjs <path to heat-pump.html>   (needs Playwright)
const { chromium } = require('playwright');
const path = require('path');

const TABS = {
  spec: 'project-specification',
  tracker: 'research-tracker',
  discarded: 'discarded-alternatives',
  plan: 'deliverable-synthesis',
};

(async () => {
  const browser = await chromium.launch();
  const page = await browser.newPage({
    viewport: { width: 860, height: 410 },
    deviceScaleFactor: 2,
  });
  await page.goto('file://' + path.resolve(process.argv[2]));
  for (const [name, tab] of Object.entries(TABS)) {
    const button = page.locator(`button[data-tab="${tab}"]`);
    await button.click();
    await button.evaluate((el) => el.scrollIntoView({ inline: 'center' }));
    await page.mouse.move(430, 400);
    await page.waitForTimeout(400);
    await page.screenshot({ path: path.join(__dirname, `${name}.png`) });
  }
  await browser.close();
})();
