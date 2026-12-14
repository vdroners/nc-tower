import { afterEach, describe, expect, it, vi } from 'vitest'
import Vue from 'vue'
import DataTable from '../components/DataTable.vue'

// NcTowerIcon is pure presentational SVG; stub it so the mount stays focused
// on the table (same pattern as towerChrome.spec.js view stubs).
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
 * Real mount() of the SFC, like towerChrome.spec.js: render the component
 * into a detached element in the happy-dom document.
 *
 * @param {object} props
 * @return {object} the root Vue instance
 */
function mount(props) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(DataTable, { props }),
	}).$mount(el)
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
 * @return {string[]} first cell text of every body row, in render order
 */
function bodyColumn(vm, key) {
	const colIndex = vm.$children[0].columns.findIndex((c) => c.key === key)
	return Array.from(vm.$el.querySelectorAll('tbody tr'))
		.filter((tr) => !tr.className.includes('nc-tower-table__empty'))
		.map((tr) => tr.children[colIndex].textContent.trim())
}

const versionColumns = [
	{ key: 'name', label: 'App' },
	{ key: 'version', label: 'Installed' },
	{ key: 'updateVersion', label: 'Available' },
]

const versionRows = [
	{ name: 'a', version: '1.2.0', updateVersion: '1.9.0' },
	{ name: 'b', version: '1.10.0', updateVersion: '1.10.0' },
	{ name: 'c', version: '0.9.1', updateVersion: '1.10.1' },
	{ name: 'd', version: '1.10.0-rc.1', updateVersion: '2.0.0' },
]

const timeColumns = [
	{ key: 'time', label: 'Time' },
	{ key: 'level', label: 'Level' },
	{ key: 'message', label: 'Message' },
]

// Nextcloud log "time" values: ISO-8601 with a numeric zone offset, exactly
// as written into nextcloud.log.
const timeRows = [
	{ time: '2026-12-02T11:02:03+00:00', level: 'info', message: 'late morning' },
	{ time: '2026-12-02T09:15:44+00:00', level: 'warning', message: 'early morning' },
	{ time: '2026-12-02T23:59:59+00:00', level: 'error', message: 'late night' },
	{ time: '2026-12-01T23:59:59+00:00', level: 'info', message: 'previous day' },
]

describe('DataTable version sort (ALF-51 P2-TWR-SORT)', () => {
	it('sorts dotted versions numerically per segment so 1.10 > 1.2', async () => {
		const vm = mount({ columns: versionColumns, rows: versionRows, defaultSort: 'version' })
		await Vue.nextTick()
		expect(bodyColumn(vm, 'version')).toEqual(['0.9.1', '1.2.0', '1.10.0', '1.10.0-rc.1'])
	})

	it('sorts the Available column the same way', async () => {
		const vm = mount({ columns: versionColumns, rows: versionRows, defaultSort: 'updateVersion' })
		await Vue.nextTick()
		expect(bodyColumn(vm, 'updateVersion')).toEqual(['1.9.0', '1.10.0', '1.10.1', '2.0.0'])
	})

	it('keeps descending order correct when toggled', async () => {
		const vm = mount({ columns: versionColumns, rows: versionRows, defaultSort: 'version', defaultDesc: true })
		await Vue.nextTick()
		expect(bodyColumn(vm, 'version')).toEqual(['1.10.0-rc.1', '1.10.0', '1.2.0', '0.9.1'])
	})
})

describe('DataTable timestamp sort (ALF-51 P2-TWR-SORT)', () => {
	it('sorts ISO timestamps chronologically, not lexicographically by prefix', async () => {
		const vm = mount({ columns: timeColumns, rows: timeRows, defaultSort: 'time' })
		await Vue.nextTick()
		expect(bodyColumn(vm, 'message')).toEqual(['previous day', 'early morning', 'late morning', 'late night'])
	})

	it('sorts timestamps descending when toggled', async () => {
		const vm = mount({ columns: timeColumns, rows: timeRows, defaultSort: 'time', defaultDesc: true })
		await Vue.nextTick()
		expect(bodyColumn(vm, 'message')).toEqual(['late night', 'late morning', 'early morning', 'previous day'])
	})
})

