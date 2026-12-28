import { useEffect, useState } from 'react'

export type View = 'ppt' | 'sub' | 'merged'
export type Meta = {
  lecture_title?: string
  chunk_count: number
  trial_notes: Record<string, string>
  course_id: string
  scope_id: string
  release_id: string
  purpose: string
  views: Record<View, string | null>
  chapters: string[]
  coverage: Record<string, string>
  redirects: Record<string, string>
  comparison_ids: string[]
  comparison_unavailable_reason: string | null
}
export type Concept = {
  id: string
  name: string
  names: string[]
  roles: Record<string, string>
  chapter: string | null
  explained: boolean
  mentions: string[]
  x: number
  y: number
}
export type Edge = {
  id: string
  key: [string, string, string]
  sources: string[]
  state: string | null
  conflicts: string[]
}
export type Graph = {
  nodes: Concept[]
  edges: Edge[]
  featured_relations: string[]
  total: number
  neighbour_total: number
  truncated: boolean
}
export type Target = { lecture: string; entry_id: string; video_asset_id: string; play_ms: number }
export type SourceSpan = { start: number; end: number; page_no?: number; entry_id?: string; start_ms?: number; end_ms?: number }
export type SourceExcerpt = SourceSpan & { original_text: string }
export type Proof = {
  source: string
  quote: string
  filename: string
  evidence_id: string
  condition?: string
  time_refs: { entry_id: string; start_ms: number; end_ms: number }[]
  page_refs: number[]
  preview_ids: Record<string, string>
  original_id: string | null
  targets: Target[]
  original_spans: SourceSpan[]
  context: SourceExcerpt[]
}
export type Detail = {
  node: Concept
  learning_card: { blocks: { source: string; text: string; evidence_id: string }[] }
  evidence: Proof[]
  featured_relations: string[]
  total: number
  relations: Edge[]
}
export type Params = Record<string, string>

export const types: Params = {
  contains: '包含',
  prerequisite: '先修',
  applied_in: '应用于',
  contrasts: '对比',
}
export const sources: Params = {
  merged: '融合',
  ppt: '课件',
  sub: '字幕',
  shared: '共同检出',
  ppt_only: '仅课件检出',
  subtitle_only_candidate: '字幕独有候选',
  complete: '完整',
  partial: '部分覆盖',
  unknown: '待核对',
  failed: '处理失败',
}
export const courseName = (m: Pick<Meta, 'course_id'>) =>
  m.course_id === 'ds' ? '数据结构与算法' : m.course_id === 'db' ? '数据库系统原理' : m.course_id
export const chapterName = (s: string | null) =>
  s ? '第 ' + s.split(':').at(-1)?.replace(/^ch0*(\d+)$/, '$1') + ' 章' : '归属待定'
export const pin = (m: Meta, view: View = 'merged') => ({
  course: m.course_id,
  release_id: m.release_id,
  view,
  snapshot_id: m.views[view]!,
})
export const url = (path: string, p: Params) =>
  path + '?' + new URLSearchParams(Object.entries(p).filter(([, v]) => v))
export function useData<T>(path: string | null): { data?: T; error?: string } {
  const [state, setState] = useState<{ key: string; data?: T; error?: string }>()
  useEffect(() => {
    if (!path) return
    const ctrl = new AbortController()
    fetch(path, { signal: ctrl.signal, cache: 'no-store' })
      .then(async (r) => {
        const data = await r.json()
        if (!r.ok)
          throw Error(
            r.status === 409
              ? '版本不兼容，请重新选择课程'
              : r.status === 404
                ? '内容不存在，或当前版本已移除'
                : data.error,
          )
        if (!ctrl.signal.aborted) setState({ key: path, data })
      })
      .catch((e) => {
        if (!ctrl.signal.aborted) setState({ key: path, error: e.message })
      })
    return () => ctrl.abort()
  }, [path])
  return state?.key === path ? state : {}
}
