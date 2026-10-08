import assert from 'node:assert/strict';
import test from 'node:test';

import { normalizeWeightPercentages } from './weight-normalization.js';

test('normalization avoids a negative trailing weight when rounded shares exceed 100', () => {
  // The old round-the-first-three-and-put-the-remainder-in-the-last approach
  // produced [33, 33, 35, -1] for these slider values.
  const result = normalizeWeightPercentages([65, 65, 70, 0]);

  assert.deepEqual(result, [33, 32, 35, 0]);
  assert.equal(result.reduce((sum, weight) => sum + weight, 0), 100);
  assert.ok(result.every(weight => weight >= 0));
});

test('normalization preserves already normalized strategy weights', () => {
  assert.deepEqual(normalizeWeightPercentages([10, 40, 30, 20]), [10, 40, 30, 20]);
});

test('normalization rejects all-zero weights', () => {
  assert.equal(normalizeWeightPercentages([0, 0, 0, 0]), null);
});
