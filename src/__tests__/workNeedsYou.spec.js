import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import axios from '@nextcloud/axios'
import Vue from 'vue'
import { fetchBoard } from '../services/workboard.js'
import Work from '../views/Work.vue'

vi.mock('@nextcloud/axios', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('@nextcloud/router', () => ({ generateUrl: (url) => url }))
vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return { ...actual, fetchBoard: vi.fn() }
})

const mounted = []

/**
 * @param {number} px
 */
function setWidth(px) {
	Object.defineProperty(window, 'innerWidth', { configurable: true, writable: true, value: px })
}

/**
 * @param {object} [extra]
 * @return {object}
 */
function board(extra = {}) {
	return { schema: 1, generated_at: new Date().toISOString(), slots: { used: 1, max: 3 }, items: [], ...extra }
}

/**
 * @param {Vue} vm
 * @return {Vue}
 */
function findWork(vm) {
	return vm.$children[0]
}

/**
 * @return {Promise<Vue>}
 */
async function mount() {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		if (findWork(vm).loading) {
			throw new Error('still loading')
		}
	})
	return vm
}

const ASK = { id: 'q1', type: 'ask', question: 'Rerun FU-1 or hold?', options: ['hold', 'rerun'], rec: 'rerun' }
const ALERT = { id: 'ftq-daemon-dead', severity: 'error', text: 'The free-tier queue daemon is down.', since: '2026-12-03T06:00:00-08:00' }
const FU = { id: 'fu-queue-stopped', severity: 'warn', text: 'The FU queue is stopped.', since: '2026-12-03T06:00:00-08:00' }
const SUMMARY = {
	active: 6,
	testing: 4,
	timeout: 2,
	next_reset: { provider: 'gemini', until: new Date(Date.now() + 42 * 60000).toISOString() },
	top_ranked: { lane: 'kimi-lane', model: 'kimi', rate: 0.9 },
}

