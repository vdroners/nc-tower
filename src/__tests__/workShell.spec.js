import { readFileSync } from 'node:fs'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import { fetchBoard } from '../services/workboard.js'
import { parseViewState, updatedInfo, viewSearch } from '../services/workFree.js'
import Work from '../views/Work.vue'

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return { ...actual, fetchBoard: vi.fn() }
})

const mounted = []
const NOW = Date.parse('2026-12-03T10:00:00-08:00')

/**
 * @param {number} ageS seconds since generated_at
 * @return {object}
 */
function board(ageS = 12) {
	return {
		schema: 1,
		generated_at: new Date(Date.now() - ageS * 1000).toISOString(),
		slots: { used: 1, max: 3 },
		claude: { five_hour: 0.2, seven_day: 0.3, age_s: 5 },
		queues: [],
		needs_sarge: [],
		items: [{ id: 'a', title: 'Active row', stage: 'building', builder_label: 'X', model: 'm', percent: 10, percent_kind: 'est' }],
	}
}

/**
 * @param {object} [listeners]
 * @return {Promise<object>} the root vm
 */
async function mountWork(listeners = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Work, { on: listeners }),
	}).$mount(el)
	mounted.push(vm)
	await flush()
	return vm
}

/**
 * Let pending promise callbacks run under fake timers.
 */
async function flush() {
	for (let i = 0; i < 8; i++) {
		await Promise.resolve()
	}
	await Vue.nextTick()
}

/**
 * @param {number} ms
 */
async function advance(ms) {
	await vi.advanceTimersByTimeAsync(ms)
	await flush()
}

/**
 * @param {string} state
 */
function setHidden(state) {
	Object.defineProperty(document, 'visibilityState', { configurable: true, value: state })
}

