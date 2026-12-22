import type { EngineInterface, PluginOptions, Register } from 'claude-code'

import { assess, LEVELS, makeTable, modelRank, newTalk, pickModel, SYSTEM } from './policy'
import type { Classify, Level, Switch, Table, Talk, Verdict } from './policy'

const LABEL: Record<Level, string> = { low: 'Low', medium: 'Medium', high: 'High', xhigh: 'Extra High' }
const PEOPLE = ['composer', 'bridge', 'sdk']

type Sent = { text: string; kind: 'judge' | 'same' }
type Choice = { turnId: string; level: Level | null; model?: string; base?: string }

const setting = (options: PluginOptions, key: string): string => {
  const value = options[key]

  return typeof value === 'string' ? value.trim() : ''
}

const clip = (text: string, size: number): string =>
  text.length <= size ? text : `${text.slice(0, (size * 2) / 3)}\n…\n${text.slice(-size / 3)}`

type State = {
  switchDefault: boolean
  table: Table
  /** 依序嘗試的分級模型；空陣列代表只用目前對話的模型。 */
  judges: string[]
  judge: string
  failure: string
  warned: boolean
  session: string
  talk: Talk
  route: Switch
  sent: Sent[]
  turn: { id: string; text: string }
  last: Level | null
}

// 指定的分級模型呼叫不成功（工具不認得這個名稱、沒有權限），改用目前對話的模型，並記住能用的那個。
const classifyWith =
  ($: EngineInterface, state: State, current: string): Classify =>
  async (text, asks, reply) => {
    const prompt = JSON.stringify({
      前文: asks.length ? asks.map(one => clip(one, 600)) : '無',
      助理上一次回覆的結尾: reply.slice(-1500),
      本題: clip(text, 6000),
    })
    const models = state.judge ? [state.judge] : [...new Set([...state.judges, current])]

    for (const model of models) {
      try {
        const answer = await $.model.complete({ model, system: SYSTEM, prompt, effort: 'low', maxTokens: 1024, timeoutMs: 8000 })

        if (answer.isAnswered) {
          state.judge = model
          state.failure = ''
          const found = /^\s*([1-4])\s*$/.exec(answer.text)

          return found ? LEVELS[Number(found[1]) - 1]! : null
        }

        state.failure = `${model}：${answer.reason}`
      } catch (error) {
        state.failure = `${model}：${error instanceof Error ? error.message.slice(0, 120) : '呼叫失敗'}`
      }
    }

    // 記住的模型也可能之後才失效，下一題重新找。
    state.judge = ''

    if (!state.warned) {
      state.warned = true
      $.ui.toast('PMR：分級模型呼叫失敗，這題不調整。打 /pmr 看原因')
    }

    return null
  }

const decide = async ($: EngineInterface, state: State, turnId: string, current: string): Promise<Choice> => {
  const id = await $.session.id()
  const messages = await $.session.messages()

  // 換了對話，或清空過：前文不能沿用。
  if (id !== state.session || (state.talk.turns > 0 && !messages.some(one => one.role === 'assistant'))) {
    state.session = id
    state.talk = newTalk()
    state.route = { stopped: false }
    state.last = null
  }

  const text = state.turn.id === turnId ? state.turn.text : ''
  const found = state.sent.findIndex(one => one.text === text)
  const kind = found < 0 ? undefined : state.sent.splice(found, 1)[0]!.kind
  const isOff = (await $.store.get('off')) === true
  const isSwitching = ((await $.store.get('switchModel')) ?? state.switchDefault) === true

  // 不是使用者打的回合（斜線指令、其他 mod 送的）：模型照舊，推理等級不動。
  if (isOff || kind !== 'judge') {
    const level = !isOff && kind === 'same' ? state.last : null

    const { base, now, stopped } = state.route
    // 使用者中途改過模型（base 對不上）就不沿用先前換的模型。
    const keep = !isOff && isSwitching && !stopped && base === current && now !== base

    return { turnId, level, base: current, model: keep ? now : undefined }
  }

  // 接回來的舊對話：快取已經在原本的模型上，不換。
  if (state.talk.turns === 0 && messages.some(one => one.role === 'assistant')) {
    state.talk.turns = 1
    state.talk.asks = messages
      .filter(one => one.role === 'user' && one.text && !one.toolResults?.length && one.text !== text)
      .slice(-3)
      .map(one => one.text.slice(0, 6000))
    state.route.stopped = true
  }

  const isFirst = state.talk.turns === 0
  const reply = [...messages].reverse().find(one => one.role === 'assistant' && one.text)?.text.slice(-4000) ?? ''
  const verdict: Verdict = await assess(state.talk, text, reply, classifyWith($, state, current))
  let model: string | undefined

  if (verdict.reason === 'manual') {
    state.route.stopped = true
  } else if (isSwitching && verdict.reason !== 'skip') {
    if (!state.route.stopped && modelRank(current, state.table.ladder) === null) {
      $.ui.toast(`PMR：認不得目前的模型 ${current}，這段對話不換模型。可在 mod 設定裡填四個模型名稱`)
    }

    model = pickModel(state.route, state.table, verdict, current, isFirst)
  }

  state.last = verdict.level

  if (verdict.level) {
    $.ui.status(`PMR ${LABEL[verdict.level]}${model ? ` · ${model}` : ''}`)
  } else {
    $.ui.status(verdict.reason === 'manual' ? 'PMR 手動' : 'PMR 這題不調整')
  }

  return { turnId, level: verdict.level, model, base: current }
}


