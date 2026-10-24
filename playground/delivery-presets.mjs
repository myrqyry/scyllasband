/* Delivery settings transcribed from the published Scylla's Band v2 voice gallery.
 * Values are inference inputs, not promises of recognizable emotions. */
export const REFERENCE_DELIVERIES = Object.freeze({
  neutral:Object.freeze([2,2,2,2]),
  calm:Object.freeze([1.8,1,2.2,2.1]),
  assertive:Object.freeze([2.3,2.4,2.1,2.4]),
  joyful:Object.freeze([2.3,2,2.2,2.2]),
  angry:Object.freeze([2.3,2.4,1.4,2.4]),
  sad:Object.freeze([1.7,1.5,1.4,2]),
});
const axes=['energy','tension','valence','assertiveness'];
export function referenceDelivery(name) {
  if (!Object.hasOwn(REFERENCE_DELIVERIES,name)) throw new RangeError('Unknown reference delivery');
  return Object.fromEntries(axes.map((axis,index)=>[axis,REFERENCE_DELIVERIES[name][index]]));
}
export function gallerySettings(source) {
  return {...source,quality:'standard',sampler:'euler',steps:4,seed:2027,temperature:1};
}
export function buildDeliveryPair(source,name,fallbackSeed) {
  const target=referenceDelivery(name);
  const seed=source.seed??fallbackSeed;
  if (!Number.isInteger(seed)||seed<0||seed>4294967295)
    throw new RangeError('Comparison seed must be a 32-bit unsigned integer');
  if (!source.delivery||axes.some(axis=>!Object.hasOwn(source.delivery,axis)))
    throw new RangeError('Missing delivery axes');
  if (axes.every(axis=>source.delivery[axis]===target[axis]))
    throw new RangeError('Choose different delivery settings');
  const common={...source,seed,temperature:source.temperature??1};
  return [
    {...common,delivery:{...source.delivery}},
    {...common,delivery:target},
  ];
}
