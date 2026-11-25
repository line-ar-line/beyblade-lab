import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import { createHash } from 'node:crypto';
import { chromium } from '/Users/linearline/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright/index.mjs';

const output = fileURLToPath(new URL('../发布记录/', import.meta.url));
const ids = ['p1-smooth-low', 'p1-smooth-mid', 'p1-smooth-high', 'p1-smooth-triwave'];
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
  await page.waitForFunction(() => JSON.parse(localStorage.getItem('spin-lab.workspace.v1') || 'null')?.configs?.length === 2);
  const catalog = await (await page.request.get('http://127.0.0.1:5186/catalog.json')).json();
  assert.equal(catalog.parts.length, 35);
  assert.equal(catalog.parts.filter(part => /^[BRT]0[1-9](?:[-_]|$)/.test(part.id)).length, 0);
  const initial = await workspace();
  const swaps = [];
  for (const index of [0, 1]) {
    await page.getByRole('group', { name: '当前陀螺配置' }).getByRole('button').nth(index).click();
    for (const id of ids) {
      const before = await workspace();
      await page.getByRole('combobox', { name: '替换中心主体', exact: true }).selectOption(id);
      await page.waitForFunction(({ index, id }) => JSON.parse(localStorage.getItem('spin-lab.workspace.v1')).configs[index].selections.body === id, { index, id });
      await loaded();
      const after = await workspace();
      assert.deepEqual(after.configs[1 - index], before.configs[1 - index]);
      for (const role of ['ring', 'tip', 'cap', 'lock']) {
        assert.equal(after.configs[index].selections[role], before.configs[index].selections[role]);
        assert.deepEqual(after.configs[index].transforms[role], before.configs[index].transforms[role]);
      }
      assert.deepEqual(after.arena, initial.arena);
      assert.deepEqual(after.launches, initial.launches);
      swaps.push({ assembly: index ? 'B' : 'A', body: id, otherPartsAndSettingsPreserved: true });
    }
  }
  const saved = await workspace();
  await page.reload();
  await page.waitForFunction(() => JSON.parse(localStorage.getItem('spin-lab.workspace.v1') || 'null')?.configs?.[1]?.selections.body === 'p1-smooth-triwave');
  await loaded();
  assert.deepEqual((await workspace()).configs, saved.configs);
  await page.screenshot({ path: output + '网页_完整装配.png' });
  await page.getByRole('button', { name: '零件库', exact: true }).click();
  const downloadChecks = [];
  for (const id of ids) {
    const part = catalog.parts.find(part => part.id === id);
    assert.ok(part && part.role === 'body' && !part.historical);
    await page.getByRole('textbox', { name: '搜索零件', exact: true }).fill(part.code);
    assert.equal(await page.locator('.library-part').count(), 1);
    await page.locator('.library-part').click();
    await loaded();
    const response = await page.request.get('http://127.0.0.1:5186' + part.stepUrl);
    assert.equal(response.status(), 200);
    const bytes = await response.body();
    assert.ok(bytes.toString('utf8', 0, 64).includes('ISO-10303-21;'));
    const hash = createHash('sha256').update(bytes).digest('hex');
    assert.equal(hash, part.stepSha256);
    downloadChecks.push({ id, sha256: hash });
    await page.screenshot({ path: output + `网页_${id}.png` });
  }
  await page.getByRole('button', { name: '设计评估', exact: true }).click();
  await page.getByRole('combobox', { name: '筛选基线物性类型', exact: true }).selectOption('body');
  await page.waitForFunction(() => document.querySelectorAll('.evaluation-table tbody tr').length === 9);
  await page.screenshot({ path: output + '网页_主体物性对比.png', fullPage: true });
  assert.deepEqual(errors, []);
  const result = { passed: true, catalogCount: 35, newParts: ids, swapChecks: swaps,
    configurationReloadPreserved: true, downloadChecks, currentBodyPropertyRows: 9,
    pageErrors: errors, browserContext: 'isolated; user browser storage unchanged' };
  await writeFile(output + '浏览器验收.json', JSON.stringify(result, null, 2) + '\n');
  console.log(JSON.stringify(result));
} finally {
  await browser.close();
}
