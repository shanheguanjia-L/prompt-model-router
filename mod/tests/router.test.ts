import { expect, test } from 'claude-code/testing'
import type { TestBody } from 'claude-code/testing'

import { assess, makeTable, newTalk, pickModel } from '../hooks/policy'
import type { Level, Switch } from '../hooks/policy'

type On = Parameters<TestBody>[1]
type Engine = Parameters<TestBody>[0]

const TABLE = makeTable({})
const says = (level: Level | null) => async () => level

test('「繼續」沿用進行中任務的難度，簡單插題不洗掉它', async () => {
  const talk = newTalk()

  expect((await assess(talk, '排查偶發死鎖', '', says('xhigh'))).level).toBe('xhigh')
  expect((await assess(talk, '翻譯成英文：你好', '', says('low'))).level).toBe('low')
  expect((await assess(talk, '繼續', '', says('low'))).level).toBe('xhigh')
})

test('失敗重試升一級；分級失敗且無前文時不調整', async () => {
  const talk = newTalk()
  await assess(talk, '寫一支排序函式', '', says('medium'))

  expect((await assess(talk, '還是不行', '', says(null))).level).toBe('high')
  expect((await assess(newTalk(), '隨便一題', '', says(null))).level).toBe(null)
  expect((await assess(newTalk(), '[xhigh] 改一個字', '', says('low'))).level).toBe('xhigh')
  expect((await assess(newTalk(), '[manual] 照我的設定', '', says('low'))).reason).toBe('manual')
  expect((await assess(newTalk(), '/help', '', says('low'))).level).toBe(null)
})

test('換模型：第一題可輕可重，之後只往上；使用者改模型就停', () => {
  const route: Switch = { stopped: false }
  const ask = (level: Level, current: string, first = false) =>
    pickModel(route, TABLE, { level, reason: 'prompt' }, current, first)

  expect(ask('high', 'claude-sonnet-5-6', true)).toBe('opus')
  expect(ask('low', 'claude-sonnet-5-6')).toBe('opus')
  expect(ask('low', 'claude-haiku-5-5')).toBe(undefined)
  expect(route.stopped).toBe(true)

  const down: Switch = { stopped: false }
  expect(pickModel(down, TABLE, { level: 'low', reason: 'prompt' }, 'claude-opus-5-6', true)).toBe('sonnet')
  expect(pickModel(down, TABLE, { level: 'xhigh', reason: 'prompt' }, 'claude-opus-5-6', false)).toBe(undefined)
  expect(pickModel({ stopped: false }, TABLE, { level: 'xhigh', reason: 'prompt' }, 'claude-fable-5-2', true)).toBe(undefined)
  expect(pickModel({ stopped: false }, TABLE, { level: 'high', reason: 'prompt' }, 'some-other-model', true)).toBe(undefined)
})

// 引擎底層的替身：分級模型照題目裡的數字回答。
const world = (on: On, store: Record<string, unknown> = {}, unknown: readonly string[] = []) => {
  const steps: { model: string; effort?: unknown }[] = []
  const asked: string[] = []
  const judges: string[] = []
  const toasts: string[] = []
  on('ui.toast', (_, e) => {
    toasts.push(JSON.stringify(e))

    return { value: undefined }
  })
  const rows: { role: 'user' | 'assistant'; text: string; toolUses: [] }[] = []

  on('store.get', (_, e) => ({ value: store[e.key] }))
  on('store.set', (_, e) => {
    store[e.key] = e.value

    return { value: undefined }
  })
  on('session.id', () => ({ value: 'talk-1' }))
  on('session.messages', () => ({ value: rows }))
  on('ui.status', () => ({ value: undefined }))
  on('model.complete', (_, e) => {
    judges.push(e.model)

    if (unknown.includes(e.model)) {
      return { value: { isAnswered: false, reason: 'api-error', status: 404, error: 'model_not_found', usage: { input_tokens: 0, output_tokens: 0 } } as never }
    }

    asked.push(String(e.prompt))
    const digit = /難度([1-4])/.exec(JSON.parse(String(e.prompt)).本題)?.[1] ?? '2'

    return { value: { isAnswered: true, text: digit, usage: { input_tokens: 1, output_tokens: 1 } } as never }
  })
  on('prompt.submit', (_, e) => ({ text: e.text }))
  on('turn.start', (_, e) => ({ turnId: e.turnId }))
  on('turn.step', async function* (_, e) {
    steps.push({ model: e.model, effort: e.effort })

    return { turnId: e.turnId, index: e.index, answer: '', toolUses: [], stopReason: 'end_turn' } as never
  })

  return { steps, asked, rows, store, judges, toasts }
}

let turns = 0
const say = async ($: Engine, text: string, model = 'claude-sonnet-5-6', agentId?: string) => {
  const turnId = `t${++turns}`
  await $.prompt.submit({ text, origin: { kind: 'composer' }, wait: false })
  await $.turn.start({ text, turnId, ...(agentId ? { agentId } : {}) })

  for (const index of [0, 1]) {
    const stream = $.turn.step({ turnId, index, model, effort: 'medium', messageCount: 1, ...(agentId ? { agentId } : {}) })

    for await (const _ of stream) {
      // 沒有內容
    }
  }
}

