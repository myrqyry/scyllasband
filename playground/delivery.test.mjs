import test from 'node:test';
import assert from 'node:assert/strict';
import { REFERENCE_DELIVERIES, buildDeliveryPair, gallerySettings } from './delivery-presets.mjs';

const base = {
  text:'One identical line for each voice.', voice:'scylla', language:'en_us',
  quality:'high', sampler:'midpoint', steps:7, speed:1.15,
  expanded:false, temperature:0.85, seed:undefined,
  delivery:{energy:null,tension:1.8,valence:2,assertiveness:2},
};

test('gallery reference values reproduce the six published delivery vectors', () => {
  assert.deepEqual(Object.keys(REFERENCE_DELIVERIES),['neutral','calm','assertive','joyful','angry','sad']);
  assert.deepEqual(REFERENCE_DELIVERIES.calm,[1.8,1,2.2,2.1]);
  assert.deepEqual(REFERENCE_DELIVERIES.joyful,[2.3,2,2.2,2.2]);
  assert.deepEqual(REFERENCE_DELIVERIES.angry,[2.3,2.4,1.4,2.4]);
  assert.deepEqual(REFERENCE_DELIVERIES.sad,[1.7,1.5,1.4,2]);
});

test('delivery A/B isolates delivery only and holds exact compute and noise', () => {
  const [original,reference]=buildDeliveryPair(base,'angry',2027);
  assert.equal(original.seed,2027);
  assert.equal(reference.seed,2027);
  assert.equal(original.temperature,0.85);
  assert.equal(reference.sampler,'midpoint');
  assert.equal(reference.steps,7);
  assert.equal(reference.quality,'high');
  assert.equal(reference.text,original.text);
  assert.equal(reference.voice,original.voice);
  assert.equal(reference.speed,original.speed);
  assert.deepEqual(original.delivery,base.delivery);
  assert.deepEqual(reference.delivery,{energy:2.3,tension:2.4,valence:1.4,assertiveness:2.4});
  assert.equal(base.seed,undefined);
  assert.equal(base.delivery.energy,null);
});

test('delivery comparison rejects identical settings and unknown profiles', () => {
  const neutral={...base,delivery:{energy:2,tension:2,valence:2,assertiveness:2}};
  assert.throws(()=>buildDeliveryPair(neutral,'neutral',1),/different/i);
  assert.throws(()=>buildDeliveryPair(base,'madeup',1),/unknown/i);
  assert.throws(()=>buildDeliveryPair(base,'angry',-1),/seed/i);
});

test('gallery reproduction settings explicitly fix seed and Euler four steps', () => {
  const resolved=gallerySettings(base);
  assert.equal(resolved.seed,2027);
  assert.equal(resolved.quality,'standard');
  assert.equal(resolved.sampler,'euler');
  assert.equal(resolved.steps,4);
  assert.equal(resolved.temperature,1);
  assert.equal(base.quality,'high');
});