describe('Work shell', () => {
	beforeEach(() => {
		vi.useFakeTimers()
		vi.setSystemTime(NOW)
		localStorage.clear()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		setHidden('visible')
		fetchBoard.mockReset()
		fetchBoard.mockImplementation(async () => board())
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			vm.$el && vm.$el.remove && vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
		vi.useRealTimers()
	})

	it('defaults to Simple and writes it to the URL', async () => {
		const vm = await mountWork()
		const on = vm.$el.querySelector('.nc-tower-work-switch__btn--on')
		expect(on.dataset.view).toBe('simple')
		expect(window.location.search).toBe('?view=simple')
		// The current sections still render under the shell (no second mode).
		expect(vm.$el.querySelector('.nc-tower-work-header')).not.toBeNull()
	})

	it('persists the switch in localStorage and the URL, and reads it back', async () => {
		const vm = await mountWork()
		vm.$el.querySelector('[data-view="detail"]').click()
		await flush()
		expect(window.location.search).toBe('?view=detail')
		expect(localStorage.getItem('nc-tower-work-view-v1')).toBe('detail')
		vm.$destroy()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		const vm2 = await mountWork()
		expect(vm2.$el.querySelector('.nc-tower-work-switch__btn--on').dataset.view).toBe('detail')
		expect(window.location.search).toBe('?view=detail')
	})

	it('lets the URL win and keeps the tab; ?ui=classic restores nothing', async () => {
		window.history.replaceState(null, '', '/apps/nc_tower/work?ui=classic&view=detail&tab=free')
		const vm = await mountWork()
		expect(vm.$el.querySelector('.nc-tower-work-switch__btn--on').dataset.view).toBe('detail')
		const params = new URLSearchParams(window.location.search)
		expect(params.get('tab')).toBe('free')
		expect(vm.$el.querySelectorAll('.nc-tower-work-switch__btn').length).toBe(2)
		window.history.replaceState(null, '', '/apps/nc_tower/work?ui=classic')
		const vm2 = await mountWork()
		expect(vm2.$el.querySelector('.nc-tower-work-switch__btn--on').dataset.view).toBe('simple')
	})

	it('polls once per 30 s (+/- 2 s), not while hidden, not after destroy', async () => {
		const vm = await mountWork()
		expect(fetchBoard).toHaveBeenCalledTimes(1)
		await advance(27000)
		expect(fetchBoard).toHaveBeenCalledTimes(1)
		await advance(6000) // 33 s: past the latest jittered tick
		expect(fetchBoard).toHaveBeenCalledTimes(2)
		await advance(33000)
		expect(fetchBoard).toHaveBeenCalledTimes(3)

		setHidden('hidden')
		await advance(120000)
		expect(fetchBoard).toHaveBeenCalledTimes(3)
		setHidden('visible')

		vm.$destroy()
		fetchBoard.mockClear()
		await advance(120000)
		expect(fetchBoard).not.toHaveBeenCalled()
	})

	it('refresh runs one load and is disabled while loading', async () => {
		const vm = await mountWork()
		let release
		fetchBoard.mockClear()
		fetchBoard.mockImplementation(() => new Promise((resolve) => { release = () => resolve(board()) }))
		const button = vm.$el.querySelector('[data-action="refresh"]')
		expect(button.disabled).toBe(false)
		button.click()
		await flush()
		expect(fetchBoard).toHaveBeenCalledTimes(1)
		expect(button.disabled).toBe(true)
		button.click()
		await flush()
		expect(fetchBoard).toHaveBeenCalledTimes(1)
		release()
		await flush()
		expect(button.disabled).toBe(false)
	})

	it('shows Updated N s ago, then amber over 90 s and red over 180 s', async () => {
		const vm = await mountWork()
		const label = () => vm.$el.querySelector('.nc-tower-work-updated')
		expect(label().textContent).toBe('Updated 12 s ago')
		expect(label().dataset.level).toBe('ok')
		// Keep the board fixed: generated_at stays 12 s before the mount.
		fetchBoard.mockImplementation(async () => ({ ...board(), generated_at: new Date(NOW - 12000).toISOString() }))
		await advance(79000) // 91 s old
		expect(label().dataset.level).toBe('warn')
		await advance(90000) // 181 s old
		expect(label().dataset.level).toBe('crit')
	})

	it('emits problem-count', async () => {
		const counts = []
		await mountWork({ 'problem-count': (n) => counts.push(n) })
		expect(counts.length).toBe(1)
		expect(typeof counts[0]).toBe('number')
		fetchBoard.mockRejectedValueOnce(new Error('boom'))
		await advance(35000)
		expect(counts[counts.length - 1]).toBe(0)
	})
})

describe('workFree view helpers', () => {
	it('parses and rewrites only view and tab', () => {
		expect(parseViewState('', null)).toEqual({ view: 'simple', tab: '' })
		expect(parseViewState('?ui=classic', null).view).toBe('simple')
		expect(parseViewState('?view=bogus', 'detail').view).toBe('detail')
		expect(parseViewState('?view=simple&tab=free', null).tab).toBe('')
		expect(parseViewState('?view=detail&tab=<x>', null).tab).toBe('')
		expect(viewSearch('?a=1&tab=old', { view: 'simple', tab: '' })).toBe('?a=1&view=simple')
		expect(viewSearch('', { view: 'detail', tab: 'free' })).toBe('?view=detail&tab=free')
	})

	it('classifies the age thresholds', () => {
		expect(updatedInfo(null, 1000).level).toBe('unknown')
		expect(updatedInfo(0, 90000).level).toBe('ok')
		expect(updatedInfo(0, 91000).level).toBe('warn')
		expect(updatedInfo(0, 181000).level).toBe('crit')
		expect(updatedInfo(0, 125000).text).toBe('Updated 2 min ago')
	})
})

describe('Work tokens (WT-9)', () => {
	it('uses theme variables only: no hex colour in the tokens or the shell styles', () => {
		const files = ['../styles/work-tokens.scss', '../components/work/WorkShell.vue']
		for (const file of files) {
			const text = readFileSync(new URL(file, import.meta.url), 'utf8')
			expect(text).not.toMatch(/#[0-9a-fA-F]{3,8}\b/)
		}
	})
})
