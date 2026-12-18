// 单元/自测：npx node scripts/test.mjs
// 用临时目录做隔离的 studio 数据目录（通过 DSH_SVS_CONFIG / DSH_SVS_USER_WORKFLOWS 重定向）。
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync, readdirSync, existsSync, rmSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { tmpdir } from 'node:os'
import { fileURLToPath } from 'node:url'
import assert from 'node:assert/strict'
import { createHash } from 'node:crypto'
import { installPack, installWorkflows, mergeStudioConfig, resolveStudioPaths, PREFERRED_FAMILIES, BUNDLED_WORKFLOWS_DIR } from '../lib/pack.js'
import { apply } from '../index.js'

const here = dirname(fileURLToPath(import.meta.url))
const root = dirname(here)

function tmpEnv() {
  const dir = mkdtempSync(join(tmpdir(), 'sulfur3-test-'))
  const env = {
    ...process.env,
    HOME: dir,
    DSH_SVS_CONFIG: join(dir, 'dsh-short-video-studio.json'),
    DSH_SVS_USER_WORKFLOWS: join(dir, 'workflows'),
  }
  return { dir, env }
}

let n = 0
function test(name, fn) {
  fn()
  n += 1
  console.log(`ok ${n} - ${name}`)
}

// ---- 0. 内置清单的基本合法性（不依赖 studio 的内部校验器）----
test('bundled workflows: 15 files, valid JSON, expected ids/capabilities/tiers', () => {
  const files = readdirSync(BUNDLED_WORKFLOWS_DIR).filter((f) => f.endsWith('.json')).sort()
  assert.equal(files.length, 15)
  const seen = new Set()
  for (const f of files) {
    const m = JSON.parse(readFileSync(join(BUNDLED_WORKFLOWS_DIR, f), 'utf8'))
    assert.equal(m.id + '.json', f)
    assert.ok(seen.add(m.id))
    assert.ok(['video.image2image', 'video.image2video', 'video.reference2video', 'video.text2video'].includes(m.capability) || m.capability.startsWith('video.'))
    assert.ok(['fast', 'balanced', 'quality'].includes(m.tier))
    assert.ok(m.graph && Object.keys(m.graph).length > 15)
    assert.equal(m.runner, 'comfyui')
    assert.ok(m.params.prompt && m.params.width && m.params.height && m.params.length && m.params.seed)
  }
  for (const fam of ['i2v', 'flf2v', 'r2v', 'avatar', 't2v']) {
    for (const tier of ['fast', 'balanced', 'quality']) assert.ok(seen.has(`sulphur3-${fam}-${tier}`), fam + tier)
  }
})

// ---- 1. 首次安装 ----
test('fresh install writes 15 workflows + sets preferred', () => {
  const { env } = tmpEnv()
  const r = installPack({}, env)
  assert.equal(r.workflows.installed.length, 15)
  assert.equal(r.workflows.skipped.length, 0)
  assert.equal(r.config.changed, true)
  const files = readdirSync(r.workflowsDir).filter((f) => f.endsWith('.safetensors') === false && f.endsWith('.json'))
  assert.ok(files.includes('sulphur3-i2v-fast.json'))
  const marker = JSON.parse(readFileSync(join(r.workflowsDir, '.sulphur3-workflows.json'), 'utf8'))
  assert.equal(Object.keys(marker.files).length, 15)
  const cfg = JSON.parse(readFileSync(r.cfgPath, 'utf8'))
  assert.deepEqual(cfg.preferred['video.image2video'], PREFERRED_FAMILIES['video.image2video'])
  assert.deepEqual(cfg.preferred['video.reference2video'], ['sulphur3-r2v', 'sulphur3-avatar'])
  assert.deepEqual(cfg.preferred['video.text2video'], ['sulphur3-t2v'])
  assert.equal(typeof cfg.baseUrl, 'undefined') // 空 baseUrl 不写
})

// ---- 2. 幂等 ----
test('second run is a no-op (unchanged 15, config unchanged)', () => {
  const { env } = tmpEnv()
  installPack({}, env)
  const r2 = installPack({}, env)
  assert.equal(r2.workflows.unchanged.length, 15)
  assert.equal(r2.workflows.installed.length + r2.workflows.updated.length, 0)
  assert.equal(r2.config.changed, false)
})

// ---- 3. 用户改动不被覆盖 ----
test('user-modified workflow is skipped unless force', () => {
  const { env } = tmpEnv()
  const r = installPack({}, env)
  const p = join(r.workflowsDir, 'sulphur3-i2v-fast.json')
  const edited = readFileSync(p, 'utf8') + '\n'
  writeFileSync(p, edited)
  const r2 = installPack({}, env)
  assert.ok(r2.workflows.skipped.includes('sulphur3-i2v-fast.json'))
  assert.equal(readFileSync(p, 'utf8'), edited)
  const r3 = installPack({ force: true }, env)
  assert.ok(r3.workflows.updated.includes('sulphur3-i2v-fast.json'))
  assert.notEqual(readFileSync(p, 'utf8'), edited)
})

