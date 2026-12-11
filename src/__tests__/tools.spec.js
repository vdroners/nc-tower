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
 * @param {object} root mounted wrapper
 * @return {object|null}
 */
function findTools(root) {
	if (root.$options && root.$options.name === 'Tools') {
		return root
	}
	for (const child of root.$children || []) {
		const found = findTools(child)
		if (found) {
			return found
		}
	}
	return null
}

/**
 * Mount the real component tree (no shallow mocks) into the document.
 *
 * @param {Function} render render function for the root
 * @return {object} mounted Vue root instance
 */
function mount(render) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	return new Vue({ render }).$mount(el)
}

/**
 * @param {object} [payload] tools and services payloads; an Error rejects that fetch
 * @return {Promise<object>} the mounted Tools instance
 */
async function mountTools(payload = { tools: { groups: [] }, services: { services: [] } }) {
	get.mockImplementation(async (url) => {
		const value = url.includes('/tower/tools') ? payload.tools : payload.services
		if (value instanceof Error) {
			throw value
		}
		return value
	})
	const vm = mount((h) => h(Tools))
	mounted.push(vm)
	await vi.waitFor(() => {
		const tools = findTools(vm)
		if (!tools || !tools.probesLoaded) {
			throw new Error('still loading')
		}
	})
	return findTools(vm)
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
		const vm = await mountTools({
			tools: {
				groups: [{
					title: 'Orchestration',
					tools: [
						{ title: 'System Health', url: 'http://host/system-health/' },
						{ title: 'Docker', url: 'http://host/docker/' },
						{ title: 'Webmin', url: 'http://host/webmin/' },
					],
				}],
			},
			services: { services: [reachableProbe('webmin')] },
		})

		// Three configured links share one webmin probe; the count is per probe, not per tile.
		expect(vm.counts.up).toBe(1)
		expect(vm.counts.down).toBe(0)
		expect(vm.groups[0].rows.filter((row) => row.url && row.probe)).toHaveLength(3)

		// Unconfigured legacy tiles and WireGuard remain visible as informational rows.
		const rows = [...vm.$el.querySelectorAll('a.nc-tower-service')]
		expect(rows.length).toBe(3)
		for (const row of rows) {
			expect(row.textContent).toContain('up · HTTP 200')
		}
		// Superseded links keep their idle dot; the Webmin link itself is ok.
		expect(vm.$el.querySelectorAll('a.nc-tower-service .nc-tower-dot--ok').length).toBe(1)
		expect(vm.$el.querySelectorAll('a.nc-tower-service .nc-tower-dot--idle').length).toBe(2)
		expect(vm.$el.querySelectorAll('a.nc-tower-service .nc-tower-dot--crit').length).toBe(0)
	})

	it('keeps probe failures instead of erasing them', async () => {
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
			services: { services: [failedProbe('webmin')] },
		})

		expect(vm.counts.up).toBe(0)
		expect(vm.counts.down).toBe(1)
		for (const row of [...vm.$el.querySelectorAll('a.nc-tower-service')]) {
			expect(row.classList.contains('nc-tower-service--down')).toBe(true)
			expect(row.querySelector('.nc-tower-dot--crit')).toBeTruthy()
			expect(row.textContent).toContain('down · connection refused')
		}
	})

	it('reports genuine empty configuration as no probe configured', async () => {
		const vm = await mountTools({ tools: { groups: [] }, services: { services: [] } })
		expect(vm.counts.up).toBe(0)
		expect(vm.counts.down).toBe(0)
		expect(vm.$el.textContent).toContain('No tool URLs configured')
	})

	it('recovers when the probe endpoint returns after failing', async () => {
		const recovered = reachableProbe('webmin', 200, 30)
		const tools = { groups: [{ title: 'Orchestration', tools: [{ title: 'Webmin', url: 'http://host/webmin/' }] }] }

		// Outage: the services fetch rejects while the tools list succeeds.
		const vm = await mountTools({ tools, services: new Error('probe endpoint down') })
		expect(vm.probesFailed).toBe(true)
		expect(vm.counts.up).toBe(0)
		expect(vm.counts.down).toBe(0)
		expect(vm.$el.textContent).toContain('probe unavailable')

		// Next round: the endpoint answers again, the outage flag resets.
		get.mockImplementation(async (url) => (url.includes('/tower/tools') ? tools : { services: [recovered] }))
		await vm.load()
		await Vue.nextTick()

		expect(vm.probesFailed).toBe(false)
		expect(vm.counts.up).toBe(1)
		expect(vm.counts.down).toBe(0)
		expect(vm.$el.textContent).toContain('up · HTTP 200')
		expect(vm.$el.textContent).not.toContain('probe unavailable')
	})

	it('does not show 0 reachable / 0 down chips when the probe fetch failed', async () => {
		const tools = { groups: [{ title: 'Orchestration', tools: [{ title: 'Webmin', url: 'http://host/webmin/' }] }] }
		const vm = await mountTools({ tools, services: new Error('probe endpoint down') })
		const chips = [...vm.$el.querySelectorAll('.nc-tower-chip')].map((chip) => chip.textContent)
		expect(chips.join('|')).not.toMatch(/0 reachable/)
		expect(chips.join('|')).not.toMatch(/0 down/)
		expect(chips.join('|')).toContain('probes unavailable')
	})

	it('labels stale counts as last known when a later probe fetch fails', async () => {
		const tools = { groups: [{ title: 'Orchestration', tools: [{ title: 'Webmin', url: 'http://host/webmin/' }] }] }
		const vm = await mountTools({ tools, services: { services: [reachableProbe('webmin')] } })
		get.mockImplementation(async (url) => {
			if (url.includes('/tower/tools')) {
				return tools
			}
			throw new Error('probe endpoint down')
		})
		await vm.load()
		await Vue.nextTick()
		const text = vm.$el.querySelector('.nc-tower-chips').textContent
		expect(text).toContain('probes unavailable')
		expect(text).toContain('last known')
	})

	it('shows no up/down chips when the tools list itself failed to load', async () => {
		get.mockImplementation(async (url) => {
			if (url.includes('/tower/tools')) {
				throw new Error('tools endpoint down')
			}
			return { services: [] }
		})
		const vm = mount((h) => h(Tools))
		mounted.push(vm)
		await vi.waitFor(() => {
			if (!vm.$el.textContent.includes('tools endpoint down')) {
				throw new Error('still loading')
			}
		})
		expect(vm.$el.querySelector('.nc-tower-chips')).toBeNull()
	})
})
