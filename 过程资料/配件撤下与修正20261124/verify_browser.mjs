import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { chromium } from '/Users/linearline/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/index.mjs';

const destination = fileURLToPath(new URL('.', import.meta.url));
const browser = await chromium.launch({ headless: true,
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
const page = await browser.newPage({ viewport: { width: 1600, height: 1050 }, deviceScaleFactor: 1 });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
try {
  await page.goto('http://127.0.0.1:5186/');
  await page.waitForFunction(() => JSON.parse(localStorage.getItem('spin-lab.workspace.v1') || 'null')?.configs?.length === 2);
  const before = await page.evaluate(() => {
    const stored = JSON.parse(localStorage.getItem('spin-lab.workspace.v1'));
    stored.configs[0].name = '撤下兼容验证';
    stored.configs[0].density = 1.27;
    Object.assign(stored.configs[0].selections, { body: 'B02-mid-rim', ring: 'R01-low-recoil', tip: 'T04-point-ball' });
    stored.configs[0].transforms.body = { position: [7, 8, 9], rotation: [11, 12, 13] };
    stored.configs[0].transforms.ring = { position: [7, 8, 9], rotation: [11, 12, 13] };
    stored.configs[0].massOverridesG = { 'B02-mid-rim': 7.1, 'p3-baseline': 2.3 };
    stored.contactFidelity = 'verified';
    stored.filterInternalRingFaces = true;
    stored.arena.friction = 0.41;
    stored.launches[0].rpm = 3210;
    localStorage.setItem('spin-lab.workspace.v1', JSON.stringify(stored));
    return stored;
  });
  await page.reload();
  await page.waitForFunction(() => {
    const stored = JSON.parse(localStorage.getItem('spin-lab.workspace.v1') || 'null');
    return stored?.configs?.[0]?.selections?.ring === 'ring-gale-final' && stored?.contactFidelity === 'fast';
  });
  const after = await page.evaluate(() => JSON.parse(localStorage.getItem('spin-lab.workspace.v1')));
  assert.equal(after.configs[0].name, before.configs[0].name);
  assert.equal(after.configs[0].density, before.configs[0].density);
  assert.deepEqual(after.configs[1], before.configs[1]);
  assert.equal(after.configs[0].massOverridesG['B02-mid-rim'], undefined);
  assert.equal(after.configs[0].massOverridesG['p3-baseline'], 2.3);
  assert.deepEqual(after.configs[0].transforms.body.position, [0, 0, 0]);
  assert.deepEqual(after.configs[0].transforms.ring.position, [0, 0, 11.8]);
  assert.equal(after.filterInternalRingFaces, false);
  assert.equal(after.arena.friction, 0.41);
  assert.equal(after.launches[0].rpm, 3210);
  const catalog = await (await page.request.get('http://127.0.0.1:5186/catalog.json')).json();
  assert.equal(catalog.parts.length, 31);
  assert.equal(catalog.parts.some(part => /^[BRT]0[1-9](?:[-_]|$)/.test(part.id)), false);
  assert.equal(catalog.parts.find(part => part.id === 'p4-tip-flat').tipContact.flatRadiusMm, 0.6);
  for (const base of ['models', 'dist/models']) {
    const response = await page.request.get(`http://127.0.0.1:5186/${base}/research-20261123/B02-mid-rim.step`);
    assert.equal((await response.text()).startsWith('ISO-10303-21;'), false, `withdrawn STEP still served at ${base}`);
  }
  await page.getByRole('button', { name: '零件库', exact: true }).click();
  await page.getByRole('checkbox', { name: '历史版', exact: true }).check();
  assert.equal(await page.locator('.library-part').count(), 31);
  await page.getByRole('textbox', { name: '搜索零件', exact: true }).fill('B01');
  assert.equal(await page.locator('.library-part').count(), 0);
  await page.getByRole('textbox', { name: '搜索零件', exact: true }).fill('P4-F');
  await page.locator('.library-part').click();
  await page.getByText('实际 STEP 几何', { exact: true }).first().waitFor();
  await page.locator('canvas').first().waitFor();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.screenshot({ path: destination + '网页_P4-F.png' });
  await page.getByRole('textbox', { name: '搜索零件', exact: true }).fill('P1-3L');
  await page.locator('.library-part').click();
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.screenshot({ path: destination + '网页_P1-3L.png' });
  await page.getByRole('button', { name: '设计评估', exact: true }).click();
  await page.getByRole('heading', { name: '对战选型结果待验证', exact: true }).waitFor();
  await page.waitForFunction(() => document.querySelectorAll('.evaluation-table tbody tr').length === 31);
  await page.screenshot({ path: destination + '网页_设计评估.png', fullPage: true });
  assert.deepEqual(errors, []);
  const result = { passed: true, activeParts: 31, browserErrors: errors,
    withdrawnPartsAbsentFromOptions: true, withdrawnSTEPNotServed: true,
    savedConfigMigrated: true, otherAssemblyAndSettingsPreserved: true,
    unsupportedPrecisionMigrated: true, currentPropertyRows: 31,
    note: 'Used an isolated browser context; user browser storage was not changed.' };
  await writeFile(destination + '浏览器验收.json', JSON.stringify(result, null, 2) + '\n');
  console.log(JSON.stringify(result));
} finally {
  await browser.close();
}
