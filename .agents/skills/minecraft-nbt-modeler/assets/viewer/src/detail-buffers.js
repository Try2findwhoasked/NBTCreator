import { Color, DataTexture, RawShaderMaterial, RedFormat, WebGLRenderTarget } from 'three'

export const DETAIL_LAYERS = ['depth', 'normal', 'block']
const MAX_CODE = 16777215

const vertexShader = `
  precision highp float;
  uniform mat4 projectionMatrix;
  uniform mat4 modelViewMatrix;
  uniform mat4 modelMatrix;
  attribute vec3 position;
  attribute vec3 normal;
  attribute vec3 blockPos;
  attribute vec2 uv;
  attribute vec4 texLimit;
  varying vec3 worldNormal;
  varying vec3 block;
  varying vec2 surfaceUv;
  varying vec4 surfaceLimit;

  void main() {
    worldNormal = mat3(modelMatrix) * normal;
    block = blockPos;
    surfaceUv = uv;
    surfaceLimit = texLimit;
    gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
  }
`
const fragmentShader = `
  precision highp float;
  uniform int pass;
  uniform vec3 size;
  uniform sampler2D atlas;
  uniform float pixelSize;
  uniform bool useGlazingMask;
  uniform sampler2D glazingMask;
  uniform vec2 glazingMaskSize;
  varying vec3 worldNormal;
  varying vec3 block;
  varying vec2 surfaceUv;
  varying vec4 surfaceLimit;

  vec3 pack24(float value) {
    float high = floor(value / 65536.0);
    float mid = floor((value - high * 65536.0) / 256.0);
    return vec3(high, mid, value - high * 65536.0 - mid * 256.0) / 255.0;
  }

  void main() {
    vec2 sampleUv = clamp(surfaceUv, surfaceLimit.xy + 0.5 * pixelSize,
      surfaceLimit.zw - 0.5 * pixelSize);
    vec3 pos = floor(block + 0.5);
    float index = pos.x + size.x * (pos.y + size.y * pos.z);
    if (texture2D(atlas, sampleUv).a < 0.01) {
      if (!useGlazingMask) discard;
      float row = floor(index / glazingMaskSize.x);
      vec2 pixel = vec2(index - row * glazingMaskSize.x, row);
      if (texture2D(glazingMask, (pixel + 0.5) / glazingMaskSize).r < 0.5) discard;
    }
    vec3 encoded;
    if (pass == 0) {
      encoded = pack24(floor(gl_FragCoord.z * 16777215.0));
    } else if (pass == 1) {
      encoded = normalize(worldNormal) * 0.5 + 0.5;
    } else {
      encoded = pack24(index);
    }
    gl_FragColor = vec4(encoded, 1.0);
  }
`

function encodeRows(bytes, width, height) {
  const stride = width * 4
  let bytesAsText = ''
  // WebGL readback starts at the lower left. Store rows in PNG order.
  for (let offset = (height - 1) * stride; offset >= 0; offset -= stride) {
    bytesAsText += String.fromCharCode(...bytes.subarray(offset, offset + stride))
  }
  return btoa(bytesAsText)
}

function glazingMask(blocks, size, textureLimit) {
  const positions = blocks.flatMap(([position, state]) => {
    const name = state.split('[', 1)[0]
    return /^(?:minecraft:)?(?:glass(?:_pane)?|tinted_glass|[a-z_]+_stained_glass(?:_pane)?)$/.test(name)
      ? [position] : []
  })
  if (positions.length === 0) return null
  const volume = size[0] * size[1] * size[2]
  const width = Math.ceil(Math.sqrt(volume))
  const height = Math.ceil(volume / width)
  if (width > textureLimit || height > textureLimit) {
    throw new Error('Model glazing mask exceeds the GPU texture limit')
  }
  const mask = new Uint8Array(width * height)
  for (const [x, y, z] of positions) {
    mask[x + size[0] * (y + size[1] * z)] = 255
  }
  const texture = new DataTexture(mask, width, height, RedFormat)
  texture.needsUpdate = true
  return { texture, width, height }
}

export function captureDetailBuffers(lodestone, size, width, height, blocks = null) {
  const { renderer, structureScene, camera } = lodestone
  if (!camera.isOrthographicCamera || width > 512 || height > 512) {
    throw new Error('Detail buffers require an orthographic view of at most 512 × 512 pixels')
  }
  if (size.reduce((volume, axis) => volume * axis, 1) > MAX_CODE + 1) {
    throw new Error('Model canvas exceeds the 24-bit detail buffer block index')
  }
  const mask = blocks ? glazingMask(blocks, size, renderer.capabilities.maxTextureSize) : null
  const target = new WebGLRenderTarget(width, height)
  const material = new RawShaderMaterial({
    vertexShader, fragmentShader,
    uniforms: {
      pass: { value: 0 }, size: { value: size },
      atlas: { value: lodestone.atlasTexture }, pixelSize: { value: lodestone.pixelSize },
      useGlazingMask: { value: false },
      glazingMask: { value: mask?.texture ?? lodestone.atlasTexture },
      glazingMaskSize: { value: mask ? [mask.width, mask.height] : [1, 1] },
    },
  })
  const previousTarget = renderer.getRenderTarget()
  const previousOverride = structureScene.overrideMaterial
  const clearColor = renderer.getClearColor(new Color())
  const clearAlpha = renderer.getClearAlpha()
  try {
    renderer.setRenderTarget(target)
    renderer.setClearColor(0, 0)
    structureScene.overrideMaterial = material
    const readLayers = () => {
      const layers = {}
      const bytes = new Uint8Array(width * height * 4)
      for (const [pass, name] of DETAIL_LAYERS.entries()) {
        material.uniforms.pass.value = pass
        renderer.clear()
        renderer.render(structureScene, camera)
        renderer.readRenderTargetPixels(target, 0, 0, width, height, bytes)
        layers[name] = encodeRows(bytes, width, height)
      }
      return layers
    }
    const layers = readLayers()
    material.uniforms.useGlazingMask.value = Boolean(mask)
    const glazingLayers = mask ? readLayers() : layers
    return { layers, near: camera.near, far: camera.far, size,
      ...(blocks ? { glazingLayers } : {}) }
  } finally {
    structureScene.overrideMaterial = previousOverride
    renderer.setRenderTarget(previousTarget)
    renderer.setClearColor(clearColor, clearAlpha)
    material.dispose()
    target.dispose()
    mask?.texture.dispose()
  }
}
