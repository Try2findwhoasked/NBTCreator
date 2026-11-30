import {test} from 'node:test'
import assert from 'node:assert/strict'
import {readFileSync} from 'node:fs'
import {installSlabCulling,withBookshelfModels} from '../../.agents/skills/minecraft-nbt-modeler/assets/viewer/src/render-pack.mjs'

const assetFile=new URL('../../.agents/skills/minecraft-nbt-modeler/assets/viewer/node_modules/@mattzh72/lodestone/assets/default-pack/assets.json',import.meta.url)

test('the bookshelf resolves all six empty or occupied faces from the bundled assets',()=>{
 const assets=JSON.parse(readFileSync(assetFile,'utf8'))
 const pack={assets,resources:{getBlockDefinition:id=>id}}
 const resources=withBookshelfModels(pack)
 const book=resources.getBlockDefinition('minecraft:chiseled_bookshelf')
 for(const [facing,angle] of [['north',0],['east',90],['south',180],['west',270]]){
  const slots=Object.fromEntries(Array.from({length:6},(_,id)=>[`slot_${id}_occupied`,id===2?'true':'false']))
  const variants=book.getModelVariants({facing,...slots})
  assert.equal(variants.length,7)
  assert.equal(variants.filter(row=>row.model.includes('_empty_slot_')).length,5)
  assert.ok(variants.some(row=>row.model.endsWith('_occupied_slot_top_right')))
  assert.ok(variants.every(row=>row.y===angle))
 }
 assert.equal(resources.getBlockDefinition('minecraft:bookshelf'),'minecraft:bookshelf')
})

test('a partial slab only culls a face it fully covers',()=>{
 const block=(type, name='minecraft:stone_brick_slab', wet=false)=>({
  getName:()=>name, getProperty:key=>key==='type'?type:undefined, isWaterlogged:()=>wet,
 })
 class Builder {
  needsCull(){ return 'original' }
 }
 installSlabCulling(Builder)
 function cull(owner,neighbor,side){
  const builder=new Builder()
  builder.structure={getBlock:()=>({state:neighbor})}
  return builder.needsCull({pos:[0,0,0], state:owner},side)
 }
 const bottom=block('bottom'), top=block('top'), double=block('double')
 const stone=block(undefined,'minecraft:stone_bricks')
 for(const side of ['east','west','north','south']){
  assert.equal(cull(double,bottom,side),false)
  assert.equal(cull(double,top,side),false)
  assert.equal(cull(bottom,top,side),false)
  assert.equal(cull(bottom,bottom,side),true)
  assert.equal(cull(top,top,side),true)
  assert.equal(cull(bottom,double,side),true)
  assert.equal(cull(stone,bottom,side),false)
 }
 assert.equal(cull(double,bottom,'up'),true)
 assert.equal(cull(double,bottom,'down'),false)
 assert.equal(cull(double,top,'down'),true)
 assert.equal(cull(double,top,'up'),false)
 assert.equal(cull(double,block('bottom',undefined,true),'east'),'original')
 assert.equal(cull(double,stone,'east'),'original')
})
