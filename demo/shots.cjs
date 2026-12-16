// Screenshot parts of the built HTML pages into demo/build/*.png.
// usage: node demo/shots.cjs <doc-dir> <out-dir>
'use strict';
const { chromium } = require('playwright');
const path = require('path');
const [doc, out] = process.argv.slice(2);
const page = (v) => 'file://' + path.resolve(doc, `v${v}`, 'versions', `heat-pumps_v${v}.html`);

(async () => {
  const b = await chromium.launch();
  const p = await b.newPage({ viewport: { width: 1280, height: 800 }, deviceScaleFactor: 2 });
  const open = async (v, tab, anchor) => {
    await p.goto(page(v));
    await p.click(`[data-tab="${tab}"]`);
    if (anchor) await p.evaluate((a) => document.getElementById(a).scrollIntoView(), anchor);
    await p.waitForTimeout(250);
  };
  const table = async (v, tab, file) => {
    await p.setViewportSize({ width: 1060, height: 800 }); // a narrower window: larger text per card width
    await open(v, tab);
    await p.locator(`#tab-${tab} table`).first().screenshot({ path: path.join(out, file) });
  };
  await table('1.0', 'research-tracker', 'tracker-v10.png');
  await table('1.1', 'research-tracker', 'tracker-v11.png');
  await p.setViewportSize({ width: 960, height: 800 });
  await open('1.1', 'research-tracker');
  await p.locator('#tab-research-tracker table').first().screenshot({ path: path.join(out, 'tracker-v11-chat.png') });
  await table('1.2', 'research-tracker', 'tracker-v12.png');

  // The R-RAD-1 rule as rendered: yaml block plus the rule paragraph.
  await p.setViewportSize({ width: 800, height: 800 });
  await open('1.2', 'adopted-rules', 'r-rad-1');
  await p.evaluate(() => window.scrollBy(0, -140));
  const box = await p.evaluate(() => {
    const a = document.getElementById('r-rad-1').parentElement;
    let el = a.nextElementSibling, last = el;
    while (el && !/R-RAD-1 \[/.test(el.textContent)) el = el.nextElementSibling;
    last = el;
    const r1 = a.getBoundingClientRect(), r2 = last.getBoundingClientRect();
    const y0 = Math.max(r1.top - 8, 56);
    return { x: r2.left - 6, y: y0, width: r2.width + 12, height: r2.bottom - y0 + 10 };
  });
  await p.screenshot({ path: path.join(out, 'rule-rendered.png'), clip: box });

  await p.setViewportSize({ width: 1280, height: 800 });
  // Whole-page views for the pile of cards.
  const view = async (v, tab, anchor, file) => {
    await open(v, tab, anchor);
    await p.screenshot({ path: path.join(out, file) });
  };
  await view('1.2', 'project-specification', null, 'page-spec.png');
  await view('1.2', 'adopted-rules', 'r-cop-1', 'page-rules.png');
  await view('1.2', 'session-notes', 'q-002', 'page-session.png');
  await view('1.2', 'changelog', null, 'page-changelog.png');
  await view('1.2', 'research-tracker', null, 'page-tracker.png');
  await view('1.2', 'discarded-alternatives', 'da-cop-1', 'page-da.png');
  await b.close();
})();
