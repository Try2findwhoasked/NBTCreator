const axes = [0, 1, 2]
const maxBoxes = 32
const maxCells = 65536

export function inBox(box, position) {
  return axes.every(i => box.lo[i] <= position[i] && position[i] <= box.hi[i])
}

export function validEditSelection(shape, bounds) {
  const point = value => Array.isArray(value) && value.length === 3 && value.every(Number.isSafeInteger)
  const validBox = box => box && Object.keys(box).length === 2
    && point(box.lo) && point(box.hi) && axes.every(i => box.lo[i] <= box.hi[i])
  return validBox(bounds) && cells(bounds) <= maxCells && shape && Object.keys(shape).length === 2
    && ['include','exclude'].every(part => Array.isArray(shape[part]) && shape[part].length <= maxBoxes
      && shape[part].every(box => validBox(box) && inBox(bounds,box.lo) && inBox(bounds,box.hi)))
    && shape.include.length > 0
}

export function inShape(shape, position) {
  return shape.include.some(box => inBox(box, position)) && !shape.exclude.some(box => inBox(box, position))
}

function intersection(a, b) {
  const lo = axes.map(i => Math.max(a.lo[i], b.lo[i]))
  const hi = axes.map(i => Math.min(a.hi[i], b.hi[i]))
  return axes.every(i => lo[i] <= hi[i]) ? {lo, hi} : null
}

function difference(box, removed) {
  const overlap = intersection(box, removed)
  if (!overlap) return [box]
  const pieces = []
  const remaining = structuredClone(box)
  for (const i of axes) {
    if (remaining.lo[i] < overlap.lo[i]) {
      const low = structuredClone(remaining)
      low.hi[i] = overlap.lo[i] - 1
      pieces.push(low)
      remaining.lo[i] = overlap.lo[i]
    }
    if (remaining.hi[i] > overlap.hi[i]) {
      const high = structuredClone(remaining)
      high.lo[i] = overlap.hi[i] + 1
      pieces.push(high)
      remaining.hi[i] = overlap.hi[i]
    }
  }
  return pieces
}

function cells(bounds) {
  return bounds.lo.reduce((count, n, i) => count * (bounds.hi[i] - n + 1), 1)
}

function *points(bounds) {
  const [x0,y0,z0] = bounds.lo
  const [x1,y1,z1] = bounds.hi
  for (let y = y0; y <= y1; y++)
    for (let z = z0; z <= z1; z++)
      for (let x = x0; x <= x1; x++) yield [x,y,z]
}

export function changeEditSelection(current, picked, mode) {
  if (mode === 'replace') {
    if (cells(picked) > maxCells) throw Error('选区超过 65536 格，请重新选择更小范围')
    return picked
  }
  if (!current) throw Error('请先确定基础选区')
  const {include, exclude} = current.shape ?? {include:[{lo:current.lo, hi:current.hi}], exclude:[]}
  let shape, bounds
  if (mode === 'add') {
    bounds = {lo:axes.map(i => Math.min(current.lo[i], picked.lo[i])), hi:axes.map(i => Math.max(current.hi[i], picked.hi[i]))}
    shape = {include:[...include,picked], exclude:exclude.flatMap(box => difference(box,picked))}
  } else {
    const clipped = intersection(current, picked)
    if (!clipped) throw Error('减选范围需要与当前选区相交')
    bounds = {lo:current.lo, hi:current.hi}
    shape = {include, exclude:[...exclude,clipped]}
  }
  if (shape.include.length > maxBoxes || shape.exclude.length > maxBoxes) throw Error('选区最多包含 32 个加入范围和 32 个扣除范围')
  if (cells(bounds) > maxCells) throw Error('选区包围盒超过 65536 格，请拆开编辑')
  for (const position of points(bounds)) if (inShape(shape, position)) return {...bounds, shape}
  throw Error('减选后没有可写方块')
}

const faceCorners = [
  [[0,0,0],[0,0,1],[0,1,1],[0,1,0]], [[1,0,0],[1,1,0],[1,1,1],[1,0,1]],
  [[0,0,0],[1,0,0],[1,0,1],[0,0,1]], [[0,1,0],[0,1,1],[1,1,1],[1,1,0]],
  [[0,0,0],[0,1,0],[1,1,0],[1,0,0]], [[0,0,1],[1,0,1],[1,1,1],[0,1,1]],
]

export function editSelectionTriangles({lo,hi,shape}) {
  const vertices = []
  for (const position of points({lo,hi})) {
    if (!inShape(shape, position)) continue
    for (const [face, corners] of faceCorners.entries()) {
      const neighbor = [...position]
      neighbor[Math.floor(face / 2)] += face % 2 ? 1 : -1
      if (inShape(shape, neighbor)) continue
      for (const corner of [0,1,2,0,2,3]) {
        vertices.push(...axes.map(i => position[i] + corners[corner][i]))
      }
    }
  }
  return vertices
}
