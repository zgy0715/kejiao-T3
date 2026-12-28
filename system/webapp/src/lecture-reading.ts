import type { Proof, SourceExcerpt, SourceSpan } from './api'

export type TextPart = { text: string; hit: boolean }
export type ContextRow = { entry: SourceExcerpt; parts: TextPart[] }

export function highlightText(text: string, emphasis: string): TextPart[] {
  const start = emphasis ? text.indexOf(emphasis) : -1
  if (start < 0) return [{ text, hit: false }]
  return [
    { text: text.slice(0, start), hit: false },
    { text: emphasis, hit: true },
    { text: text.slice(start + emphasis.length), hit: false },
  ].filter(part => part.text.length)
}

function samePosition(a: SourceSpan, b: SourceSpan) {
  return a.entry_id !== undefined ? a.entry_id === b.entry_id :
    a.page_no !== undefined && b.entry_id === undefined && a.page_no === b.page_no
}

function parts(entry: SourceExcerpt, spans: SourceSpan[]): TextPart[] {
  // Original source offsets are Unicode character positions, not UTF-16 offsets.
  const chars = Array.from(entry.original_text)
  const stop = Math.min(entry.end, entry.start + chars.length)
  const intervals = spans.filter(span => samePosition(entry, span))
    .map(span => [Math.max(entry.start, span.start) - entry.start, Math.min(stop, span.end) - entry.start])
    .filter(([a, b]) => a < b).sort((a, b) => a[0] - b[0])
  const joined: number[][] = []
  for (const interval of intervals) {
    const previous = joined.at(-1)
    if (previous && interval[0] <= previous[1]) previous[1] = Math.max(previous[1], interval[1])
    else joined.push(interval)
  }
  const result: TextPart[] = []
  let cursor = 0
  for (const [a, b] of joined) {
    if (a > cursor) result.push({ text: chars.slice(cursor, a).join(''), hit: false })
    result.push({ text: chars.slice(a, b).join(''), hit: true })
    cursor = b
  }
  if (cursor < chars.length) result.push({ text: chars.slice(cursor).join(''), hit: false })
  return result
}

export function highlightContext(proof: Pick<Proof, 'context' | 'original_spans'> & { highlight_spans?: SourceSpan[] }, mode: 'hits' | 'nearby' | 'all'): ContextRow[] {
  const rows = proof.context.map(entry => ({ entry, parts: parts(entry, proof.highlight_spans ?? proof.original_spans) }))
  const hits = rows.flatMap((r, i) => r.parts.some(p => p.hit) ? [i] : [])
  const selected = new Set(hits.flatMap(i => mode === 'nearby' ? [i-2, i-1, i, i+1, i+2] : [i]))
  return mode === 'all' ? rows : rows.filter((_, i) => selected.has(i))
}

export function subtitleTime(ms: number, precise = false) {
  const h = Math.floor(ms / 3600000), m = Math.floor(ms / 60000) % 60, s = Math.floor(ms / 1000) % 60
  const time = (h ? [h, m, s] : [m, s]).map(n => String(n).padStart(2, '0')).join(':')
  return precise ? time + '.' + String(ms % 1000).padStart(3, '0') : time
}

export function proofLocation(proof: Proof & { highlight_spans?: SourceSpan[] }) {
  if (proof.page_refs.length) return '第 ' + proof.page_refs.join('、') + ' 页'
  const refs = proof.highlight_spans ? proof.time_refs.filter(ref => proof.highlight_spans!.some(span=>span.entry_id===ref.entry_id)) : proof.time_refs
  const entries = refs.map(ref => ref.entry_id)
  if (!entries.length) return '原文依据'
  const range = entries.length === 1 ? entries[0] : entries[0] + '–' + entries.at(-1)
  return subtitleTime(refs[0].start_ms) + ' · 第 ' + range + ' 条'
}