test('每題只分級一次，整個回合用同一個推理等級；預設不換模型', async ($, on) => {
  const { steps, asked } = world(on)

  await say($, '難度4：找出死結')

  expect(steps).toEqual([
    { model: 'claude-sonnet-5-6', effort: 'xhigh' },
    { model: 'claude-sonnet-5-6', effort: 'xhigh' },
  ])
  expect(asked.length).toBe(1)
})

test('開啟換模型後，困難題換到 opus，下一題不換回來', async ($, on) => {
  const { steps, rows } = world(on, { switchModel: true })

  await say($, '難度3：設計資料表')
  rows.push({ role: 'assistant', text: '好', toolUses: [] })
  await say($, '難度1：翻譯一個字')

  expect(steps.map(one => `${one.model} ${one.effort}`)).toEqual([
    'opus high',
    'opus high',
    'opus low',
    'opus low',
  ])
})

test('接回來的舊對話只調推理等級，不換模型', async ($, on) => {
  const { steps, rows } = world(on, { switchModel: true })
  rows.push({ role: 'user', text: '之前的事', toolUses: [] }, { role: 'assistant', text: '做完了', toolUses: [] })

  await say($, '難度4：再查一次')

  expect(steps[0]).toEqual({ model: 'claude-sonnet-5-6', effort: 'xhigh' })
})

test('子代理與關閉狀態都不動', async ($, on) => {
  const { steps, asked, store } = world(on, { switchModel: true })

  await say($, '難度4：子代理', 'claude-sonnet-5-6', 'agent-1')
  store.off = true
  await say($, '難度4：已關閉')

  expect(steps.every(one => one.model === 'claude-sonnet-5-6' && one.effort === 'medium')).toBe(true)
  expect(asked.length).toBe(0)
})

test('背景工作通知沿用上一題；使用者改過模型就不蓋回去', async ($, on) => {
  const { steps, rows, asked } = world(on, { switchModel: true })
  await say($, '難度4：找出死結')
  rows.push({ role: 'assistant', text: '好', toolUses: [] })

  const notify = async (turnId: string, model: string) => {
    await $.prompt.submit({ text: turnId, origin: { kind: 'task-notification' }, wait: false })
    await $.turn.start({ text: turnId, turnId })

    for await (const _ of $.turn.step({ turnId, index: 0, model, effort: 'medium', messageCount: 3 })) {
      // 沒有內容
    }
  }

  await notify('n1', 'claude-sonnet-5-6')
  await notify('n2', 'claude-haiku-5-5')

  expect(steps.slice(2).map(one => `${one.model} ${one.effort}`)).toEqual(['opus xhigh', 'claude-haiku-5-5 xhigh'])
  expect(asked.length).toBe(1)
})

const TIERS = { lowModel: 'fast-model', mediumModel: 'balanced-model', highModel: 'deep-model', xhighModel: 'deep-model' }

test('名稱可以自訂：別家的模型代號照樣換，分級用 Medium 那一級', { options: TIERS }, async ($, on) => {
  const { steps, judges } = world(on, { switchModel: true })

  await say($, '難度4：找出死結', 'balanced-model')

  expect(steps[0]).toEqual({ model: 'deep-model', effort: 'xhigh' })
  expect(judges).toEqual(['balanced-model'])
})

test('分級模型叫不動就改用目前的模型，之後記住', async ($, on) => {
  const { steps, judges, rows } = world(on, {}, ['sonnet'])

  await say($, '難度4：第一題', 'some-model-x')
  rows.push({ role: 'assistant', text: '好', toolUses: [] })
  await say($, '難度1：第二題', 'some-model-x')

  expect(judges).toEqual(['sonnet', 'some-model-x', 'some-model-x'])
  expect(steps.map(one => one.effort)).toEqual(['xhigh', 'xhigh', 'low', 'low'])
})

test('認不得的模型不換，而且會講一聲；推理等級照調', async ($, on) => {
  const { steps, toasts } = world(on, { switchModel: true })

  await say($, '難度4：找出死結', 'glm-9')

  expect(steps[0]).toEqual({ model: 'glm-9', effort: 'xhigh' })
  expect(toasts.join()).toContain('glm-9')
})

test('沒填的級別沿用前一級', () => {
  expect(makeTable({ medium: 'b', xhigh: 'c' })).toEqual({
    levels: { low: 'b', medium: 'b', high: 'b', xhigh: 'c' },
    ladder: ['b', 'c'],
  })
})

test('填「來源:名稱」時，目前模型只回報名稱也認得，換過去用完整代號', () => {
  const table = makeTable({ low: 'custom-local:small', xhigh: 'custom-local:big' })

  expect(pickModel({ stopped: false }, table, { level: 'xhigh', reason: 'prompt' }, 'small', true)).toBe('custom-local:big')
})

test('安裝時就能打開換模型，之後以指令為準', { options: { switchModel: true } }, async ($, on) => {
  const { steps, store } = world(on)
  await say($, '難度4：第一題')
  store.switchModel = false
  await say($, '難度4：第二題')

  expect(steps.map(one => one.model)).toEqual(['opus', 'opus', 'claude-sonnet-5-6', 'claude-sonnet-5-6'])
})
