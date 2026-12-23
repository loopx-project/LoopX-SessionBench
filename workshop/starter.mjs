// Replace this policy. search returns only scoped, redacted provider hits.
export function retrieve(query, search) {
  return search(query).slice(0, 5);
}
