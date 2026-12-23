import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import FreeRouteTab from '../components/work/FreeRouteTab.vue'
import Work from '../views/Work.vue'
import { board79 } from './freeRouteFixtures.js'
import { fetchBoard } from '../services/workboard.js'
import axios from '@nextcloud/axios'

vi.mock('@nextcloud/axios', () => ({ default: { post: vi.fn(), get: vi.fn() } }))
vi.mock('@nextcloud/router', () => ({ generateUrl: (url) => url }))
vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return { ...actual, fetchBoard: vi.fn() }
})

const mounted = []

/** Mount a component with the project's existing Vue 2 test convention. */
function mount(component, props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(component, { props }) }).$mount(el)
	mounted.push(vm)
	return vm
}

/** Mount inside a wrapper whose data we can poke (fake-timer control). */
function mountWithNow(component, props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		data: { props },
		render(h) {
			return h(component, { props: this.props })
		},
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/** Cascade ladder block as freetier.ladder (WP-U5b fixture shape). */
const LADDER = {
	rungs: [
		{ lane: 'flint', model: 'flint-v1', rank: 1, status: 'idle' },
		{ lane: 'gemini', model: 'gemini-2.5', rank: 2, status: 'timeout', until: '2026-12-03T20:50:00-08:00' },
	],
	jobs: [{ id: 'ftq-wp-u5b', lane: 'flint', handoffs: [{ from: 'gemini', to: 'flint', action: 'handoff', reason: 'quota' }] }],
}

describe('FreeRouteTab (WP-U5)', () => {
	beforeEach(() => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date('2026-12-03T19:48:30-08:00'))
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
		vi.useRealTimers()
	})

	it('renders a 79-lane fixture under 200 DOM rows with the disabled group collapsed', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		expect(vm.$el.querySelectorAll('tr').length).toBeLessThan(200)
		const toggle = vm.$el.querySelector('.nc-tower-freeroute__disabled-toggle')
		expect(toggle).not.toBeNull()
		expect(toggle.textContent).toContain('59 disabled')
		expect(vm.$el.querySelectorAll('.nc-tower-freeroute-table__disabled').length).toBe(0)
	})

	it('sorts tiers by rank', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const lanes = [...vm.$el.querySelectorAll('tbody tr[data-lane]')].map((tr) => tr.getAttribute('data-lane'))
		expect(lanes[0]).toBe('lane-01')
		expect(lanes[1]).toBe('lane-02')
	})

	it('shows a timeout lane with its end time in PT', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const row = vm.$el.querySelector('tr[data-lane="lane-04"]')
		expect(row.textContent).toContain('timeout until')
		expect(row.textContent).toContain('8:50 PM PT')
	})

	it('expands the disabled group on click', async () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		vm.$el.querySelector('.nc-tower-freeroute__disabled-toggle').click()
		await Vue.nextTick()
		expect(vm.$el.querySelectorAll('.nc-tower-freeroute-table__disabled').length).toBe(59)
	})

	it('shows a testing row with 8 / 10, pass/fail, and the three distance phrases', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const row = vm.$el.querySelector('.nc-tower-freeroute-testing__row[data-lane="lane-21"]')
		expect(row.textContent).toContain('8 / 10')
		expect(row.textContent).toContain('7 pass · 1 fail')
		expect(row.textContent).toContain('2 more jobs to rank')
		expect(row.textContent).toContain('1 more fail to timeout')
		expect(row.textContent).toContain('1 more timeout in 7 d to disable')
	})

	it('marks a probe_pending testing row as such', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const row = vm.$el.querySelector('.nc-tower-freeroute-testing__row[data-lane="lane-22"]')
		expect(row.querySelector('[data-probe="pending"]')).not.toBeNull()
		expect(row.textContent).toContain('probe pending')
	})

	it('ticks the reset countdown every second and stops on destroy', async () => {
		const vm = mountWithNow(FreeRouteTab, { board: board79() })
		const tab = vm.$children[0]
		const counter = tab.$el.querySelector('.nc-tower-freeroute__reset[data-provider="google"] .nc-tower-freeroute__reset-count')
		// until 2026-12-03T20:50:00-08:00, now 19:48:30 → 1h 1m 30s
		expect(counter.textContent).toBe('1h 1m 30s')
		await vi.advanceTimersByTimeAsync(2000)
		expect(counter.textContent).toBe('1h 1m 28s')
		const ticker = tab.ticker
		expect(ticker).not.toBeNull()
		vm.$destroy()
		expect(tab.ticker).toBeNull()
	})

	it('hides the tier table and shows Not reported yet when tiers are absent', () => {
		const board = board79()
		delete board.freetier.tiers
		const vm = mount(FreeRouteTab, { board })
		expect(vm.$el.querySelector('.nc-tower-freeroute__tiers')).toBeNull()
		expect(vm.$el.querySelector('[data-testid="tiers-missing"]').textContent).toContain('Not reported yet')
		// The rest of the tab still renders.
		expect(vm.$el.querySelector('.nc-tower-freeroute-testing__row')).not.toBeNull()
	})

	it('hides the progress panel, not the tab, when testing is absent', () => {
		const board = board79()
		delete board.freetier.testing
		const vm = mount(FreeRouteTab, { board })
		expect(vm.$el.querySelector('.nc-tower-freeroute-testing')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-freeroute__tiers')).not.toBeNull()
	})

	it('shows Not reported yet for a board without a usable freetier block', () => {
		const vm = mount(FreeRouteTab, { board: { schema: 1, generated_at: new Date().toISOString() } })
		expect(vm.$el.querySelector('[data-testid="freeroute-empty"]').textContent).toContain('Not reported yet')
		expect(vm.$el.querySelector('[data-ladder]')).toBeNull()
	})

	it('keeps the ladder slot present and empty when no ladder is reported', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const slot = vm.$el.querySelector('[data-ladder]')
		expect(slot).not.toBeNull()
		expect(slot.textContent.trim()).toBe('')
		expect(slot.children.length).toBe(0)
	})

	it('mounts the cascade ladder into the data-ladder slot when reported', () => {
		const vm = mount(FreeRouteTab, { board: board79({ ladder: LADDER }) })
		const slot = vm.$el.querySelector('[data-ladder]')
		expect(slot).not.toBeNull()
		const ladder = slot.querySelector('[data-component="free-route-ladder"]')
		expect(ladder).not.toBeNull()
		expect(ladder.querySelector('.free-route-ladder__rung[data-lane="flint"]')).not.toBeNull()
		expect(ladder.querySelector('.free-route-ladder__rung[data-lane="gemini"]')).not.toBeNull()
	})

	it('renders the cascade log, auto-merge feed, catalog line, and OR quota', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const cascade = vm.$el.querySelector('.nc-tower-freeroute__cascade')
		expect(cascade.textContent).toContain('handed off')
		expect(cascade.textContent).toContain('rate limit')
		expect(cascade.textContent).toContain('waited')
		const feed = vm.$el.querySelector('.nc-tower-freeroute__automerge')
		expect(feed.textContent).toContain('wb-299 · merged')
		expect(vm.$el.querySelector('[data-testid="catalog"]').textContent).toContain('catalog: +2 new, 1 dead, 1 disabled, 3 proposed')
		expect(vm.$el.querySelector('.nc-tower-freeroute__or').textContent).toContain('OR 750/1000')
	})
})

