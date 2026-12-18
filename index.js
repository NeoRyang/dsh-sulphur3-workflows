/**
 * dsh-sulphur3-workflows — DSH Host-only bundle 入口。
 *
 * 激活时把内置 Sulphur3 工作流清单安装到 dsh-short-video-studio 的用户工作流目录，
 * 并合并 preferred / baseUrl / assetOverrides 到其运行时配置。幂等、可反复激活。
 */
import { installPack } from './lib/pack.js'

export const name = 'sulphur3-workflows'

export function apply(_ctx, config = {}) {
  try {
    const report = installPack(config || {})
    const w = report.workflows
    if (w) {
      const parts = []
      if (w.installed.length) parts.push(`installed ${w.installed.length}`)
      if (w.updated.length) parts.push(`updated ${w.updated.length}`)
      if (w.unchanged.length) parts.push(`unchanged ${w.unchanged.length}`)
      if (w.skipped.length) parts.push(`skipped ${w.skipped.length}`)
      console.info(`[dsh-sulphur3-workflows] workflows → ${report.workflowsDir} (${parts.join(', ') || 'nothing to do'})`)
    }
    if (report.config.changed) console.info('[dsh-sulphur3-workflows] studio config merged (preferred/baseUrl/assetOverrides)')
  } catch (error) {
    // 不让安装失败拖垮宿主：记录并继续（下次激活会重试）
    console.warn('[dsh-sulphur3-workflows] install failed:', error && error.message ? error.message : String(error))
  }
}
