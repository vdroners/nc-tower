import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import Home from '../views/Home.vue'
import { fetchBoard } from '../services/workboard.js'

vi.mock('@nextcloud/axios', () => ({
	default: {
		get: vi.fn(),
		post: vi.fn(),
	},
}))

vi.mock('@nextcloud/router', () => ({
	generateUrl: (url) => url,
	generateOcsUrl: (url) => url,
}))

vi.mock('../services/workboard.js', async () => {
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn(),
	}
})

// The chart itself is covered by homeChartColors.spec.js with a recording
// adapter; this spec is about what Home prints beside it, so the bars stay a
// marker element carrying the props Home handed down.
vi.mock('../components/TowerChart.vue', () => ({
	default: {
		name: 'TowerChart',
		props: ['type', 'datasets', 'labels', 'height', 'title'],
		render(h) {
			return h('div', {
				class: 'nc-tower-chart-stub',
				attrs: { 'data-type': this.type, 'data-count': (this.datasets || []).length },
			})
		},
	},
}))

vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn().mockResolvedValue({
		available: false,
		apps: [],
		appscount: 0,
		message: 'offline',
	}),
}))

const mounted = []

/**
 * @param {Array<object>} events ops-timeline events
 * @return {Promise<object>}
 */
async function mountHome(events) {
	fetchBoard.mockResolvedValue({ schema: 1, generated_at: new Date().toISOString(), items: [], providers: [] })
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Home),
	}).$mount(el)
	mounted.push(vm)
	const home = vm.$children.find((child) => child.$options.name === 'Home')
	// Feed the timeline the way the poller does; mounting through the render
	// tree keeps the real computed chain in play.
	await vi.waitFor(() => {
		if (home.board == null) {
			throw new Error('board still pending')
		}
	})
	home.timeline = { events }
	await Vue.nextTick()
	return vm
}

/**
 * @param {Element} root
 * @return {Element|null}
 */
function totals(root) {
	return root.querySelector('.nc-tower-timeline-card__totals')
}

/**
 * @param {Element} root
 * @return {string}
 */
function totalsText(root) {
	const el = totals(root)
	return el ? el.textContent.replace(/\s+/g, ' ').trim() : ''
}

describe('Home 24-hour totals', () => {
	beforeEach(() => {
		fetchBoard.mockReset()
	})

	afterEach(() => {
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
		document.documentElement.style.removeProperty('--color-warning')
		document.documentElement.style.removeProperty('--color-error')
	})

	it('prints warning and critical totals beside the bars', async () => {
		const hour = 3600
		const now = Math.floor(Date.now() / 1000)
		const vm = await mountHome([
			{ ts: now - 2 * hour, status: 'warn' },
			{ ts: now - 3 * hour, status: 'warning' },
			{ ts: now - 4 * hour, status: 'critical' },
		])
		expect(totalsText(vm.$el)).toBe('2 warning · 1 critical in the last 24 hours')
		expect(totals(vm.$el).querySelector('.nc-tower-timeline-card__total--warn')).toBeTruthy()
		expect(totals(vm.$el).querySelector('.nc-tower-timeline-card__total--crit')).toBeTruthy()
		// The chart still paints: the totals are an addition, not a swap.
		expect(vm.$el.querySelector('.nc-tower-chart-stub')).toBeTruthy()
	})

	it('counts both warning spellings the sidecar emits', async () => {
		// Ops.vue's inbox filter accepts 'warn' and 'warning'; Home's buckets
		// used to accept only the short form and undercounted the window.
		const hour = 3600
		const now = Math.floor(Date.now() / 1000)
		const vm = await mountHome([
			{ ts: now - hour, status: 'warn' },
			{ ts: now - 2 * hour, status: 'warning' },
		])
		expect(totalsText(vm.$el)).toContain('2 warning')
		expect(vm.$el.querySelector('.nc-tower-chart-stub')).toBeTruthy()
	})

	it('colours the totals with the same tokens the bars resolve to', async () => {
		const hour = 3600
		const now = Math.floor(Date.now() / 1000)
		document.documentElement.style.setProperty('--color-warning', 'rgb(166, 102, 0)')
		document.documentElement.style.setProperty('--color-error', 'rgb(180, 39, 31)')
		const vm = await mountHome([{ ts: now - hour, status: 'warn' }, { ts: now - 2 * hour, status: 'crit' }])

		const warn = vm.$el.querySelector('.nc-tower-timeline-card__total--warn')
		const crit = vm.$el.querySelector('.nc-tower-timeline-card__total--crit')
		expect(getComputedStyle(warn).color).toBe('rgb(166, 102, 0)')
		expect(getComputedStyle(crit).color).toBe('rgb(180, 39, 31)')
	})

	it('hides the totals when the window is empty, matching the chart', async () => {
		const vm = await mountHome([])
		expect(totals(vm.$el)).toBeNull()
		expect(vm.$el.querySelector('.nc-tower-chart-stub')).toBeNull()
		expect(vm.$el.textContent).toContain('No ops alerts recorded in the last 24 hours.')
	})
})