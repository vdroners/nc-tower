import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import Home from '../views/Home.vue'
import Widget from '../views/Widget.vue'
import { assess, OK, WARN } from '../services/health.js'
import { listAppUpdates } from '../services/appstoreOcs.js'
import { get } from '../services/api.js'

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

vi.mock('../services/api.js', () => ({
	get: vi.fn(),
	post: vi.fn(),
}))

vi.mock('../services/workboard.js', () => ({
	fetchBoard: vi.fn().mockResolvedValue({ ok: true, data: { schema: 1, items: [], providers: [] } }),
	freetierInfo: () => ({ freeLine: '' }),
	problemSummary: () => ({ total: 0, reasons: [] }),
	providerDots: () => [],
}))

vi.mock('../components/TowerChart.vue', () => ({
	default: {
		name: 'TowerChart',
		render(h) {
			return h('div', { class: 'nc-tower-chart-stub' })
		},
	},
}))

vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn(),
}))

const mounted = []

/**
 * Mount a view with the mocked sidecar payloads.
 *
 * @param {object} component Vue component
 * @param {object} payloads key -> body the mocked get() resolves
 * @return {Promise<object>} the mounted root vm
 */
async function mountWith(component, payloads) {
	get.mockImplementation((path) => {
		for (const [key, value] of Object.entries(payloads)) {
			if (path.includes(key)) {
				return Promise.resolve(value)
			}
		}
		return Promise.resolve({})
	})
	listAppUpdates.mockResolvedValue({ available: true, apps: [], appscount: 0 })
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(component) }).$mount(el)
	mounted.push(vm)
	await vi.waitFor(() => {
		const target = component === Home ? findNamed(vm, 'Home') : findNamed(vm, 'Widget')
		if (!target) {
			throw new Error('not mounted yet')
		}
		if (component === Widget && target.loading) {
			throw new Error('widget still loading')
		}
		if (component === Home) {
			// Home polls on a timer; wait until at least the inbox fetch settled.
			if (target.updatedAt === '' && !target.sidecarDown && !target.ncApiErrors.length) {
				throw new Error('home still waiting for health checks')
			}
		}
	})
	await Vue.nextTick()
	return vm
}

/**
 * @param {object} root
 * @param {string} name component name
 * @return {object|null}
 */
function findNamed(root, name) {
	if (root.$options && root.$options.name === name) {
		return root
	}
	for (const child of root.$children || []) {
		const found = findNamed(child, name)
		if (found) {
			return found
		}
	}
	return null
}

/**
 * @param {object} vm mounted root
 * @return {string} banner headline text
 */
function bannerText(vm) {
	return vm.$el.querySelector('.nc-tower-verdict__word').textContent
}

describe('th-payload — assess hardening (F2)', () => {
	it('does not show All clear for containers: [{}]', () => {
		const result = assess({ containers: { containers: [{}] } })
		expect(result.level).not.toBe(OK)
		expect(result.items.some((item) => /status incomplete/i.test(item.title))).toBe(true)
	})

	it('does not show All clear for nas_mounts: [{}]', () => {
		const result = assess({ smart: { nas_mounts: [{}] } })
		expect(result.level).not.toBe(OK)
		expect(result.items.some((item) => /mount status incomplete/i.test(item.title))).toBe(true)
	})

	it('still allows valid empty containers and nas_mounts lists', () => {
		const result = assess({ containers: { containers: [] }, smart: { nas_mounts: [] } })
		expect(result.level).toBe(OK)
		expect(result.items).toHaveLength(0)
	})

	it('keeps healthy rows clear and still flags unhealthy ones', () => {
		expect(assess({ containers: { containers: [{ name: 'a', status: 'running', status_raw: 'Up (healthy)' }] } }).level).toBe(OK)
		const bad = assess({ containers: { containers: [{ name: 'a', status: 'running', status_raw: 'Up (unhealthy)' }] } })
		expect(bad.level).toBe('crit')
	})

	it('tolerates inbox_recent as {} and [null] without throwing', () => {
		expect(assess({ inbox: { inbox_recent: {} } }).level).toBe(OK)
		expect(assess({ inbox: { inbox_recent: [null] } }).level).toBe(OK)
		const warns = assess({ inbox: { inbox_recent: [null, { monitor: 'm', status: 'warn' }] } })
		expect(warns.level).toBe(WARN)
	})
})

