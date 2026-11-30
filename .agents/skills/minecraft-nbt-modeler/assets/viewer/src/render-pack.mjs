import {BlockDefinition, BlockPos, Direction} from '@mattzh72/lodestone'

export function withBookshelfModels(pack){
 const source=pack.assets.blockstates?.chiseled_bookshelf
 if(!source?.multipart)return pack.resources
 // The bundled renderer accepts an implicit AND between different state keys.
 const multipart=source.multipart.map(part=>{
  const terms=part.when?.AND
  if(!Array.isArray(terms)||terms.length!==2)return part
  if(!terms[0]||!terms[1])return part
  const [side,slot]=terms,keys=Object.keys(slot)
  if(Object.keys(side).length!==1||typeof side.facing!=='string'||
     keys.length!==1||!/^slot_[0-5]_occupied$/.test(keys[0]))return part
  return {...part,when:{...side,...slot}}
 })
 const bookshelf=BlockDefinition.fromJson({...source,multipart})
 return {...pack.resources,getBlockDefinition(id){
  return String(id)==='minecraft:chiseled_bookshelf'?bookshelf:pack.resources.getBlockDefinition(id)
 }}
}

const opposite = {
 [Direction.UP]: Direction.DOWN, [Direction.DOWN]: Direction.UP,
 [Direction.NORTH]: Direction.SOUTH, [Direction.SOUTH]: Direction.NORTH,
 [Direction.WEST]: Direction.EAST, [Direction.EAST]: Direction.WEST,
}

function slabFace(state, direction) {
 if (!/^minecraft:[a-z_]+_slab$/.test(String(state.getName()))) return null
 const type = state.getProperty('type') ?? 'bottom'
 if (type === 'double') return 3
 if (type !== 'bottom' && type !== 'top') return null
 if (direction === Direction.DOWN) return type === 'bottom' ? 3 : 0
 if (direction === Direction.UP) return type === 'top' ? 3 : 0
 return type === 'bottom' ? 1 : 2
}

export function installSlabCulling(Builder) {
 const needsCull = Builder.prototype.needsCull
 if (typeof needsCull !== 'function') throw Error('渲染器版本缺少方块遮面接口')
 Builder.prototype.needsCull = function (block, direction) {
  const neighbor = this.structure.getBlock(BlockPos.towards(block.pos, direction))?.state
  if (!neighbor) return false
  if (block.state.isWaterlogged() || neighbor.isWaterlogged()) return needsCull.call(this, block, direction)
  const coverage = slabFace(neighbor, opposite[direction])
  if (coverage === null) return needsCull.call(this, block, direction)
  // Lodestone treats equal block IDs as covering the entire face, even
  // when their slab types differ. Compare the occupied part of each face.
  const face = slabFace(block.state, direction) ?? 3
  return face !== 0 && (coverage & face) === face
 }
}
