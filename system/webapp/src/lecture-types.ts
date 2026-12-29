import type { Proof, SourceSpan } from './api'
import type { Route } from './lecture-geometry'

export type Tone = 'green' | 'blue' | 'ochre' | 'violet' | 'rose'
export type LayoutTheme = {
  id: string; title: string; tone: Tone; desktop: number[]; compact: number[]
}
export type LayoutNode = {
  concept_id: string; group: string; display: string; style: 'major' | 'feature' | 'normal' | 'long'
  desktop: number[]; compact: number[]
}
export type LayoutRelation = {
  relation_id: string; label: string | null; desktop: number[]; compact: number[]; compact_route: Route
}
export type LessonLayout = {
  id: string; title: string; chapter_id: string; start_id: string; question: string; compact_height: number
  scope_level?: 'lecture'|'chapter'
  groups: LayoutTheme[]; nodes: LayoutNode[]; edges: LayoutRelation[]
}
export type LectureMapResult = { available: false } | {
  available: true; layout: LessonLayout; total_nodes: number; total_edges: number
}
export type Selection = { kind: 'concept' | 'relation'; id: string; proofIndex: number }
export type ReadingItem = Proof & {
  owner_id: string; highlight: string; reading_role: 'explanation' | 'relation' | 'reference' | 'endpoint' | 'pending'
  asset_pages: Record<string, string>
  highlight_spans?: SourceSpan[]
}
export type TeachingFact = {
  fact_id: string; section: 'summary'|'definition'|'relation'|'condition'|'method'|'step'|'property'|'example';
  text: string; source: 'ppt'|'sub'; conditions: string[];
  citations: { evidence_id: string; proof_index: number }[]
}
export type LectureReading = {
  kind: 'concept' | 'relation'; id: string; items: ReadingItem[]; warning: string | null; explained: boolean
  teaching?: { teaching_id: string | null; facts: TeachingFact[]; review_count?: number }
}
