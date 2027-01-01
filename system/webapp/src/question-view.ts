import type { View } from './api'

export function availableQuestionViews(
  views: Record<View, string | null>,
  roles: Record<string, string>,
): View[] {
  return (['merged', 'ppt', 'sub'] as const).filter(view =>
    Boolean(views[view]) && (view === 'merged' || Boolean(roles[view])),
  )
}
