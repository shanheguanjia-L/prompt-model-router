// 只透過本機 Orca 變更單一代理。只回報狀態，不將其餘設定寫入紀錄。
'use strict'
const {isDeepStrictEqual: same} = require('node:util')
const fs = require('node:fs')
const [clientPath, agent, action] = process.argv.slice(2)
const {RuntimeClient} = require(clientPath)
// 桌面設定只作用於目前電腦，不能沿用終端機的其他連線目標。
const client = new RuntimeClient(process.env.ORCA_USER_DATA_PATH, 7000, null, null)
const {expected, value} = JSON.parse(fs.readFileSync(0, 'utf8'))
const viaPath = agent === 'antigravity'

async function call(method, params) {
  const reply = await client.call(method, params, {timeoutMs: 7000})
  if (!reply.ok || !reply.result?.settings?.agentCmdOverrides)
    throw new Error('無法核對 Orca 的啟動設定')
  return reply.result.settings
}
const read = () => call('settings.getAgentLaunch', null)

async function main() {
  const current = await read()
  const names = new Set(current.environmentNames[agent] || [])
  if (viaPath && process.platform === 'win32' &&
      [...names].some(k=>k!=='PATH' && k.toUpperCase()==='PATH'))
    throw new Error('保留現有的 Antigravity Path')
  const actual = current.agentCmdOverrides[agent] || ''
  if (viaPath && (names.has('PATH') !== Boolean(expected)))
    throw new Error('Orca 與本機設定不一致')
  if (viaPath && actual) throw new Error('已存在自訂啟動指令')
  const original = viaPath ? expected : actual
  if (original && original !== value) throw new Error('保留現有自訂設定')
  if (action === 'status') return original ? 'connected' : 'disconnected'
  if (!['install', 'remove'].includes(action) || !value) throw new Error('操作不明')
  const wanted = action === 'install' ? value : ''
  if (wanted === original) return wanted ? 'connected' : 'disconnected'
  const after = structuredClone(current)
  let mutation
  if (viaPath) {
    if (wanted) names.add('PATH')
    else names.delete('PATH')
    after.environmentNames[agent] = [...names].sort()
    mutation = wanted ? {agent, type:'environment-set', name:'PATH', value:wanted}
                      : {agent, type:'environment-remove', name:'PATH'}
  } else {
    if (wanted) after.agentCmdOverrides[agent] = wanted
    else delete after.agentCmdOverrides[agent]
    mutation = {agent, type:'command', value:wanted}
  }
  if (!same(current, await read())) throw new Error('啟動設定已變動，請重新核對')
  await call('settings.mutateAgentLaunch', mutation)
  const result = await read()
  if (viaPath && !names.size && !result.environmentNames[agent]) delete after.environmentNames[agent]
  if (!same(after, result)) throw new Error('啟動設定讀回不符，請檢查 Orca')
  return wanted ? 'connected' : 'disconnected'
}
main().then(s => {console.log(s); process.exit(0)}, e => {console.error(e.message); process.exit(1)})
