import assert from 'node:assert/strict'
import test from 'node:test'
import { highlightContext, highlightText } from '../src/lecture-reading.ts'
import { connect } from '../src/lecture-geometry.ts'

test('classroom highlighting uses original character offsets and the correct subtitle entry', () => {
  const proof = {
    original_spans: [{ entry_id: '42', start: 6, end: 8 }],
    context: [
      { entry_id: '41', start: 0, end: 2, original_text: '查找' },
      { entry_id: '42', start: 3, end: 8, original_text: '😀查找查找' },
      { entry_id: '43', start: 0, end: 2, original_text: '查找' },
    ],
  }
  const hit = highlightContext(proof, 'hits')
  assert.equal(hit.length, 1)
  assert.equal(hit[0].entry.entry_id, '42')
  assert.deepEqual(hit[0].parts, [{ text: '😀查找', hit: false }, { text: '查找', hit: true }])
  const nearby = highlightContext(proof, 'nearby')
  assert.deepEqual(nearby.map(row => row.parts.some(part => part.hit)), [false, true, false])
})

test('missing emphasis cannot manufacture a highlighted passage', () => {
  assert.deepEqual(highlightText('这是原文', '其他文本'), [{ text: '这是原文', hit: false }])
  assert.deepEqual(highlightText('条件：有序', '有序'), [{ text: '条件：', hit: false }, { text: '有序', hit: true }])
})

test('a teaching fact narrows the original evidence to its own cited passage', () => {
  const proof = {
    original_spans: [{entry_id:'1',start:0,end:3}, {entry_id:'2',start:0,end:3}],
    highlight_spans: [{entry_id:'2',start:1,end:3}],
    context: [
      {entry_id:'1',start:0,end:3,original_text:'先说明'},
      {entry_id:'2',start:0,end:3,original_text:'再比较'},
    ],
  }
  const [row] = highlightContext(proof,'hits')
  assert.equal(row.entry.entry_id,'2')
  assert.deepEqual(row.parts,[{text:'再',hit:false},{text:'比较',hit:true}])
})

test('relationship arrows end outside the measured concept pills', () => {
  const start = { x: 100, y: 100 }, end = { x: 300, y: 100 }
  const pill = { width: 100, height: 40 }
  const path = connect(start, end, { x: 200, y: 50 }, pill, pill, 400, 'curve')
  assert.ok(path.from.x > start.x && path.to.x < end.x)
  assert.ok(Math.abs(path.from.x - start.x) > 50 || Math.abs(path.from.y - start.y) > 20)
  assert.ok(Math.abs(path.to.x - end.x) > 50 || Math.abs(path.to.y - end.y) > 20)
  const routed = connect(start, { x: 300, y: 220 }, { x: 390, y: 170 }, pill, pill, 400, 'right')
  assert.ok(routed.from.x > start.x && routed.to.x > end.x)
  assert.match(routed.d, /L392 /)
})
