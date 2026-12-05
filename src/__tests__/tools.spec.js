import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import Tools from '../views/Tools.vue'
import { get } from '../services/api.js'

vi.mock('../services/api.js', async () => {
	const actual = await vi.importActual('../services/api.js')
	return {
		...actual,
		get: vi.fn(),
	}
})

const mounted = []

/**
 * @param {object} [payload]
 * @return {Promise<object>}
 */
async function mountTools(payload = { tools: { groups: [] }, services: { services: [] } }) {
	get.mockResolvedValueOnce(payload.tools)
	get.mockResolvedValueOnce(payload.services)
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(Tools),
	}).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => vm.probesLoaded)
	return vm
}

/**
 * @param {string} probeKey
 * @param {number} http
 * @param {number} ms
 * @return {object}
 */
function reachableProbe(probeKey, http = 200, ms = 40) {
	return {
		name: probeKey,
		reachable: true,
		http,
		ms,
		detail: '',
	}
}

/**
 * @param {string} probeKey
 * @param {string} [detail]
 * @return {object}
 */
function failedProbe(probeKey, detail = 'connection refused') {
	return {
		name: probeKey,
		reachable: false,
		http: 0,
		ms: 0,
		detail,
	}
}

describe('Tools view probe counting', () => {
	beforeEach(() => {
		get.mockReset()
	})

	afterEach(() => {
		vi.restoreAllMocks()
		for (const vm of mounted) {
			vm.$destroy()
			if (vm.$el && vm.$el.remove) {
				vm.$el.remove()
			}
		}
		mounted.length = 0
		document.body.replaceChildren()
	})

	it('counts one shared probe once across many links', async () => {
		const webmin = reachableProbe('webmin')
		const vm = await mountTools({
			tools: {
				groups: [{
					title: 'Orchestration',
					tools: [
						{ title: 'System Health', url: 'http://host/system-health/' },
						{ title: 'Docker', url: 'http://host/docker/' },
						{ title: 'SMART Health', url: 'http://host/smart-health/' },
					],
				}],
			},
			services: { services: [webmin] },
		})

		const counts = vm.counts
		expect(counts.up).toBe(1)
		expect(counts.down).toBe(0)

		const rows = [...vm.$el.querySelectorAll('.nc-tower-service')]
		expect(rows.length).toBeGreaterThan(1)
		for (const row of rows) {
			const dot = row.querySelector('.nc-tower-dot--ok')
			expect(dot).toBeTruthy()
		}
	})

	it('keeps probe failures instead of erasing them', async () => {
		const webmin = failedProbe('webmin')
		const vm = await mountTools({
			tools: {
				groups: [{
					title: 'Orchestration',
					tools: [
						{ title: 'System Health', url: 'http://host/system-health/' },
						{ title: 'Docker', url: 'http://host/docker/' },
					],
				}],
			},
			services: { services: [webmin] },
		})

		const counts = vm.counts
		expect(counts.up).toBe(0)
		expect(counts.down).toBe(1)

		for (const row of [...vm.$el.querySelectorAll('.nc-tower-service')]) {
			expect(row.classList.contains('nc-tower-service--down')).toBe(true)
			expect(row.querySelector('.nc-tower-dot--crit')).toBeTruthy()
		}
		expect(vm.$el.textContent).toContain('connection refused')
	})

	it('reports genuine empty configuration as no probe configured', async () => {
		const vm = await mountTools({ tools: { groups: [] }, services: { services: [] } })
		expect(vm.counts.up).toBe(0)
		expect(vm.counts.down).toBe(0)
		expect(vm.$el.textContent).toContain('No tool URLs configured')
		expect(vm.$el.querySelector('.nc-tower-service')).toBeNull()
	})

	it('recovers when the probe endpoint returns after failing', async () => {
		const failing = failedProbe('webmin')
		const recovered = reachableProbe('webmin', 200, 30)

		const first = await mountTools({
			tools: { groups: [{ title: 'Orchestration', tools: [{ title: 'System Health', url: 'http://host/system-health/' }] }] },
			services: { services: [failing] },
		})
		expect(first.counts.down).toBe(1)
		expect(first.counts.up).toBe(0)

		get.mockResolvedValueOnce(first.$data.tools)
		get.mockResolvedValueOnce({ services: [recovered] })
		await first.load()
		await Vue.nextTick()

		expect(first.counts.up).toBe(1)
		expect(first.counts.down).toBe(0)
		expect(first.probesFailed).toBe(false)
	})
})