// ---- 4. 升级：我们装过的旧版本会被替换 ----
test('previous pack-installed version is updated on upgrade', () => {
  const { env } = tmpEnv()
  const r = installPack({}, env)
  const p = join(r.workflowsDir, 'sulphur3-t2v-fast.json')
  // 模拟旧版本：文件内容改成旧版，并把 marker 里的哈希记为旧版
  const oldContent = readFileSync(p, 'utf8').replace('"version": 1', '"version": 1 ')
  writeFileSync(p, oldContent)
  const markerPath = join(r.workflowsDir, '.sulphur3-workflows.json')
  const marker = JSON.parse(readFileSync(markerPath, 'utf8'))
  marker.files['sulphur3-t2v-fast.json'] = createHash('sha256').update(oldContent).digest('hex')
  writeFileSync(markerPath, JSON.stringify(marker))
  const r2 = installPack({}, env)
  assert.ok(r2.workflows.updated.includes('sulphur3-t2v-fast.json'))
})

// ---- 5. 已有配置保留 + 合并 ----
test('existing studio config: user preferred families kept behind sulphur3, baseUrl/assetOverrides merged', () => {
  const { env } = tmpEnv()
  mkdirSync(dirname(env.DSH_SVS_CONFIG), { recursive: true })
  writeFileSync(env.DSH_SVS_CONFIG, JSON.stringify({
    baseUrl: 'http://localhost:8188',
    preferred: { 'video.image2video': ['minimax-h3-i2v'], 'image.text2image': ['qwen-image-21-t2i'] },
    assetOverrides: { 'minimax-h3-i2v': { unet: 'old.safetensors', vae: 'keepvae.safetensors' } },
    customField: 123,
  }, null, 2))
  const r = installPack({ baseUrl: 'http://spark:8188', assetOverrides: { 'minimax-h3-i2v': { unet: 'new.safetensors' } } }, env)
  const cfg = JSON.parse(readFileSync(env.DSH_SVS_CONFIG, 'utf8'))
  assert.equal(cfg.baseUrl, 'http://spark:8188')
  assert.deepEqual(cfg.preferred['video.image2video'], ['sulphur3-i2v', 'sulphur3-flf2v', 'minimax-h3-i2v'])
  assert.deepEqual(cfg.preferred['image.text2image'], ['qwen-image-21-t2i']) // 不碰其它能力
  assert.equal(cfg.assetOverrides['minimax-h3-i2v'].unet, 'new.safetensors')
  assert.equal(cfg.assetOverrides['minimax-h3-i2v'].vae, 'keepvae.safetensors') // 其余键保留
  assert.equal(cfg.customField, 123) // 未知字段保留
  assert.equal(r.config.changed, true)
})

// ---- 6. prefer=false 不改 preferred ----
test('prefer:false leaves preferred untouched', () => {
  const { env } = tmpEnv()
  installPack({ prefer: false }, env)
  assert.equal(existsSync(env.DSH_SVS_CONFIG), false)
})

// ---- 7. apply() 入口 ----
test('index.js apply() runs installPack and swallows errors', () => {
  const { env } = tmpEnv()
  const old = { config: process.env.DSH_SVS_CONFIG, wf: process.env.DSH_SVS_USER_WORKFLOWS, home: process.env.HOME }
  process.env.DSH_SVS_CONFIG = env.DSH_SVS_CONFIG
  process.env.DSH_SVS_USER_WORKFLOWS = env.DSH_SVS_USER_WORKFLOWS
  process.env.HOME = env.HOME
  try {
    apply(null, {})
    assert.ok(existsSync(join(env.DSH_SVS_USER_WORKFLOWS, 'sulphur3-r2v-quality.json')))
    const cfg = JSON.parse(readFileSync(env.DSH_SVS_CONFIG, 'utf8'))
    assert.ok(cfg.preferred['video.reference2video'].includes('sulphur3-r2v'))
  } finally {
    process.env.DSH_SVS_CONFIG = old.config
    process.env.DSH_SVS_USER_WORKFLOWS = old.wf
    process.env.HOME = old.home
  }
})

test('resolveStudioPaths honours env overrides', () => {
  const { env } = tmpEnv()
  const p = resolveStudioPaths(env)
  assert.equal(p.cfgPath, env.DSH_SVS_CONFIG)
  assert.equal(p.workflowsDir, env.DSH_SVS_USER_WORKFLOWS)
})

console.log(`\nall ${n} tests passed`)
