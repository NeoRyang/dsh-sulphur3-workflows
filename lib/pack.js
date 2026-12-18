/**
 * dsh-sulphur3-workflows — 把 Sulphur3 工作流清单安装进 dsh-short-video-studio 的用户数据目录。
 *
 * 集成方式：dsh-short-video-studio 每次解析清单时都会扫描
 *   process.env.DSH_SVS_USER_WORKFLOWS || ~/.dsh/dsh-short-video-studio/workflows
 * 并按目录指纹热加载；运行时配置读
 *   process.env.DSH_SVS_CONFIG || ~/.dsh/dsh-short-video-studio.json。
 * 所以本包不改原插件任何文件：只往这两个用户数据位置写文件（都是幂等合并）。
 */
import { readFileSync, writeFileSync, mkdirSync, existsSync, readdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { homedir } from 'node:os'
import { createHash } from 'node:crypto'
import { fileURLToPath } from 'node:url'

const PKG_ROOT = dirname(dirname(fileURLToPath(import.meta.url)))
export const BUNDLED_WORKFLOWS_DIR = join(PKG_ROOT, 'workflows')

/** 把各视频能力默认指向的 Sulphur3 家族（= 清单的 group 名）。 */
export const PREFERRED_FAMILIES = {
  'video.image2video': ['sulphur3-i2v', 'sulphur3-flf2v'],
  'video.reference2video': ['sulphur3-r2v', 'sulphur3-avatar'],
  'video.text2video': ['sulphur3-t2v'],
}

const MARKER_FILE = '.sulphur3-workflows.json'

/** 与 dsh-short-video-studio 相同的路径解析（支持它的两个环境变量，方便测试隔离）。 */
export function resolveStudioPaths(env = process.env) {
  const home = env.HOME || homedir()
  const cfgPath = env.DSH_SVS_CONFIG || join(home, '.dsh', 'dsh-short-video-studio.json')
  const workflowsDir = env.DSH_SVS_USER_WORKFLOWS || join(home, '.dsh', 'dsh-short-video-studio', 'workflows')
  return { cfgPath, workflowsDir }
}

function sha256(buf) {
  return createHash('sha256').update(buf).digest('hex')
}

function readJsonFile(path) {
  try {
    const v = JSON.parse(readFileSync(path, 'utf8'))
    return v && typeof v === 'object' ? v : null
  } catch {
    return null
  }
}

/**
 * 把内置清单复制到 studio 用户工作流目录。幂等；不覆盖用户改过的文件（force 除外）。
 *
 * 覆盖规则（同一个文件名）：
 *  - 目标不存在               → 写入
 *  - 目标与内置内容一致       → 记为已安装、不动
 *  - 目标 == 本包上次安装的哈希（用户没改过）→ 升级覆盖
 *  - 目标被用户改过 / 非本包安装的已有同名文件 → 跳过（force=true 才覆盖）
 */
export function installWorkflows({ workflowsDir, sourceDir = BUNDLED_WORKFLOWS_DIR, force = false }) {
  mkdirSync(workflowsDir, { recursive: true })
  const names = readdirSync(sourceDir).filter((n) => n.endsWith('.json')).sort()
  const markerPath = join(workflowsDir, MARKER_FILE)
  const prev = readJsonFile(markerPath) || {}
  const files = prev.files && typeof prev.files === 'object' && !Array.isArray(prev.files) ? { ...prev.files } : {}
  const report = { installed: [], updated: [], skipped: [], unchanged: [] }

  for (const name of names) {
    const src = readFileSync(join(sourceDir, name))
    const srcHash = sha256(src)
    const dest = join(workflowsDir, name)
    if (existsSync(dest)) {
      const cur = readFileSync(dest)
      const curHash = sha256(cur)
      if (curHash === srcHash) {
        files[name] = srcHash
        report.unchanged.push(name)
      } else {
        const ours = files[name]
        if (force || (ours && ours === curHash)) {
          writeFileSync(dest, src)
          files[name] = srcHash
          report.updated.push(name)
        } else {
          report.skipped.push(name)
        }
      }
    } else {
      writeFileSync(dest, src)
      files[name] = srcHash
      report.installed.push(name)
    }
  }

  writeFileSync(markerPath, JSON.stringify({ package: 'dsh-sulphur3-workflows', files }, null, 2) + '\n')
  return report
}

/**
 * 合并 studio 运行时配置（读-改-写，只动本包负责的三个字段）：
 *  - preferred: 把 sulphur3 家族排到各视频能力的首位（其余用户偏好保留在后面）
 *  - baseUrl:   非空字符串才写（空 = 不动，沿用用户现有配置）
 *  - assetOverrides: 可选，按家族浅合并
 */
export function mergeStudioConfig({ cfgPath, prefer = true, baseUrl = '', assetOverrides = {} }) {
  const cfg = readJsonFile(cfgPath) || {}
  let changed = false

  if (typeof baseUrl === 'string' && baseUrl.trim()) {
    const v = baseUrl.trim()
    if (cfg.baseUrl !== v) {
      cfg.baseUrl = v
      changed = true
    }
  }

  if (prefer) {
    if (!cfg.preferred || typeof cfg.preferred !== 'object' || Array.isArray(cfg.preferred)) cfg.preferred = {}
    for (const [cap, fams] of Object.entries(PREFERRED_FAMILIES)) {
      const cur = Array.isArray(cfg.preferred[cap]) ? cfg.preferred[cap] : []
      const desired = [...fams, ...cur.filter((x) => typeof x === 'string' && !fams.includes(x))]
      if (JSON.stringify(cur) !== JSON.stringify(desired)) {
        cfg.preferred[cap] = desired
        changed = true
      }
    }
  }

  if (assetOverrides && typeof assetOverrides === 'object' && !Array.isArray(assetOverrides)) {
    for (const [fam, map] of Object.entries(assetOverrides)) {
      if (!map || typeof map !== 'object' || Array.isArray(map)) continue
      if (!cfg.assetOverrides || typeof cfg.assetOverrides !== 'object' || Array.isArray(cfg.assetOverrides)) {
        cfg.assetOverrides = {}
      }
      const cur = cfg.assetOverrides[fam] && typeof cfg.assetOverrides[fam] === 'object' && !Array.isArray(cfg.assetOverrides[fam])
        ? cfg.assetOverrides[fam]
        : null
      const next = { ...(cur || {}) }
      for (const [k, v] of Object.entries(map)) {
        if (typeof v === 'string' && v) next[k] = v
      }
      if (!cur || JSON.stringify(cur) !== JSON.stringify(next)) {
        cfg.assetOverrides[fam] = next
        changed = true
      }
    }
  }

  if (changed) {
    mkdirSync(dirname(cfgPath), { recursive: true })
    writeFileSync(cfgPath, JSON.stringify(cfg, null, 2) + '\n')
  }
  return { changed, config: cfg }
}

/** apply 的实现体（也供测试直接调用）。 */
export function installPack(config = {}, env = process.env) {
  const opts = config && typeof config === 'object' ? config : {}
  const { cfgPath, workflowsDir } = resolveStudioPaths(env)
  const report = { workflows: null, config: null, workflowsDir, cfgPath }
  if (opts.install !== false) {
    report.workflows = installWorkflows({ workflowsDir, force: opts.force === true })
  }
  report.config = mergeStudioConfig({
    cfgPath,
    prefer: opts.prefer !== false,
    baseUrl: typeof opts.baseUrl === 'string' ? opts.baseUrl : '',
    assetOverrides: opts.assetOverrides && typeof opts.assetOverrides === 'object' ? opts.assetOverrides : {},
  })
  return report
}
