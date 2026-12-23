#!/usr/bin/env node
import { execFileSync } from 'node:child_process';
import { retrieve } from './policy.mjs';

const seen = new Map();
let searches = 0;
function search(query) {
  if (typeof query !== 'string' || !query.trim() || ++searches > 4)
    throw Error('expected up to four nonempty queries');
  const request = {operation: 'search', query, limit: 10};
  const {context, receipt} = JSON.parse(execFileSync('sess', [JSON.stringify(request)]));
  if (!receipt || (!receipt.ok && !['budget_truncated','no_matches'].includes(receipt.reason_code)
      && receipt.status !== 'empty')) throw Error(receipt?.reason_code ?? 'no provider receipt');
  const hits = context?.hits ?? [];
  for (const hit of hits) seen.set(hit.turn_id, Object.freeze(hit));
  return hits;
}

const selected = retrieve(process.argv[2], search);
if (!Array.isArray(selected) || selected.length > 5 ||
    new Set(selected.map(h => h.turn_id)).size !== selected.length ||
    selected.some(h => !seen.has(h.turn_id))) throw Error('expected up to five distinct returned turns');
const shown = selected.map(h => seen.get(h.turn_id));
if (process.argv.includes('--all')) {
  for (const hit of seen.values()) if (!shown.includes(hit)) shown.push(hit);
}
console.log(JSON.stringify({searches, pool: [...seen.keys()], hits: shown}));
