import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import DataTable from '../components/DataTable.vue'
import Apps from '../views/Apps.vue'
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
