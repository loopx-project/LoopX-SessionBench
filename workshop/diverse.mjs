// Keep the first two provider hits. Spend remaining slots on distinct
// observations across the timeline rather than near-duplicate recent turns.
export function retrieve(query, search) {
  const hits = search(query);
  if (hits.length <= 5) return hits;
  const tokens = hits.map(h => new Set(h.snippet.toLowerCase().match(/[\p{L}\d_]+/gu) ?? []));
  const times = hits.map(h => Number(h.turn_id.slice(1)));
  const span = Math.max(...times) - Math.min(...times) || 1;
  const chosen = [0, 1];
  function distance(i, j) {
    const a = tokens[i], b = tokens[j];
    const overlap = [...a].filter(t => b.has(t)).length;
    const novelty = 1 - overlap / Math.max(1, a.size + b.size - overlap);
    return novelty + Math.abs(times[i] - times[j]) / span;
  }
  function utility(i) {
    const separation = Math.min(...chosen.map(j => distance(i, j)));
    return separation * Math.log2(tokens[i].size + 2);
  }
  while (chosen.length < 5) {
    const candidates = hits.map((_, i) => i).filter(i => !chosen.includes(i));
    chosen.push(candidates.sort((a, b) => utility(b) - utility(a))[0]);
  }
  return chosen.map(i => hits[i]);
}
