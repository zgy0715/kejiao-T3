import assert from 'node:assert/strict'
import test from 'node:test'
import { filterRelations, defaultFilters } from '../src/study-relations.ts'

const make = (id, state, review, cross_chapter, chapter) => ({ id, state, review, cross_chapter,
  occurrence_chapters: [chapter], type: 'applied_in', conditions: ['有序'],
  head: { name: '查找', aliases: ['查找', '检索'] }, tail: { name: '线性表', aliases: ['线性表'] } })
const rows = [make('a','shared',null,false,'ch04'), make('b','ppt_only',null,null,'ch04'),
  make('c','subtitle_only_candidate',{status:'pending',retrieval_reason:null,model_completed:false},true,'ch05'),
  make('d','subtitle_only_candidate',{status:'complete',retrieval_reason:'no_candidate_pages',model_completed:false},false,'ch05')]
const labels = { applied_in: '应用于' }

test('study source totals include the shared edges and filters never mutate the original collection', () => {
  assert.deepEqual(filterRelations(rows,{...defaultFilters,state:'ppt'},labels).map(r=>r.id), ['a','b'])
  assert.deepEqual(filterRelations(rows,{...defaultFilters,state:'sub'},labels).map(r=>r.id), ['c','a','d'])
  assert.deepEqual(rows.map(r=>r.id), ['a','b','c','d'])
})

test('study evidence filtering distinguishes retrieval insufficiency from pending model judgments', () => {
  assert.deepEqual(filterRelations(rows,{...defaultFilters,review:'pending',query:'检索',chapter:'ch05',cross:'true'},labels).map(r=>r.id), ['c'])
  assert.deepEqual(filterRelations(rows,{...defaultFilters,review:'retrieval'},labels).map(r=>r.id), ['d'])
  assert.deepEqual(filterRelations(rows,{...defaultFilters,review:'model'},labels), [])
})
