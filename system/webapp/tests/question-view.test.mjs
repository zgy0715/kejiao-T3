import assert from 'node:assert/strict'
import test from 'node:test'
import { availableQuestionViews } from '../src/question-view.ts'

test('question views follow the selected concept source roles, not only the release',()=>{
  const views={merged:'m',ppt:'p',sub:'s'}
  assert.deepEqual(availableQuestionViews(views,{sub:'reference'}),['merged','sub'])
  assert.deepEqual(availableQuestionViews(views,{ppt:'explained'}),['merged','ppt'])
  assert.deepEqual(availableQuestionViews({merged:'m',ppt:'p',sub:null},{ppt:'explained',sub:'reference'}),['merged','ppt'])
})
