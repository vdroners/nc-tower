import { describe, expect, it } from 'vitest'
import Vue from 'vue'
import NeedsSargeList from '../components/work/NeedsSargeList.vue'
import LandedList from '../components/work/LandedList.vue'
import AlertsList from '../components/work/AlertsList.vue'
import DispatchBoard from '../components/work/DispatchBoard.vue'

function mountList(component, rows) {
	const el = document.createElement('div')
	const vm = new Vue({ render: (h) => h(component, { props: { rows } }) }).$mount(el)
	return vm
}

describe('read-only dispatch lists', () => {
	it('mounts one grant-waiting row without a Grant button', () => {
		const vm = mountList(NeedsSargeList, [{ id: 'ask-1', item: 'tower-19', question: 'Grant this run?', askedAt: '4:30 PM PT' }])
		expect(vm.$el.textContent).toContain('Grant this run?')
		expect(vm.$el.textContent).toContain('tower-19')
		expect(vm.$el.textContent).toContain('4:30 PM PT')
		expect(vm.$el.querySelector('button')).toBeNull()
		vm.$destroy()
	})

	it('mounts one landed row without a Land button', () => {
		const vm = mountList(LandedList, [{ id: 'done-1', title: 'Tower slice', branch: 'feat/tower-slice', stageLabel: 'Merged' }])
		expect(vm.$el.textContent).toContain('Tower slice')
		expect(vm.$el.textContent).toContain('feat/tower-slice')
		expect(vm.$el.textContent).toContain('Merged')
		expect(vm.$el.querySelector('button')).toBeNull()
		vm.$destroy()
	})

	it('mounts alert text as a text node and has no buttons', () => {
		const alert = 'Check <img id="injected" src="x"> before continuing'
		const vm = mountList(AlertsList, [{ id: 'alert-1', alert, severity: 'warn', since: '5m ago' }])
		expect(vm.$el.textContent).toContain(alert)
		expect(vm.$el.querySelector('#injected')).toBeNull()
		expect(vm.$el.querySelector('img')).toBeNull()
		expect(vm.$el.querySelector('button')).toBeNull()
		vm.$destroy()
	})

	it.each([
		[NeedsSargeList, 'Nothing is waiting on you.'],
		[LandedList, 'No landed rows in this reading.'],
		[AlertsList, 'No alerts.'],
	])('uses a distinct empty sentence', (component, sentence) => {
		const empty = mountList(component, [])
		expect(empty.$el.textContent).toContain(sentence)
		expect(empty.$el.textContent).not.toContain('no reading')
		empty.$destroy()
		const missing = mountList(component, null)
		expect(missing.$el.textContent).toContain('no reading')
		expect(missing.$el.textContent).not.toContain(sentence)
		missing.$destroy()
	})

	const NOW = Date.parse('2026-12-15T20:00:00Z')
	function mountBoard(board) {
		const el = document.createElement('div')
		return new Vue({ render: (h) => h(DispatchBoard, { props: { board, nowMs: NOW } }) }).$mount(el)
	}

	it('shows the three lists on the Pipeline board with ages and a stale marker', () => {
		const vm = mountBoard({
			needs_sarge: [
				{ id: 'a1', item: 'tower-19', question: 'Grant this run?', asked_at: '2026-12-15T19:55:00Z' },
				{ id: 'x1', text: 'Gateway down', severity: 'error', since: '2026-12-15T18:00:00Z' },
			],
			dispatch: { read_at: Math.floor(NOW / 1000) - 60, slices: [{ id: 'done-1', column: 'landed', branch: 'feat/done' }] },
		})
		const text = vm.$el.textContent
		expect(vm.$el.querySelector('.nc-tower-needs-sarge-list').textContent).toContain('Grant this run?')
		expect(vm.$el.querySelector('.nc-tower-needs-sarge-list').textContent).toContain('5m old')
		expect(vm.$el.querySelector('.nc-tower-alerts-list').textContent).toContain('Gateway down')
		expect(vm.$el.querySelector('.nc-tower-alerts-list [data-stale="true"]').textContent).toContain('stale')
		expect(vm.$el.querySelector('.nc-tower-landed-list').textContent).toContain('done-1')
		expect(text).not.toContain('Nothing is waiting on you.')
		expect(vm.$el.querySelector('.nc-tower-dispatch-board__lists button')).toBeNull()
		vm.$destroy()
	})

	it('passes null through: a board with no needs_sarge and no dispatch reads "no reading", not empty', () => {
		const vm = mountBoard({})
		const lists = vm.$el.querySelector('.nc-tower-dispatch-board__lists').textContent
		expect(lists).not.toContain('Nothing is waiting on you.')
		expect(lists).not.toContain('No alerts.')
		expect(lists).not.toContain('No landed rows')
		expect(lists.match(/no reading/g)).toHaveLength(3)
		vm.$destroy()
	})

	it('shows the empty sentence when needs_sarge is a real empty list', () => {
		const vm = mountBoard({ needs_sarge: [] })
		expect(vm.$el.textContent).toContain('Nothing is waiting on you.')
		expect(vm.$el.textContent).toContain('No alerts.')
		vm.$destroy()
	})
})
