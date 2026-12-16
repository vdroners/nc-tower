import { describe, expect, it } from 'vitest'
import Vue from 'vue'
import NeedsSargeList from '../components/work/NeedsSargeList.vue'
import LandedList from '../components/work/LandedList.vue'
import AlertsList from '../components/work/AlertsList.vue'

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
})