export const register: Register = (on, options) => {
  const names = {
    low: setting(options, 'lowModel'),
    medium: setting(options, 'mediumModel'),
    high: setting(options, 'highModel'),
    xhigh: setting(options, 'xhighModel'),
  }
  const table = makeTable(names)
  // 沒指定分級模型時，用 Medium 那一級的模型。
  const judge = setting(options, 'classifierModel') || table.levels.medium

  const state: State = {
    switchDefault: options.switchModel === true,
    table,
    judges: [judge],
    judge: '',
    failure: '',
    warned: false,
    session: '',
    talk: newTalk(),
    route: { stopped: false },
    sent: [],
    turn: { id: '', text: '' },
    last: null,
  }
  let choice: Choice | undefined

  on('session.start', async ($, e, next) => {
    await $.command.register({ name: 'pmr', description: '自動分流：on、off、model on、model off' })

    return next(e)
  })

  on('command.run', { command: 'pmr' }, async ($, e) => {
    const args = e.args.trim().toLowerCase()

    if (args === 'on' || args === 'off') {
      await $.store.set('off', args === 'off')
    } else if (args === 'model on' || args === 'model off') {
      await $.store.set('switchModel', args === 'model on')
      state.route = { stopped: false }
    } else if (args) {
      return { text: '用法：/pmr [on | off | model on | model off]' }
    }

    if (args === 'off') {
      $.ui.status(undefined)
    }

    const isOff = (await $.store.get('off')) === true
    const isSwitching = ((await $.store.get('switchModel')) ?? state.switchDefault) === true

    return {
      text:
        `推理等級自動調整：${isOff ? '關' : '開'}\n` +
        `自動換模型：${!isOff && isSwitching ? '開' : '關'}${state.route.stopped && isSwitching ? '（這段對話已停用）' : ''}\n` +
        `各級模型：${LEVELS.map(level => `${LABEL[level]} ${state.table.levels[level]}`).join('、')}\n` +
        `分級模型：${state.judge || `${state.judges[0]}（尚未呼叫）`}\n` +
        (state.failure ? `最近一次分級失敗：${state.failure}\n` : '') +
        '單題覆蓋：訊息開頭加 [low] [medium] [high] [xhigh] 或 [manual]',
    }
  })

  on('prompt.submit', async ($, e, next) => {
    if (!e.command && !e.isMeta) {
      const kind = PEOPLE.includes(e.origin.kind) ? 'judge' : e.origin.kind === 'task-notification' ? 'same' : undefined

      if (kind) {
        state.sent = [...state.sent, { text: e.text, kind } as Sent].slice(-8)
      }
    }

    return next(e)
    // 這裡只是記錄，出錯也要讓訊息照常送出。
  }).catch(($, e, next) => next(e))

  on('turn.start', async ($, e, next) => {
    if (!e.agentId) {
      state.turn = { id: e.turnId, text: e.text }
    }

    return next(e)
  })

  on('turn.step', async function* ($, e, next) {
    // 子代理有自己的模型設定，不動。
    if (e.agentId) {
      return yield* next(e)
    }

    if (choice?.turnId !== e.turnId) {
      try {
        choice = await decide($, state, e.turnId, e.model)
      } catch {
        choice = { turnId: e.turnId, level: null }
      }
    }

    const patch: { effort?: Level; model?: string } = {}

    // 不支援 effort 的模型沒有這個欄位；max 是使用者刻意開的，不降。
    if (choice.level && typeof e.effort === 'string' && e.effort !== 'max') {
      patch.effort = choice.level
    }

    // 回合中途模型被使用者或別的 mod 改掉（例如額度用完改道），就不蓋回去。
    if (choice.model) {
      if (e.model === choice.base) {
        patch.model = choice.model
      } else {
        state.route.stopped = true
      }
    }

    return yield* next({ ...e, ...patch })
  })

  on('turn.complete', async ($, e, next) => {
    if (!e.agentId && e.reason === 'error' && choice?.turnId === e.turnId && choice.model) {
      state.route.stopped = true
      $.ui.toast(`PMR：改用 ${choice.model} 時這回合出錯，這段對話停止自動換模型`)
    }

    return next(e)
  })
}