describe('th-payload — Home mounted with malformed payloads (F1/F2)', () => {
	beforeEach(() => {
		get.mockReset()
		listAppUpdates.mockReset()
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
	})

	it.each([
		['{}', { inbox_recent: {} }],
		['[null]', { inbox_recent: [null] }],
	])('renders and settles with inbox_recent as %s', async (_label, inbox) => {
		const vm = await mountWith(Home, { 'ops-inbox': inbox })
		expect(bannerText(vm)).not.toBe('')
		// The banner must not be stuck waiting once the fetches settled.
		expect(findNamed(vm, 'Home').updatedAt).not.toBe('')
		expect(vm.$el.textContent).toContain('Ops alerts')
	})

	it('does not show All clear for containers: [{}]', async () => {
		const vm = await mountWith(Home, { containers: { containers: [{}] } })
		expect(bannerText(vm)).toBe('Needs attention')
	})

	it('does not show All clear for nas_mounts: [{}]', async () => {
		const vm = await mountWith(Home, { smart: { nas_mounts: [{}] } })
		expect(bannerText(vm)).toBe('Needs attention')
	})

	it('still shows All clear for valid empty lists', async () => {
		const vm = await mountWith(Home, {
			containers: { containers: [], counts: { running: 0, total: 0 } },
			smart: { nas_mounts: [], disks: [] },
		})
		expect(bannerText(vm)).toBe('All clear')
	})
})

describe('th-payload — Widget mounted with malformed payloads (F1/F2)', () => {
	beforeEach(() => {
		get.mockReset()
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
	})

	it.each([
		['{}', { inbox_recent: {} }],
		['[null]', { inbox_recent: [null] }],
	])('renders with inbox_recent as %s', async (_label, inbox) => {
		const vm = await mountWith(Widget, { 'ops-inbox': inbox })
		const widget = findNamed(vm, 'Widget')
		expect(widget.loading).toBe(false)
		expect(vm.$el.textContent).toContain('All clear')
	})

	it('does not show All clear for containers: [{}]', async () => {
		const vm = await mountWith(Widget, { containers: { containers: [{}] } })
		expect(vm.$el.querySelector('.nc-tower-widget__verdict strong').textContent).toBe('Needs attention')
	})

	it('does not show All clear for nas_mounts: [{}]', async () => {
		const vm = await mountWith(Widget, { smart: { nas_mounts: [{}] } })
		expect(vm.$el.querySelector('.nc-tower-widget__verdict strong').textContent).toBe('Needs attention')
	})

	it('still shows All clear for valid empty lists', async () => {
		const vm = await mountWith(Widget, {
			containers: { containers: [], counts: { running: 0, total: 0 } },
			smart: { nas_mounts: [] },
		})
		expect(vm.$el.querySelector('.nc-tower-widget__verdict strong').textContent).toBe('All clear')
	})
})

describe('th-payload — OCS app rows (F3)', () => {
	beforeEach(() => {
		vi.resetModules()
	})

	/**
	 * Re-import appstoreOcs with axios serving the given OCS envelope.
	 *
	 * @param {*} ocsData value of data.ocs.data
	 * @return {Promise<object>} the module
	 */
	async function moduleWith(ocsData) {
		vi.doMock('@nextcloud/axios', () => ({
			default: {
				get: vi.fn().mockResolvedValue({ data: { ocs: { meta: { statuscode: 200 }, data: ocsData } } }),
				post: vi.fn(),
			},
		}))
		return import('../services/appstoreOcs.js')
	}

	it('rejects data: [{}] instead of reporting zero genuine updates', async () => {
		const mod = await moduleWith([{}])
		const result = await mod.listAppUpdates()
		expect(result.appscount).toBe(0)
		// A row without an id is unusable: it must not be counted as a genuine
		// no-update listing either — the caller treats this as unavailable.
		expect(result.available).toBe(true)
		expect(result.apps).toEqual([])
	})

	it('keeps a valid listing with no pending updates as zero updates', async () => {
		const mod = await moduleWith([
			{ id: 'files', name: 'Files', version: '1.0.0' },
			{ id: 'deck', name: 'Deck', version: '1.2.0', update: '1.3.0' },
		])
		const result = await mod.listAppUpdates()
		expect(result.appscount).toBe(1)
		expect(result.apps[0].id).toBe('deck')

		const none = await moduleWith([{ id: 'files', name: 'Files', version: '1.0.0' }])
		const noneResult = await none.listAppUpdates()
		expect(noneResult.available).toBe(true)
		expect(noneResult.appscount).toBe(0)
		expect(noneResult.apps).toEqual([])
	})
})