describe('Work status bar, Needs you and Free route strip (WP-U1)', () => {
	beforeEach(() => {
		localStorage.clear()
		setWidth(1200)
		fetchBoard.mockReset()
		axios.post.mockReset()
		axios.get.mockReset()
		axios.post.mockResolvedValue({ data: { ok: true, uuid: 'u1', state: 'pending' } })
		axios.get.mockResolvedValue({ data: { ok: true, state: 'done', uuid: 'u1', result: { by: 'sarge' } } })
	})

	afterEach(() => {
		vi.useRealTimers()
		for (const vm of mounted) {
			vm.$destroy()
			vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('shows All good and no Needs you section on an empty board', async () => {
		fetchBoard.mockResolvedValue(board())
		const vm = await mount()
		expect(vm.$el.querySelector('[data-verdict]').dataset.verdict).toBe('good')
		expect(vm.$el.textContent).toContain('All good')
		expect(vm.$el.querySelector('[data-needs-you]')).toBeNull()
	})

	it('renders an ask, a STOP and a pushdeploy flag, and ignores fu-queue-stopped', async () => {
		fetchBoard.mockResolvedValue(board({
			needs_sarge: [ASK, FU],
			triage: { flags: [{ id: 'STOP-ncsim', kind: 'stop', reason: 'Gate failed twice', since: '2026-12-03T05:00:00-08:00' }] },
			pushdeploy: { flags: [{ id: 'PUSHDEPLOY-tower', reason: 'Push held for review' }] },
		}))
		const vm = await mount()
		const needs = vm.$el.querySelector('[data-needs-you]')
		const kinds = [...needs.querySelectorAll('li')].map((li) => li.dataset.kind)
		expect(kinds.sort()).toEqual(['ask', 'pushdeploy', 'stop'])
		expect(needs.textContent).toContain('Rerun FU-1 or hold?')
		expect(needs.textContent).toContain('Gate failed twice')
		expect(needs.textContent).toContain('Push held for review')
		expect(needs.textContent).not.toContain('FU queue')
		// STOP and pushdeploy are read-only: Open detail, no clear verb.
		const stop = needs.querySelector('[data-kind="stop"]')
		expect(stop.textContent).toContain('Open detail')
		expect(stop.querySelector('[data-verb]')).toBeNull()
		expect(needs.querySelector('[data-kind="ask"] [data-verb="answer_needs_sarge"]')).not.toBeNull()
	})

	it('a board with only the retired FU item reads All good', async () => {
		fetchBoard.mockResolvedValue(board({ needs_sarge: [FU] }))
		const vm = await mount()
		expect(vm.$el.textContent).toContain('All good')
		expect(vm.$el.querySelector('[data-needs-you]')).toBeNull()
	})

	it('Answer from Needs you still posts answer_needs_sarge with the id', async () => {
		fetchBoard.mockResolvedValue(board({ needs_sarge: [ASK] }))
		const vm = await mount()
		vm.$el.querySelector('[data-needs-you] [data-verb="answer_needs_sarge"]').click()
		await Vue.nextTick()
		const box = vm.$el.querySelector('.nc-tower-work-dialog')
		expect(box.textContent).toContain('Rerun FU-1 or hold?')
		const input = box.querySelector('.nc-tower-work-answer')
		input.value = 'rerun'
		input.dispatchEvent(new Event('input'))
		await Vue.nextTick()
		box.querySelector('.nc-tower-work-confirm').click()
		await vi.waitFor(() => expect(axios.post).toHaveBeenCalled())
		expect(axios.post.mock.calls[0][1].args).toEqual({ id: 'q1' })
		expect(axios.post.mock.calls[0][1].note).toBe('rerun')
	})

	it('orders the verdict by severity and puts crit rows first', async () => {
		fetchBoard.mockResolvedValue(board({
			needs_sarge: [ASK],
			triage: { flags: [{ id: 'STOP-x', reason: 'halt' }] },
		}))
		const vm = await mount()
		expect(vm.$el.querySelector('[data-verdict]').dataset.verdict).toBe('blocked')
		expect(vm.$el.textContent).toContain('Blocked (1)')
		const rows = [...vm.$el.querySelectorAll('[data-needs-you] li')]
		expect(rows[0].dataset.severity).toBe('crit')
		expect(rows[1].dataset.severity).toBe('warn')
	})

	it('shows Needs attention for warn-only rows', async () => {
		fetchBoard.mockResolvedValue(board({ needs_sarge: [ASK] }))
		const vm = await mount()
		expect(vm.$el.querySelector('[data-verdict]').dataset.verdict).toBe('attention')
		expect(vm.$el.textContent).toContain('Needs attention (1)')
	})

	it('stacks at phone width', async () => {
		setWidth(400)
		fetchBoard.mockResolvedValue(board({ needs_sarge: [ASK, ALERT], freetier: { summary: SUMMARY } }))
		const vm = await mount()
		expect(vm.$el.querySelector('.nc-tower-work-needs-you--phone')).not.toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-free-strip--phone')).not.toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-status--phone')).not.toBeNull()
	})

	it('renders the strip facts', async () => {
		fetchBoard.mockResolvedValue(board({ freetier: { summary: SUMMARY } }))
		const vm = await mount()
		const text = vm.$el.querySelector('[data-free-strip]').textContent
		for (const part of ['6 active', '4 testing', '2 in timeout', '(gemini)', 'top: kimi']) {
			expect(text).toContain(part)
		}
		expect(text).toMatch(/next reset 4[12]m \d\ds/)
	})

	it('click and Enter-as-click navigate to Detail / Free route', async () => {
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		fetchBoard.mockResolvedValue(board({ freetier: { summary: SUMMARY } }))
		const vm = await mount()
		const spy = vi.fn()
		findWork(vm).$on('navigate', spy)
		vm.$el.querySelector('[data-free-strip]').click()
		expect(spy).toHaveBeenCalledWith({ view: 'detail', tab: 'free' })
		expect(window.location.search).toBe('?view=detail&tab=free')
		// A native button turns Enter into a click.
		expect(vm.$el.querySelector('[data-free-strip]').tagName).toBe('BUTTON')
	})

	it('ticks the countdown each second and stops on destroy', async () => {
		vi.useFakeTimers()
		fetchBoard.mockResolvedValue(board({
			freetier: { summary: { ...SUMMARY, next_reset: { provider: 'gemini', until: new Date(Date.now() + 90000).toISOString() } } },
		}))
		const el = document.createElement('div')
		document.body.appendChild(el)
		const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
		mounted.push(vm)
		await vi.waitFor(() => { if (findWork(vm).loading) throw new Error('loading') }, { interval: 1 }).catch(() => {})
		await vi.advanceTimersByTimeAsync(0)
		const read = () => vm.$el.querySelector('[data-free-strip]').textContent.match(/next reset (\S+ \S+)/)[1]
		const before = read()
		await vi.advanceTimersByTimeAsync(5000)
		await Vue.nextTick()
		expect(read()).not.toBe(before)
		const findDeep = (n, name) => (n.$options.name === name ? n : n.$children.map((c) => findDeep(c, name)).find(Boolean))
		const strip = findDeep(vm, 'FreeRouteStrip')
		const timersBefore = vi.getTimerCount()
		vm.$destroy()
		expect(strip.timer).toBeNull()
		expect(vi.getTimerCount()).toBeLessThan(timersBefore)
		const frozen = strip.now
		await vi.advanceTimersByTimeAsync(5000)
		expect(strip.now).toBe(frozen)
	})

	it('omits the strip when summary or freetier is absent', async () => {
		fetchBoard.mockResolvedValue(board({ freetier: { lanes: [] } }))
		let vm = await mount()
		expect(vm.$el.querySelector('[data-free-strip]')).toBeNull()
		vm.$destroy()
		fetchBoard.mockResolvedValue(board())
		vm = await mount()
		expect(vm.$el.querySelector('[data-free-strip]')).toBeNull()
	})
})
