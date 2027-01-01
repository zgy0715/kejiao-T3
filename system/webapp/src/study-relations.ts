export type StudyFilters = {
  state: string; chapter: string; kind: string; cross: string; review: string; query: string
}

export const defaultFilters: StudyFilters = {
  state: 'subtitle_only_candidate', chapter: '', kind: '', cross: '', review: '', query: '',
}

type SearchableRelation = {
  state: string; occurrence_chapters: string[]; type: string; cross_chapter: boolean | null; conditions: string[]
  head: { name: string; aliases: string[] }; tail: { name: string; aliases: string[] }
  review: { status: string; retrieval_reason: string | null; model_completed: boolean } | null
}

export function filterRelations<T extends SearchableRelation>(relations: T[], filters: StudyFilters, labels: Record<string,string>): T[] {
  const term = filters.query.trim().toLowerCase()
  const matchesSource = (r: T) => !filters.state || r.state === filters.state ||
    (filters.state === 'ppt' && r.state !== 'subtitle_only_candidate') ||
    (filters.state === 'sub' && r.state !== 'ppt_only')
  const matchesReview = (r: T) => !filters.review ||
    (filters.review === 'retrieval' ? !!r.review?.retrieval_reason :
      filters.review === 'model' ? !!r.review?.model_completed : r.review?.status === filters.review)
  return relations.filter(r => matchesSource(r) && matchesReview(r) &&
    (!filters.chapter || r.occurrence_chapters.includes(filters.chapter)) &&
    (!filters.kind || r.type === filters.kind) && (!filters.cross || String(r.cross_chapter) === filters.cross) &&
    (!term || [...r.head.aliases, ...r.tail.aliases, labels[r.type] || r.type, ...r.conditions]
      .some(s => s.toLowerCase().includes(term))))
    .sort((a,b) => Number(b.cross_chapter === true) - Number(a.cross_chapter === true) ||
      a.head.name.localeCompare(b.head.name,'zh-CN') || a.tail.name.localeCompare(b.tail.name,'zh-CN'))
}
