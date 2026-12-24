import assert from 'node:assert/strict'
import test from 'node:test'
import { layoutNetwork } from '../src/network-layout.ts'

test('the full network groups linked nodes and keeps disconnected groups separate', () => {
  const nodes = ['a', 'b', 'c', 'd', 'e', 'f', 'g'].map(id => ({ id, name: id }))
  const edges = [['a', 'contains', 'b'], ['b', 'contains', 'c'], ['d', 'applied_in', 'e']]
    .map(key => ({ key }))
  const layout = layoutNetwork(nodes, edges, 1.4)
  assert.equal(layout.positions.size, nodes.length)
  assert.equal(new Set([...layout.positions.values()].map(p => `${p.x},${p.y}`)).size, nodes.length)
  const distance = (a, b) => {
    const p = layout.positions.get(a), q = layout.positions.get(b)
    return Math.hypot(p.x - q.x, p.y - q.y)
  }
  assert.ok(distance('a', 'b') < distance('a', 'd'))
  assert.ok(distance('d', 'e') < distance('d', 'f'))
  assert.equal(layout.labelOrder[0], 'b')
  assert.deepEqual(layout, layoutNetwork([...nodes].reverse(), [...edges].reverse(), 1.4))
})
