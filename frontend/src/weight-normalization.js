export function normalizeWeightPercentages(weights) {
  const cleaned = weights.map(value => {
    const number = Number(value);
    return Number.isFinite(number) ? Math.max(0, number) : 0;
  });
  const total = cleaned.reduce((sum, value) => sum + value, 0);
  if (!(total > 0)) return null;

  const exact = cleaned.map(value => (value / total) * 100);
  const normalized = exact.map(Math.floor);
  const remainder = 100 - normalized.reduce((sum, value) => sum + value, 0);
  const priority = exact
    .map((value, index) => ({ index, fraction: value - Math.floor(value) }))
    .sort((a, b) => b.fraction - a.fraction || a.index - b.index);

  for (let i = 0; i < remainder; i += 1) normalized[priority[i].index] += 1;
  return normalized;
}
