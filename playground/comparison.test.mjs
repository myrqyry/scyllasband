import test from 'node:test';
import assert from 'node:assert/strict';
import { buildQualityPair, comparisonSummary } from './comparison.mjs';

const base = {
  text:'Same words.', voice:'scylla', language:'en_us', quality:'draft',
  expanded:false, delivery:{energy:null,tension:2,valence:2.3,assertiveness:2},
  speed:1.1, steps:6, sampler:'midpoint', seed:undefined,
};

test('both preset takes use the same seed, text, temperature and delivery', () => {
  const [a,b] = buildQualityPair(base,'high',1234);
  assert.equal(a.seed,1234);
  assert.equal(b.seed,1234);
  assert.equal(a.temperature,1);
  assert.equal(b.temperature,1);
  assert.equal(a.quality,'draft');
  assert.equal(b.quality,'high');
  assert.equal(a.sampler,undefined);
  assert.equal(b.sampler,undefined);
  assert.equal(a.steps,undefined);
  assert.equal(b.steps,undefined);
  assert.deepEqual(a.delivery,b.delivery);
  assert.notStrictEqual(a.delivery,b.delivery);
  assert.equal(a.delivery.energy,null);
  assert.equal(base.steps,6);
  assert.equal(base.sampler,'midpoint');
});

test('explicit temperature and seed are respected on both takes', () => {
  const [a,b] = buildQualityPair({...base, temperature:0.8, seed:17},'ultra',90);
  assert.equal(a.seed,17);
  assert.equal(b.seed,17);
  assert.equal(a.temperature,0.8);
  assert.equal(b.temperature,0.8);
});

test('reject identical/unknown presets instead of creating a misleading comparison', () => {
  assert.throws(() => buildQualityPair(base,'draft',4));
  assert.throws(() => buildQualityPair(base,'unknown',4));
  assert.throws(() => buildQualityPair(base,'high',-1));
});

test('the reveal describes each solver and its model evaluation budget', () => {
  assert.match(comparisonSummary('standard'),/4 Euler.*4 evaluations/);
  assert.match(comparisonSummary('high'),/8 Heun.*16 evaluations/);
  assert.match(comparisonSummary('ultra'),/16 RK4.*64 evaluations/);
});
