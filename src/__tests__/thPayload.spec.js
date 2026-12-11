import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import Home from '../views/Home.vue'
import Widget from '../views/Widget.vue'
import { assess, OK, WARN } from '../services/health.js'
import { listAppUpdates } from '../services/appstoreOcs.js'
import { get } from '../services/api.js'
import axios from '@nextcloud/axios'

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

vi.mock('../services/workboard.js', async () => {
	// Home's tile calls the real providerDots, which needs headerInfo.
	// A partial mock throws on re-render and Vue keeps the first "All clear".
	const actual = await vi.importActual('../services/workboard.js')
	return {
		...actual,
		fetchBoard: vi.fn().mockResolvedValue({ ok: true, data: { schema: 1, items: [], providers: [] } }),
	}
})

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
 * @param {Function} [loadUpdates] replacement for listAppUpdates; default is a clean zero
 * @return {Promise<object>} the mounted root vm
 */
async function mountWith(component, payloads, loadUpdates) {
	get.mockImplementation((path) => {
		for (const [key, value] of Object.entries(payloads)) {
			if (path.includes(key)) {
				return Promise.resolve(value)
			}
		}
		return Promise.resolve({})
	})
	if (loadUpdates) {
		listAppUpdates.mockReset()
		listAppUpdates.mockImplementation(loadUpdates)
	} else {
		listAppUpdates.mockResolvedValue({ available: true, apps: [], appscount: 0 })
	}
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
	if (component === Home) {
		// Settle every section once so the banner is written against the whole
		// payload set, not whichever card happened to land first.
		await findNamed(vm, 'Home').refresh()
	}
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
		// Settled verdict, not a banner left on the first empty paint.
		expect(bannerText(vm)).toBe('All clear')
		expect(findNamed(vm, 'Home').updatedAt).not.toBe('')
		const text = vm.$el.textContent
		expect(text).toContain('Ops alerts')
		expect(text).toContain('warn + critical')
	})

	it('still shows findings from other checks when inbox_recent is [null]', async () => {
		const vm = await mountWith(Home, {
			'ops-inbox': { inbox_recent: [null] },
			containers: { containers: [{ name: 'web', status: 'running', status_raw: 'Up (unhealthy)' }] },
		})
		expect(bannerText(vm)).toBe('Critical')
		const text = vm.$el.textContent
		expect(text).toContain('unhealthy')
		expect(text).toContain('Ops alerts')
		expect(text).toContain('warn + critical')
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
		axios.get.mockReset()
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

	/**
	 * Run listAppUpdates with axios serving the given OCS envelope. Uses
	 * importActual to bypass the file-level mock of appstoreOcs.js while still
	 * resolving its '@nextcloud/axios' import to the mocked axios above.
	 *
	 * @param {*} ocsData value of data.ocs.data
	 * @return {Promise<object>} listAppUpdates result
	 */
	async function withEnvelope(ocsData) {
		axios.get.mockResolvedValue({ data: { ocs: { meta: { statuscode: 200 }, data: ocsData } } })
		const mod = await vi.importActual('../services/appstoreOcs.js')
		return mod.listAppUpdates()
	}

	/**
	 * Mount Home so its updates fetch calls the real listAppUpdates.
	 *
	 * @param {*} ocsData value of data.ocs.data
	 * @param {object} [payloads] sidecar bodies
	 * @return {Promise<object>} mounted root
	 */
	async function mountHomeWithApps(ocsData, payloads = {}) {
		axios.get.mockResolvedValue({ data: { ocs: { meta: { statuscode: 200 }, data: ocsData } } })
		const mod = await vi.importActual('../services/appstoreOcs.js')
		return mountWith(Home, payloads, () => mod.listAppUpdates())
	}

	it('rejects data: [{}] instead of reporting zero genuine updates', async () => {
		const result = await withEnvelope([{}])
		expect(result.appscount).toBe(0)
		expect(result.apps).toEqual([])
		expect(result.available).toBe(false)
		expect(result.malformed).toBe(true)

		const notAList = await withEnvelope({})
		expect(notAList.malformed).toBe(true)
		expect(notAList.available).toBe(false)
		expect(notAList.appscount).toBe(0)
	})

	it('keeps pending updates from usable rows and still marks the listing malformed', async () => {
		const result = await withEnvelope([
			{},
			{ id: 'deck', name: 'Deck', version: '1.2.0', update: '1.3.0' },
		])
		expect(result.malformed).toBe(true)
		expect(result.available).toBe(true)
		expect(result.appscount).toBe(1)
		expect(result.apps[0].id).toBe('deck')
	})

	it('keeps a valid listing with no pending updates as zero updates', async () => {
		const result = await withEnvelope([
			{ id: 'files', name: 'Files', version: '1.0.0' },
			{ id: 'deck', name: 'Deck', version: '1.2.0', update: '1.3.0' },
		])
		expect(result.malformed).toBeFalsy()
		expect(result.appscount).toBe(1)
		expect(result.apps[0].id).toBe('deck')

		const noneResult = await withEnvelope([{ id: 'files', name: 'Files', version: '1.0.0' }])
		expect(noneResult.available).toBe(true)
		expect(noneResult.malformed).toBeFalsy()
		expect(noneResult.appscount).toBe(0)
		expect(noneResult.apps).toEqual([])
	})

	it('does not treat a malformed listing as All clear, and leaves a failed fetch quiet', () => {
		const malformed = assess({ updates: { available: false, apps: [], appscount: 0, malformed: true } })
		expect(malformed.level).not.toBe(OK)
		expect(malformed.items.some((item) => /incomplete/i.test(item.title))).toBe(true)
		expect(assess({ updates: { appscount: 0, available: false } }).items).toHaveLength(0)
	})

	it('does not show All clear for OCS data: [{}]', async () => {
		const vm = await mountHomeWithApps([{}])
		expect(bannerText(vm)).toBe('Needs attention')
		expect(vm.$el.textContent).toContain('listing incomplete')
		expect(vm.$el.textContent).not.toContain('up to date')
	})

	it('still shows no updates for a valid app list with nothing pending', async () => {
		const vm = await mountHomeWithApps([{ id: 'files', name: 'Files', version: '1.0.0' }])
		expect(bannerText(vm)).toBe('All clear')
		const text = vm.$el.textContent
		expect(text).toContain('up to date')
		expect(text).not.toContain('listing incomplete')
	})
})