/** @return {object|null} first mounted descendant matching component name */
function findChild(vm, name) {
	let found = null
	const walk = (node) => {
		if (found || !node) return
		if (node.$options && node.$options.name === name) { found = node; return }
		for (const child of node.$children || []) walk(child)
	}
	walk(vm)
	return found
}

/** @return {object} the mounted Work instance */
function workOf(vm) {
	return findChild(vm, 'Work')
}

/** Mount Work and wait for its board load (same convention as workView.spec.js). */
async function mountWork(url) {
	window.history.replaceState(null, '', url)
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		const work = workOf(vm)
		if (!work || work.loading) throw new Error('still loading')
	})
	return vm
}

describe('Work view Free detail tab (TFS-2)', () => {
	const SUMMARY = { active: 2, testing: 1, timeout: 0, next_reset: null, top_ranked: null }

	beforeEach(() => {
		vi.useRealTimers()
		localStorage.clear()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		fetchBoard.mockReset()
		fetchBoard.mockResolvedValue(board79({ summary: SUMMARY }))
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		vi.restoreAllMocks()
		vi.useRealTimers()
	})

	it('opens the Free tab from the strip and shows the tier body', async () => {
		const vm = await mountWork('/apps/nc_tower/work')
		const strip = vm.$el.querySelector('[data-free-strip]')
		expect(strip).not.toBeNull()
		strip.click()
		await Vue.nextTick()
		expect(window.location.search).toContain('tab=free')
		const body = vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"]')
		expect(body).not.toBeNull()
		expect(body.querySelector('[data-testid="tiers-missing"]')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="free"]').textContent.trim()).toBe('Free')
		expect(vm.$el.querySelector('[data-tab-panel="queue"]')).toBeNull()
	})

	it('shows Not reported yet in the Free tab when the board has no freetier block', async () => {
		fetchBoard.mockResolvedValue({ schema: 1, generated_at: new Date().toISOString(), slots: { used: 0, max: 3 }, items: [] })
		const vm = await mountWork('/apps/nc_tower/work?view=detail&tab=free')
		const body = vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"]')
		expect(body).not.toBeNull()
		expect(body.querySelector('[data-testid="freeroute-empty"]').textContent).toContain('Not reported yet')
	})

	it('shows the placeholder for tab=ship only, with the pipeline tab registered (TFS-16)', async () => {
		const vm = await mountWork('/apps/nc_tower/work?view=detail&tab=ship')
		expect(vm.$el.textContent).toContain('Not on this page yet')
		expect(vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="ship"]')).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"]')).toBeNull()
	})

	it('registers the Pipeline tab and shows the pipeline board, not a placeholder (TFS-16)', async () => {
		const vm = await mountWork('/apps/nc_tower/work?view=detail&tab=pipeline')
		const btn = vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="pipeline"]')
		expect(btn).not.toBeNull()
		expect(btn.textContent.trim()).toBe('Pipeline')
		expect(vm.$el.querySelector('.nc-tower-dispatch-board[data-tab-panel="pipeline"]')).not.toBeNull()
		expect(vm.$el.querySelector('.nc-tower-work-detail-placeholder')).toBeNull()
	})

	it('still renders the Queue tab', async () => {
		const vm = await mountWork('/apps/nc_tower/work?view=detail&tab=queue')
		const queue = vm.$el.querySelector('[data-tab-panel="queue"]')
		expect(queue).not.toBeNull()
		expect(queue.textContent).toContain('Queue')
		vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="free"]').click()
		await Vue.nextTick()
		expect(vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"]')).not.toBeNull()
		expect(vm.$el.querySelector('[data-tab-panel="queue"]')).toBeNull()
	})

	it('renders the ladder inside [data-ladder] on ?view=detail&tab=free and handles absent ladder cleanly', async () => {
		fetchBoard.mockResolvedValue(board79({ summary: SUMMARY, ladder: LADDER }))
		const vm = await mountWork('/apps/nc_tower/work?view=detail&tab=free')
		const slot = vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"] [data-ladder]')
		expect(slot).not.toBeNull()
		expect(slot.querySelector('[data-component="free-route-ladder"] .free-route-ladder__rung[data-lane="flint"]')).not.toBeNull()

		fetchBoard.mockResolvedValue(board79({ summary: SUMMARY }))
		const vmNoLadder = await mountWork('/apps/nc_tower/work?view=detail&tab=free')
		const emptySlot = vmNoLadder.$el.querySelector('.nc-tower-freeroute[data-tab="free"] [data-ladder]')
		expect(emptySlot).not.toBeNull()
		expect(emptySlot.children.length).toBe(0)
	})

	it('cleans up the 1 s countdown ticker when switching away from the Free tab', async () => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date('2026-12-03T19:48:30-08:00'))
		window.history.replaceState(null, '', '/apps/nc_tower/work?view=detail&tab=free')
		const el = document.createElement('div')
		document.body.appendChild(el)
		const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
		mounted.push(vm)
		for (let i = 0; i < 8; i++) {
			await Promise.resolve()
		}
		await Vue.nextTick()

		const tabVm = findChild(vm, 'FreeRouteTab')
		expect(tabVm).not.toBeNull()
		const handle = tabVm.ticker
		expect(handle).not.toBeNull()
		const counter = vm.$el.querySelector('.nc-tower-freeroute__reset[data-provider="google"] .nc-tower-freeroute__reset-count')
		expect(counter.textContent).toBe('1h 1m 30s')
		await vi.advanceTimersByTimeAsync(2000)
		expect(counter.textContent).toBe('1h 1m 28s')

		const clearSpy = vi.spyOn(globalThis, 'clearInterval')
		vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="queue"]').click()
		await Vue.nextTick()

		expect(vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"]')).toBeNull()
		expect(tabVm.ticker).toBeNull()
		expect(clearSpy).toHaveBeenCalledWith(handle)
		const frozenNow = tabVm.nowMs
		await vi.advanceTimersByTimeAsync(5000)
		expect(tabVm.nowMs).toBe(frozenNow)
	})
})

describe('TestingProgress row order', () => {
	// Re-use the same fixtures through the tab; targeted probe-order check.
	it('lists probe-pending models first', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const lanes = [...vm.$el.querySelectorAll('.nc-tower-freeroute-testing__row')].map((row) => row.getAttribute('data-lane'))
		expect(lanes).toEqual(['lane-22', 'lane-21', 'lane-23'])
	})
})
