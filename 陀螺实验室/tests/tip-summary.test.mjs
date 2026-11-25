import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import { tipSummary } from '../src/lib/tip-summary.ts';

const catalog = JSON.parse(fs.readFileSync(new URL('../public/catalog.json', import.meta.url), 'utf8'));
const part = id => catalog.parts.find(part => part.id === id);
const pointRing = { profile: 'mesh', radiusMm: 2.4, ringInnerRadiusMm: 1.33, ringOuterRadiusMm: 2.3, ringCornerRadiusMm: .2, lowestZMm: -3, ringPlaneZMm: -2.6 };

test('compound contact descriptions explain geometry without depending on withdrawn catalog parts', () => {
  const definition = { tipContact: { ...pointRing, centralProtrusionMm: .4 } }, before = JSON.stringify(definition);
  const summary = tipSummary(definition);
  assert.match(summary.title, /球点 \+ 外平环.*0\.40 mm/);
  assert.match(summary.detail, /2\.40 mm/); assert.match(summary.detail, /1\.33 \/ 2\.30 mm/);
  assert.match(summary.detail, /0\.20 mm/); assert.doesNotMatch(summary.title + summary.detail, /导入/);
  assert.equal(JSON.stringify(definition), before);
  assert.match(tipSummary({ tipContact: { ...pointRing, ringPlaneZMm: -2.75 } }).title, /0\.25 mm/);
});

test('mesh contact profiles retain useful geometry labels for user imports', () => {
  for (const [contact, title] of [
    [{ profile: 'mesh', flatRadiusMm: 1.1, cornerRadiusMm: .2 }, /圆边平头.*1\.10/],
    [{ profile: 'mesh', flatRadiusMm: .65, sphereRadiusMm: 2.4 }, /半平球冠.*0\.65/],
    [{ profile: 'mesh', flatRadiusMm: .7, coneShoulderRadiusMm: 2.3, cornerRadiusMm: .2 }, /截锥复合曲率.*0\.70/],
  ]) assert.match(tipSummary({ tipContact: contact }).title, title);
  for (const profile of ['radial-profile', 'compound']) assert.equal(tipSummary({ tipContact: { profile } }).title, '复合曲面陀尖');
});

test('published sphere and flat summaries follow their actual contact metadata', () => {
  const ball = part('p4-tip-small-ball'), flat = part('p4-tip-flat');
  assert.ok(ball); assert.ok(flat);
  assert.match(tipSummary(ball).title, /球面陀尖.*2\.40/);
  const radius = flat.tipContact.flatRadiusMm ?? flat.tipContact.radiusMm;
  assert.ok(radius > 0);
  assert.ok(tipSummary(flat).title.includes(`${radius.toFixed(2)} mm`));
  assert.equal(tipSummary(part('p4-baseline')).missing, true);
});

test('unknown imported and unselected parts retain meaningful fallbacks', () => {
  assert.match(tipSummary({ custom: true }).title, /导入模型/);
  assert.match(tipSummary({}).title, /零件网格/);
  assert.match(tipSummary(undefined).title, /请选择/);
});
