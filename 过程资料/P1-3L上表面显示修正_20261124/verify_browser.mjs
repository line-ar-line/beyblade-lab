import assert from 'node:assert/strict';
import { readFile, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { chromium } from '/Users/linearline/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/index.mjs';

const destination = fileURLToPath(new URL('.', import.meta.url));
const phase = process.argv[2] || 'after';
assert.ok(['before', 'after'].includes(phase));
const prefix = phase === 'before' ? '修正前' : '修正后';
const browser = await chromium.launch({ headless: true,
  executablePath: '/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' });
const page = await browser.newPage({ viewport: { width: 1600, height: 1050 }, deviceScaleFactor: 1 });
const errors = [];
page.on('pageerror', error => errors.push(error.message));
const workspace = () => page.evaluate(() => JSON.parse(localStorage.getItem('spin-lab.workspace.v1') || 'null'));
const loaded = async () => {
  await page.locator('canvas').first().waitFor();
  await page.getByText('正在装载真实 CAD 几何…', { exact: true }).waitFor({ state: 'hidden' });
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
};
try {
  await page.goto('http://127.0.0.1:5186/');
  const catalog = await (await page.request.get('http://127.0.0.1:5186/catalog.json')).json();
  assert.equal(catalog.parts.length, 35);
  const part = catalog.parts.find(row => row.id === 'p1-trilobe');
  assert.ok(part);
  const served = await page.request.get('http://127.0.0.1:5186' + part.meshUrl);
  assert.equal(served.status(), 200);
  assert.equal(createHash('sha256').update(await served.body()).digest('hex'), part.meshSha256);
  if (phase === 'before') assert.equal(part.meshSha256, 'db30d2cf25b23ffce7a664080d45d3d50ea361a66351df013ccd233258530d86');
  await page.getByRole('button', { name: '零件库', exact: true }).click();
  await page.getByRole('textbox', { name: '搜索零件', exact: true }).fill('P1-3L');
  assert.equal(await page.locator('.library-part').count(), 1);
  await page.locator('.library-part').click();
  await loaded();
  await page.screenshot({ path: destination + `${prefix}_网页等轴.png` });
  await page.getByRole('combobox', { name: '切换视角', exact: true }).selectOption('top');
  await page.evaluate(() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve))));
  await page.screenshot({ path: destination + `${prefix}_网页俯视.png` });
  await page.getByRole('combobox', { name: '切换视角', exact: true }).selectOption('iso');
  await page.mouse.move(790, 570);
  await page.mouse.wheel(0, -260);
  await page.waitForTimeout(350);
  await page.screenshot({ path: destination + `${prefix}_网页上表面放大.png` });
  if (phase === 'after') {
    const download = await page.request.get('http://127.0.0.1:5186' + part.stepUrl);
    assert.equal(download.status(), 200);
    assert.equal(createHash('sha256').update(await download.body()).digest('hex'), part.stepSha256);
    const localStep = await readFile(new URL('../../陀螺实验室/public' + part.stepUrl, import.meta.url));
    assert.equal(createHash('sha256').update(localStep).digest('hex'), part.stepSha256);
    await page.getByRole('button', { name: '装配台', exact: true }).click();
    const checks = [];
    for (const index of [0, 1]) {
      await page.getByRole('group', { name: '当前陀螺配置' }).getByRole('button').nth(index).click();
      const before = await workspace();
      await page.getByRole('combobox', { name: '替换中心主体', exact: true }).selectOption('p1-trilobe');
      await loaded();
      const after = await workspace();
      assert.equal(after.configs[index].selections.body, 'p1-trilobe');
      assert.deepEqual(after.configs[1 - index], before.configs[1 - index]);
      for (const role of ['ring', 'cap', 'tip', 'lock']) {
        assert.equal(after.configs[index].selections[role], before.configs[index].selections[role]);
        assert.deepEqual(after.configs[index].transforms[role], before.configs[index].transforms[role]);
      }
      assert.deepEqual(after.arena, before.arena);
      assert.deepEqual(after.launches, before.launches);
      checks.push({ assembly: index ? 'B' : 'A', replacementPreservesOtherSettings: true });
    }
    const saved = await workspace();
    await page.reload();
    await loaded();
    assert.deepEqual((await workspace()).configs, saved.configs);
    await page.screenshot({ path: destination + '修正后_组合装配.png' });
    assert.deepEqual(errors, []);
    await writeFile(destination + '浏览器验收.json', JSON.stringify({
      passed: true, catalogCount: 35, partId: part.id,
      meshSha256: part.meshSha256, stepSha256: part.stepSha256,
      views: ['iso', 'top', 'iso-zoom'], checks,
      realSTEPDownloadHashMatches: true, configurationReloadPreserved: true,
      pageErrors: errors, isolatedBrowserContext: true
    }, null, 2) + '\n');
  }
  console.log(JSON.stringify({ phase, partId: part.id, meshSha256: part.meshSha256, errors }));
} finally {
  await browser.close();
}
