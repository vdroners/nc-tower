import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import FreeRouteTab from '../components/work/FreeRouteTab.vue'
import { board79 } from './freeRouteFixtures.js'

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

	it('keeps the ladder slot present and empty for WP-U5b', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const slot = vm.$el.querySelector('[data-ladder]')
		expect(slot).not.toBeNull()
		expect(slot.textContent.trim()).toBe('')
		expect(slot.children.length).toBe(0)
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

describe('TestingProgress row order', () => {
	// Re-use the same fixtures through the tab; targeted probe-order check.
	it('lists probe-pending models first', () => {
		const vm = mount(FreeRouteTab, { board: board79() })
		const lanes = [...vm.$el.querySelectorAll('.nc-tower-freeroute-testing__row')].map((row) => row.getAttribute('data-lane'))
		expect(lanes).toEqual(['lane-22', 'lane-21', 'lane-23'])
	})
})
