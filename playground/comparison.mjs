/* Shared, deterministic quality-pair contract.
 * One explicit temperature is used for both so only solver/step count changes.
 * Other controls, including Auto axes (null), are unchanged.
 */
export const QUALITY = Object.freeze({
  draft:   Object.freeze({steps:2, sampler:'Euler', evaluations:2}),
  standard:Object.freeze({steps:4, sampler:'Euler', evaluations:4}),
  high:    Object.freeze({steps:8, sampler:'Heun', evaluations:16}),
  ultra:   Object.freeze({steps:16,sampler:'RK4', evaluations:64}),
});

export function comparisonSummary(quality) {
  const entry=QUALITY[quality];
  if (!entry) throw new RangeError('Unknown quality preset');
  return `${entry.steps} ${entry.sampler} · ${entry.evaluations} evaluations`;
}

export function buildQualityPair(source, opponent, fallbackSeed) {
  if (!Object.hasOwn(QUALITY,source.quality)||!Object.hasOwn(QUALITY,opponent)||source.quality===opponent)
    throw new RangeError('Choose two different compute presets');
  const seed=source.seed??fallbackSeed;
  if (!Number.isInteger(seed)||seed<0||seed>4294967295)
    throw new RangeError('Comparison seed must be a 32-bit unsigned integer');
  // Ignore fine solver/step overrides for preset comparison. These are not
  // free variables: overriding both would make two "different" presets identical.
  const {steps,sampler,quality,delivery,temperature,...rest}=source;
  const common={...rest,seed,temperature:temperature??1.0};
  return [
    {...common,quality,delivery:{...delivery}},
    {...common,quality:opponent,delivery:{...delivery}},
  ];
}
