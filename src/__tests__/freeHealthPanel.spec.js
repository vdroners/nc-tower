import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import FreeHealthPanel from '../components/work/FreeHealthPanel.vue'
import Work from '../views/Work.vue'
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

/** One free-lane entry as the collector ships it (plan section 3.1). */
function lane(overrides) {
	return {
		lane: 'glm53',
		model: 'glm-5.3',
		enabled: true,
		free_health: {
			generated_at: '2026-12-13T14:20:00-08:00',
			hold_until: '2026-12-13T14:25:00-08:00',
			brief_cap_s: 90,
			skip: true,
			reason: 'cooldown <resume 14:30>',
		},
		...overrides,
	}
}

/** Board body carrying the optional free_health block (Work-safe base keys). */
function board(lanes) {
	return {
		schema: 1,
		generated_at: new Date().toISOString(),
		slots: { used: 0, max: 3 },
		items: [],
		free_health: { lanes },
	}
}

describe('FreeHealthPanel (TFS-3)', () => {
	beforeEach(() => {
		vi.useFakeTimers()
		vi.setSystemTime(new Date('2026-12-13T14:24:00-08:00'))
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

	it('shows hold-until, brief cap, and the switch skip with its reason', () => {
		const vm = mount(FreeHealthPanel, { board: board([lane({ lane: 'a' })]) })
		const row = vm.$el.querySelector('[data-lane="a"]')
		expect(row.textContent).toContain('hold until 2026-12-13T14:25:00-08:00')
		expect(row.textContent).toContain('90s brief cap')
		expect(row.textContent).toContain('switch skipped: cooldown <resume 14:30>')
		expect(row.querySelector('[data-age="fresh"]')).not.toBeNull()
	})

	it('shows "no reading" when a lane carries no free_health', () => {
		const vm = mount(FreeHealthPanel, { board: board([lane({ lane: 'b', free_health: undefined })]) })
		const row = vm.$el.querySelector('[data-lane="b"]')
		expect(row.getAttribute('data-health')).toBe('none')
		expect(row.textContent).toContain('no reading')
		expect(row.textContent).not.toContain('read 0 min ago')
		expect(row.querySelector('[data-age="stale"]')).toBeNull()
	})

	it('marks a reading 11 minutes old as stale, a 3 minute one as fresh', () => {
		const old = new Date(Date.now() - 11 * 60000).toISOString()
		const vm = mount(FreeHealthPanel, { board: board([
			lane({ lane: 'c', free_health: { generated_at: old } }),
			lane({ lane: 'd', free_health: { generated_at: new Date(Date.now() - 3 * 60000).toISOString() } }),
		]) })
		expect(vm.$el.querySelector('[data-lane="c"] [data-age="stale"]').textContent).toContain('stale')
		expect(vm.$el.querySelector('[data-lane="c"]').textContent).toContain('read 11 min ago — stale')
		expect(vm.$el.querySelector('[data-lane="d"] [data-age="fresh"]')).not.toBeNull()
		expect(vm.$el.querySelector('[data-lane="d"]').textContent).toContain('read 3 min ago')
	})

	it('sorts enabled lanes ahead of disabled lanes', () => {
		const vm = mount(FreeHealthPanel, { board: board([
			lane({ lane: 'zeta', enabled: false }),
			lane({ lane: 'alpha' }),
		]) })
		const lanes = [...vm.$el.querySelectorAll('[data-lane]')].map((el) => el.getAttribute('data-lane'))
		expect(lanes).toEqual(['alpha', 'zeta'])
	})

	it('renders a < in a skip reason as text, not markup', () => {
		const vm = mount(FreeHealthPanel, { board: board([lane({ lane: 'e' })]) })
		const row = vm.$el.querySelector('[data-lane="e"]')
		const skip = [...row.querySelectorAll('.nc-tower-freehealth__line')].find((el) => el.textContent.includes('switch skipped'))
		expect(skip).not.toBeNull()
		expect(skip.querySelectorAll('resume').length).toBe(0)
		expect(skip.textContent).toContain('cooldown <resume 14:30>')
	})
})

describe('Work view Free tab health (TFS-3)', () => {
	beforeEach(() => {
		vi.useRealTimers()
		localStorage.clear()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
		fetchBoard.mockReset()
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) vm.$el.remove()
		}
		mounted.length = 0
		document.body.replaceChildren()
		window.history.replaceState(null, '', '/apps/nc_tower/work')
	})

	it('shows the health panel above the route content on the Free tab only', async () => {
		fetchBoard.mockResolvedValue(board([lane({ lane: 'glm53' })]))
		const el = document.createElement('div')
		document.body.appendChild(el)
		const vm = new Vue({ render: (h) => h(Work) }).$mount(el)
		mounted.push(vm)
		await vi.waitFor(() => {
			const work = vm.$children[0]
			if (!work || work.loading) throw new Error('still loading')
		})
		// Not on the default (non-detail) view.
		expect(vm.$el.querySelector('#work-free-health')).toBeNull()
		// Switch to the Detail view, then the Free tab. No free-route strip
		// here: the fixture board carries no freetier summary, so the strip
		// renders nothing and the shell's own switch and tabs drive the view.
		vm.$el.querySelector('.nc-tower-work-switch__btn[data-view="detail"]').click()
		await Vue.nextTick()
		vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="free"]').click()
		await Vue.nextTick()
		const body = vm.$el.querySelector('.nc-tower-freeroute[data-tab="free"]')
		expect(body).not.toBeNull()
		const health = vm.$el.querySelector('#work-free-health')
		expect(health).not.toBeNull()
		// Health sits above the route content in DOM order.
		const lanes = vm.$el.querySelector('#work-free-lanes')
		expect(lanes).toBeNull()
		expect(health.compareDocumentPosition(body) & Node.DOCUMENT_POSITION_FOLLOWING).toBeTruthy()
		// Back off the Free tab: the panel goes with it.
		vm.$el.querySelector('.nc-tower-work-tabs__btn[data-tab="queue"]').click()
		await Vue.nextTick()
		expect(vm.$el.querySelector('#work-free-health')).toBeNull()
	})
})