describe('DataTable sort regressions', () => {
	it('still sorts plain numbers numerically', async () => {
		const vm = mount({
			columns: [{ key: 'n', label: 'N' }],
			rows: [{ n: 100 }, { n: 9 }, { n: 25 }],
			defaultSort: 'n',
		})
		await Vue.nextTick()
		expect(bodyColumn(vm, 'n')).toEqual(['9', '25', '100'])
	})

	it('still sorts plain strings alphabetically', async () => {
		const vm = mount({
			columns: [{ key: 's', label: 'S' }],
			rows: [{ s: 'beta' }, { s: 'Alpha' }, { s: 'gamma' }],
			defaultSort: 's',
		})
		await Vue.nextTick()
		expect(bodyColumn(vm, 's')).toEqual(['Alpha', 'beta', 'gamma'])
	})

	it('sorts on the sortBy companion field when given', async () => {
		const vm = mount({
			columns: [
				{ key: 'used', label: 'Used', sortBy: 'used_bytes' },
			],
			rows: [
				{ used: '521.91 GB', used_bytes: 521.91e9 },
				{ used: '66.59 MB', used_bytes: 66.59e6 },
			],
			defaultSort: 'used',
		})
		await Vue.nextTick()
		expect(bodyColumn(vm, 'used')).toEqual(['66.59 MB', '521.91 GB'])
	})

	it('toggles direction when the same header is clicked twice', async () => {
		const vm = mount({ columns: versionColumns, rows: versionRows, defaultSort: 'version' })
		await Vue.nextTick()
		const table = vm.$children[0]
		table.toggleSort('version')
		await Vue.nextTick()
		expect(bodyColumn(vm, 'version')).toEqual(['1.10.0-rc.1', '1.10.0', '1.2.0', '0.9.1'])
	})
})

describe('DataTable sort regressions (ALF-51 P2-TWR-SORT fix r2)', () => {
	it('F1: sorts Docker memory strings by their leading number (Ops mem column)', async () => {
		const vm = mount({
			columns: [{ key: 'name', label: 'Name' }, { key: 'mem', label: 'Memory' }],
			rows: [
				{ name: 'a', mem: '950MiB / 4GiB' },
				{ name: 'b', mem: '100MiB / 4GiB' },
				{ name: 'c', mem: '9MiB / 4GiB' },
			],
			defaultSort: 'mem',
		})
		await Vue.nextTick()
		expect(bodyColumn(vm, 'mem')).toEqual(['9MiB / 4GiB', '100MiB / 4GiB', '950MiB / 4GiB'])
	})

	it('F2: typed version sort orders patch 2 before 10-rc.1', async () => {
		const vm = mount({
			columns: [{ key: 'version', label: 'Version', sortType: 'version' }],
			rows: [{ version: '1.2.10-rc.1' }, { version: '1.2.2' }],
			defaultSort: 'version',
		})
		await Vue.nextTick()
		expect(bodyColumn(vm, 'version')).toEqual(['1.2.2', '1.2.10-rc.1'])
	})

	// Fix r3: a two-part value is ambiguous (0.5 vs 0.12 is a decimal), so
	// segment order needs the column to say it holds versions. Ops "Installed"
	// declares sortType: 'version' (see dataTableViewColumns.spec.js).
	it('F3: version-typed two-part versions sort by segment, 1.2 before 1.11', async () => {
		const vm = mount({
			columns: [{ key: 'old_version', label: 'Installed', sortType: 'version' }],
			rows: [{ old_version: '1.11' }, { old_version: '1.2' }],
			defaultSort: 'old_version',
		})
		await Vue.nextTick()
		expect(bodyColumn(vm, 'old_version')).toEqual(['1.2', '1.11'])
	})
})
