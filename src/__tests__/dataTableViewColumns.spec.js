import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import DataTable from '../components/DataTable.vue'
import Apps from '../views/Apps.vue'
import Host from '../views/Host.vue'
import Ops from '../views/Ops.vue'

// The views are imported only to read their real column definitions from
// data(), so these specs break if a production column loses (or never gets)
// the sortType it needs. Network and dialog modules are mocked so the
// imports stay side-effect free, as in opsContainerOutput.spec.js.
vi.mock('../services/api.js', () => ({ get: vi.fn(), post: vi.fn() }))
vi.mock('../services/appstoreOcs.js', () => ({
	listAppUpdates: vi.fn().mockResolvedValue({ available: false, apps: [], appscount: 0 }),
	updateApp: vi.fn(),
}))
vi.mock('@nextcloud/dialogs', () => ({ showError: vi.fn(), showSuccess: vi.fn() }))
vi.mock('../components/NcTowerIcon.vue', () => ({
	default: {
		name: 'NcTowerIcon',
		render(h) {
			return h('i', { class: 'nc-tower-icon-stub' })
		},
	},
}))

const mounted = []

/**
 * @param {object} props DataTable props
 * @return {object} the mounted root Vue instance
 */
function mount(props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({ render: (h) => h(DataTable, { props }) }).$mount(el)
	mounted.push(vm)
	return vm
}

afterEach(() => {
	while (mounted.length) {
		mounted.pop().$destroy()
	}
	document.body.innerHTML = ''
})

/**
 * @param {object} vm mounted DataTable root instance
 * @param {string} key column key
 * @return {string[]} cell text of that column for every body row, in render order
 */
function bodyColumn(vm, key) {
	const colIndex = vm.$children[0].columns.findIndex((c) => c.key === key)
	return Array.from(vm.$el.querySelectorAll('tbody tr'))
		.map((tr) => tr.children[colIndex].textContent.trim())
}

/**
 * Click a header cell, as a user would.
 *
 * @param {object} vm mounted DataTable root instance
 * @param {string} label header text
 */
async function clickHeader(vm, label) {
	const th = Array.from(vm.$el.querySelectorAll('thead th')).find((el) => el.textContent.trim() === label)
	th.click()
	await Vue.nextTick()
}

const opsData = Ops.data.call({})
const appsData = Apps.data.call({})
const hostData = Host.data.call({})

/**
 * Every ordering of a list (Heap's algorithm), so a spec can feed the same
 * rows in each order the API could return them.
 *
 * @param {Array} items list to permute
 * @return {Array[]} all permutations
 */
function permutations(items) {
	const out = []
	const a = [...items]
	const c = new Array(a.length).fill(0)
	out.push([...a])
	let i = 1
	while (i < a.length) {
		if (c[i] < i) {
			const k = i % 2 ? c[i] : 0
			;[a[k], a[i]] = [a[i], a[k]]
			out.push([...a])
			c[i]++
			i = 1
		} else {
			c[i] = 0
			i++
		}
	}
	return out
}

// Shapes from `apt list --upgradable` on bookworm (sidecar/app.py): "+dfsg",
// "~deb12u1", an epoch, letters inside a segment ("9.2p1", "2024b").
// The first three form a cycle under the r3 comparator (1.9.2-1 < 1.10.0-1
// numerically, 1.10.0-1 < 1.5+dfsg-1 and 1.5+dfsg-1 < 1.9.2-1 as text or
// parseFloat), so the result used to depend on the input order.
const APT_CYCLE = ['1.10.0-1', '1.9.2-1', '1.5+dfsg-1']
const APT_INSTALLED_SORTED = [
	'1.5+dfsg-1',
	'1.9.2-1',
	'1.10.0-1',
	'3.0.15-1~deb12u1',
	'9.2p1-2+deb12u3',
	'10.42-2',
	'2024b-0+deb12u1',
	'1:1.2.13.dfsg-1',
]
// Debian revisions: "~" sorts before the bare revision, deb12u9 < deb12u10.
const APT_AVAILABLE_SORTED = [
	'2.36-9+deb12u9',
	'2.36-9+deb12u10',
	'3.0.15-1~deb12u1',
	'3.0.15-1',
	'5:27.3.1-1~debian.12~bookworm',
]

/**
 * Mount a package table per input order, click a header, and collect the
 * distinct rendered orders.
 *
 * @param {object[]} columns real view packageColumns
 * @param {string} field old_version or new_version
 * @param {string} label header to click
 * @param {string[][]} orders input orders of the version values
 * @return {Promise<Set<string>>} distinct rendered orders, JSON encoded
 */
async function renderedOrders(columns, field, label, orders) {
	const seen = new Set()
	for (const order of orders) {
		const rows = order.map((version, i) => ({ name: `pkg${i}`, [field]: version }))
		const vm = mount({ columns, rows })
		await clickHeader(vm, label)
		seen.add(JSON.stringify(bodyColumn(vm, field)))
		vm.$destroy()
		mounted.splice(mounted.indexOf(vm), 1)
		document.body.innerHTML = ''
	}
	return seen
}

/**
 * The input order as given, reversed, and every rotation of both.
 *
 * @param {string[]} list values
 * @return {string[][]} input orders
 */
