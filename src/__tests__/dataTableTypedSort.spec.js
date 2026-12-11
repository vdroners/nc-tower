import { afterEach, describe, expect, it } from 'vitest'
import Vue from 'vue'
import DataTable from '../components/DataTable.vue'

const mounted = []

/**
 * Mount the real DataTable with the given columns and rows.
 *
 * @param {Array<object>} columns column definitions
 * @param {Array<object>} rows table rows
 * @param {object} [props] extra props
 * @return {Vue} the mounted root vm
 */
function mountTable(columns, rows, props = {}) {
	const el = document.createElement('div')
	document.body.appendChild(el)
	const vm = new Vue({
		render: (h) => h(DataTable, { props: { columns, rows, ...props } }),
	}).$mount(el)
	mounted.push(vm)
	return vm
}

/**
 * @param {Vue} vm mounted table
 * @param {string} key column key
 * @return {Array<string>} the rendered cell texts of that column, in order
 */
function columnText(vm, key) {
	const index = vm.$children[0].columns.findIndex((c) => c.key === key)
	return Array.from(vm.$el.querySelectorAll('tbody tr')).map((tr) => tr.children[index].textContent.trim())
}

afterEach(() => {
	while (mounted.length) {
		mounted.pop().$destroy()
	}
	document.body.innerHTML = ''
})

describe('DataTable typed sorting', () => {
	it('sorts version columns component-wise so 1.10 follows 1.9', async () => {
		const vm = mountTable(
			[{ key: 'appid', label: 'App' }, { key: 'version', label: 'Version', sortType: 'version' }],
			[
				{ appid: 'a', version: '1.9' },
				{ appid: 'b', version: '1.10' },
				{ appid: 'c', version: '1.2' },
			],
		)
		// setSort updates the computed rows immediately, but the table paints
		// on the next tick. Reading the cells before that still shows input order.
		vm.$children[0].setSort('version')
		await Vue.nextTick()
		expect(columnText(vm, 'version')).toEqual(['1.2', '1.9', '1.10'])
	})

	it('sorts epoch columns on raw seconds, not the leading digits', async () => {
		const vm = mountTable(
			[{ key: 'time', label: 'Time', sortType: 'epoch' }],
			[
				{ time: 1767000000 }, // 2026, late in the year
				{ time: 1735689600 }, // 2025-01-01, smaller leading digits
			],
		)
		vm.$children[0].setSort('time')
		await Vue.nextTick()
		expect(columnText(vm, 'time')).toEqual(['1735689600', '1767000000'])
	})

	it('sorts same-year ISO timestamps by the instant, not the year prefix', async () => {
		const vm = mountTable(
			[{ key: 'time', label: 'Time', sortType: 'epoch' }],
			[
				{ time: '2026-11-02T15:04:05Z' },
				{ time: '2026-01-15T08:00:00+00:00' },
			],
		)
		vm.$children[0].setSort('time')
		await Vue.nextTick()
		expect(columnText(vm, 'time')).toEqual([
			'2026-01-15T08:00:00+00:00',
			'2026-11-02T15:04:05Z',
		])
	})

	it('sorts IP columns octet by octet so 10.0.0.10 follows 10.0.0.9', async () => {
		const vm = mountTable(
			[{ key: 'ip', label: 'IP', sortType: 'ip' }],
			[
				{ ip: '10.0.0.10' },
				{ ip: '10.0.0.9' },
				{ ip: '192.168.1.2' },
			],
		)
		vm.$children[0].setSort('ip')
		await Vue.nextTick()
		expect(columnText(vm, 'ip')).toEqual(['10.0.0.9', '10.0.0.10', '192.168.1.2'])
	})

	it('sorts byte columns by real size, not the decimal prefix', async () => {
		const vm = mountTable(
			[{ key: 'bytes_h', label: 'Size', sortType: 'bytes' }],
			[
				{ bytes_h: '521.91 GB' },
				{ bytes_h: '66.59 MB' },
				{ bytes_h: '1.5 TB' },
			],
		)
		vm.$children[0].setSort('bytes_h')
		await Vue.nextTick()
		expect(columnText(vm, 'bytes_h')).toEqual(['66.59 MB', '521.91 GB', '1.5 TB'])
	})

	it('keeps sorting a human size on its raw byte key', async () => {
		const vm = mountTable(
			[{ key: 'used', label: 'Used', align: 'end', sortBy: 'used_bytes' }],
			[
				{ used: '1.5 TB', used_bytes: 1.5 * (1024 ** 4) },
				{ used: '900 GB', used_bytes: 900 * (1024 ** 3) },
				{ used: '66.59 MB', used_bytes: 66.59 * (1024 ** 2) },
			],
		)
		vm.$children[0].setSort('used')
		await Vue.nextTick()
		expect(columnText(vm, 'used')).toEqual(['66.59 MB', '900 GB', '1.5 TB'])
	})

	it('sorts from the desktop header on click and reverses on Enter', async () => {
		const vm = mountTable(
			[{ key: 'version', label: 'Version', sortType: 'version' }],
			[{ version: '1.9' }, { version: '1.10' }],
		)
		const th = vm.$el.querySelector('thead th')
		th.click()
		await Vue.nextTick()
		expect(columnText(vm, 'version')).toEqual(['1.9', '1.10'])
		th.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter' }))
		await Vue.nextTick()
		expect(columnText(vm, 'version')).toEqual(['1.10', '1.9'])
	})

	it('sorts from the mobile card sorter select and direction button', async () => {
		const vm = mountTable(
			[{ key: 'version', label: 'Version', sortType: 'version' }],
			[{ version: '1.10' }, { version: '1.9' }],
		)
		const table = vm.$children[0]
		const select = vm.$el.querySelector('.nc-tower-table__cardsort select')
		select.value = 'version'
		select.dispatchEvent(new Event('change'))
		await Vue.nextTick()
		expect(columnText(vm, 'version')).toEqual(['1.9', '1.10'])
		expect(table.sortAsc).toBe(true)
		vm.$el.querySelector('.nc-tower-table__cardsort-dir').click()
		await Vue.nextTick()
		expect(columnText(vm, 'version')).toEqual(['1.10', '1.9'])
	})
})
