import assert from 'node:assert/strict'
import test from 'node:test'
import { resolveRelease, learningTarget, materialTarget, materialMatches, originParams, recordSelection } from '../src/navigation.ts'

const tree={course_id:'ds', release_id:'tree',purpose:'learning',chapters:['chapter:ds:ch04'],views:{merged:'tm',ppt:'tp',sub:'ts'}}
const sorting={course_id:'ds',release_id:'sort',purpose:'learning',chapters:['chapter:ds:ch06'],views:{merged:'sm',ppt:'sp',sub:'ss'}}
const diagnostic={course_id:'db',release_id:'db-trial',purpose:'trial',chapters:['chapter:db:ch03'],views:{merged:'dm',ppt:'dp',sub:null}}
const releases=[tree,sorting,diagnostic]
const query=s=>new URLSearchParams(s)

test('formal student navigation never silently changes to another course or trial',()=>{
  assert.equal(resolveRelease(query('course=db'),releases,releases,'/learn'),undefined)
  assert.equal(resolveRelease(query('course=ds&chapter=chapter:ds:ch06'),releases,releases,'/learn'),sorting)
  assert.equal(resolveRelease(query('course=db&release_id=tree'),releases,releases,'/learn'),undefined)
  assert.equal(resolveRelease(query('course=db&release_id=db-trial'),releases,releases,'/learn'),diagnostic)
  assert.deepEqual(learningTarget(query('course=db&view=ppt'),undefined,'/course-map'),{course:'db',view:'ppt'})
})

test('materials navigation identifies the selected chapter and keeps the return context',()=>{
  const q=query('course=ds&release_id=sort&view=sub&concept_id=x&map_course=ds&map_bridge=b&map_view=sub')
  const target=materialTarget(q,sorting,'/learn')
  assert.deepEqual(target,{course:'ds',release_id:'sort',view:'sub',snapshot_id:'ss',
    chapter:'chapter:ds:ch06',concept_id:'x',map_course:'ds',map_bridge:'b',map_view:'sub'})
  assert.equal(materialMatches({course_id:'ds',chapter_id:'chapter:ds:ch05'},query(new URLSearchParams(target))),false)
  assert.equal(materialMatches({course_id:'ds',chapter_id:'chapter:ds:ch05'},query('course=ds')),true)
  assert.equal(materialMatches({course_id:'ds',chapter_id:'chapter:ds:ch05'},query('course=db')),false)
})

test('changing the learning selection replaces obsolete concept or relation parameters',()=>{
  const q=query('map_course=ds&map_bridge=bridge&map_view=ppt&concept_id=old&graph_scope=full')
  assert.deepEqual(originParams(q),{map_course:'ds',map_bridge:'bridge',map_view:'ppt',graph_scope:'full'})
  const updated=recordSelection(q,tree,'ppt',false,{kind:'relation',id:'edge'})
  assert.deepEqual(updated,{course:'ds',release_id:'tree',view:'ppt',snapshot_id:'tp',
    map_course:'ds',map_bridge:'bridge',map_view:'ppt',relation_id:'edge'})
})