function rotations(list) {
	const out = []
	for (const base of [list, [...list].reverse()]) {
		for (let i = 0; i < base.length; i++) {
			out.push([...base.slice(i), ...base.slice(0, i)])
		}
	}
	return out
}

describe('DataTable with real Ops columns (ALF-51 P2-TWR-SORT fix r3)', () => {
	it('F1: sorts sub-1% container CPU (float cpu_pct) numerically', async () => {
		const vm = mount({
			columns: opsData.containerColumns,
			rows: [
				{ name: 'a', cpu: '0.50%', cpu_pct: 0.5 },
				{ name: 'b', cpu: '0.12%', cpu_pct: 0.12 },
				{ name: 'c', cpu: '0.05%', cpu_pct: 0.05 },
			],
		})
		await clickHeader(vm, 'CPU')
		expect(bodyColumn(vm, 'cpu')).toEqual(['0.05%', '0.12%', '0.50%'])
	})

	it('F1: sorts GPU power draw with the same integer part numerically', async () => {
		const vm = mount({
			columns: opsData.gpuColumns,
			rows: [
				{ name: 'gpu0', power_draw_w: 35.5 },
				{ name: 'gpu1', power_draw_w: 35.12 },
			],
		})
		await clickHeader(vm, 'Power')
		expect(bodyColumn(vm, 'power_draw_w')).toEqual(['35.12', '35.5'])
	})

	it('F1: sorts two-part decimal strings in an untyped column as numbers', async () => {
		const vm = mount({
			columns: [{ key: 'v', label: 'V' }],
			rows: [{ v: '0.5' }, { v: '0.25' }],
		})
		await clickHeader(vm, 'V')
		expect(bodyColumn(vm, 'v')).toEqual(['0.25', '0.5'])
	})

	it('F1/F3: package Installed and Available columns sort two-part versions by segment', async () => {
		const rows = [
			{ name: 'a', old_version: '1.11', new_version: '2.10' },
			{ name: 'b', old_version: '1.2', new_version: '2.9' },
		]
		const vm = mount({ columns: opsData.packageColumns, rows })
		await clickHeader(vm, 'Installed')
		expect(bodyColumn(vm, 'old_version')).toEqual(['1.2', '1.11'])
		await clickHeader(vm, 'Available')
		expect(bodyColumn(vm, 'new_version')).toEqual(['2.9', '2.10'])
	})
})

describe('DataTable with real Apps columns (ALF-51 P2-TWR-SORT fix r3)', () => {
	it('F2: orders numeric prerelease identifiers numerically, beta.2 before beta.10', async () => {
		const vm = mount({
			columns: appsData.appColumns,
			rows: [
				{ appid: 'x', version: '1.0.0-beta.10' },
				{ appid: 'y', version: '1.0.0-beta.2' },
			],
		})
		await clickHeader(vm, 'Version')
		expect(bodyColumn(vm, 'version')).toEqual(['1.0.0-beta.2', '1.0.0-beta.10'])
	})

	it('F2: follows semver identifier rules inside the prerelease', async () => {
		const vm = mount({
			columns: appsData.updateColumns,
			rows: [
				{ name: 'a', version: '1.0.0-rc.1', updateVersion: '1.0.0-beta' },
				{ name: 'b', version: '1.0.0-alpha.beta', updateVersion: '1.0.0-beta.11' },
				{ name: 'c', version: '1.0.0-alpha.1', updateVersion: '1.0.0-beta.2' },
				{ name: 'd', version: '1.0.0-alpha', updateVersion: '1.0.0' },
			],
		})
		await clickHeader(vm, 'Installed')
		// numeric identifier < alphanumeric; a shorter identifier list sorts first
		expect(bodyColumn(vm, 'version')).toEqual(['1.0.0-alpha', '1.0.0-alpha.1', '1.0.0-alpha.beta', '1.0.0-rc.1'])
		await clickHeader(vm, 'Available')
		// a bare release still sorts before its prereleases (documented Tower choice)
		expect(bodyColumn(vm, 'updateVersion')).toEqual(['1.0.0', '1.0.0-beta', '1.0.0-beta.2', '1.0.0-beta.11'])
	})
})

for (const [view, data] of [['Ops', opsData], ['Host', hostData]]) {
	describe(`DataTable with real ${view} package columns and apt versions (ALF-51 P2-TWR-SORT fix r4)`, () => {
		it('F1/F2: Installed gives one order for every input order of a former cycle', async () => {
			const seen = await renderedOrders(data.packageColumns, 'old_version', 'Installed', permutations(APT_CYCLE))
			expect([...seen]).toEqual([JSON.stringify(['1.5+dfsg-1', '1.9.2-1', '1.10.0-1'])])
		})

		it('F1/F2: Installed sorts apt versions (epoch, +dfsg, ~deb12u, letters) the same from any input order', async () => {
			const seen = await renderedOrders(data.packageColumns, 'old_version', 'Installed', rotations(APT_INSTALLED_SORTED))
			expect([...seen]).toEqual([JSON.stringify(APT_INSTALLED_SORTED)])
		})

		it('F1/F2: Available orders Debian revisions, ~ before the bare revision', async () => {
			const seen = await renderedOrders(data.packageColumns, 'new_version', 'Available', rotations(APT_AVAILABLE_SORTED))
			expect([...seen]).toEqual([JSON.stringify(APT_AVAILABLE_SORTED)])
		})
	})
}
