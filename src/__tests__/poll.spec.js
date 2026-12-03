import { describe, it, expect, vi } from 'vitest'
import Poller from '../services/poll.js'

/**
 * Tower F18: run() had no in-flight/generation lock, so refresh() and the
 * interval could overlap and a stale response could overwrite newer state.
 * run() now bumps a per-task generation counter; a loader (like the views'
 * fetch()) that captures the generation and checks it before writing state
 * can never apply an out-of-order response.
 */

// Deferred helper: resolve() settles the loader on demand so tests control
// the exact order in which overlapping requests finish.
const deferred = () => {
	let resolve
	let reject
	const promise = new Promise((res, rej) => {
		resolve = res
		reject = rej
	})
	return { promise, resolve, reject }
}

// A view-style loader: it captures the poller's generation for the task at
// start and only writes state when that generation is still current once the
// response arrives — the same contract run() gives callers.
const makeLoader = (poller, name, gate, state, label) => async () => {
	const generation = poller.generations.get(name)
	await gate.promise
	if (poller.generations.get(name) === generation) {
		state.value = label
	}
}

describe('Poller generation lock', () => {
	it('runs a single refresh to completion and applies its result', async () => {
		const poller = new Poller()
		const state = { value: null }
		poller.add('containers', async () => { state.value = 'fresh' }, 10000)
		await poller.refresh('containers')
		expect(state.value).toBe('fresh')
	})

	it('ignores a stale run that settles after a newer run of the same task', async () => {
		const poller = new Poller()
		const state = { value: null }
		const first = deferred()
		const second = deferred()
		poller.add('host', makeLoader(poller, 'host', first, state, 'old'))
		const run1 = poller.run('host')
		poller.add('host', makeLoader(poller, 'host', second, state, 'new'))
		const run2 = poller.run('host')
		second.resolve() // newer response arrives first and applies
		await run2
		expect(state.value).toBe('new')
		first.resolve() // stale response arrives last; must not clobber
		await run1
		expect(state.value).toBe('new')
	})

	it('does not let a slow older refresh() clobber a newer refresh() result', async () => {
		const poller = new Poller()
		const state = { value: null }
		const oldGate = deferred()
		const newGate = deferred()
		const gates = [oldGate, newGate]
		const labels = ['old', 'new']
		let call = 0
		poller.add('smart', () => {
			const index = call
			call += 1
			return makeLoader(poller, 'smart', gates[index], state, labels[index])()
		})
		const refreshOld = poller.refresh('smart')
		const refreshNew = poller.refresh('smart')
		newGate.resolve()
		await refreshNew
		expect(state.value).toBe('new')
		oldGate.resolve()
		await refreshOld
		expect(state.value).toBe('new')
	})

	it('serialises overlapping interval and manual refresh of the same task', async () => {
		vi.useFakeTimers()
		try {
			const poller = new Poller()
			const state = { value: null }
			const gates = [deferred(), deferred()]
			const labels = ['old', 'new']
			let call = 0
			poller.add('inbox', () => {
				const index = call
				call += 1
				return makeLoader(poller, 'inbox', gates[index], state, labels[index])()
			}, 1000)
			poller.start()
			// Interval tick fires while the first run is still in flight.
			vi.advanceTimersByTime(1000)
			expect(call).toBe(2)
			gates[1].resolve() // newer run settles first
			await vi.advanceTimersByTimeAsync(0)
			expect(state.value).toBe('new')
			gates[0].resolve() // stale first run settles last
			await vi.advanceTimersByTimeAsync(0)
			expect(state.value).toBe('new')
			poller.stop()
		} finally {
			vi.useRealTimers()
		}
	})

	it('still runs each task when refresh() is called without a name', async () => {
		const poller = new Poller()
		const seen = []
		poller.add('a', async () => { seen.push('a') }, 1000)
		poller.add('b', async () => { seen.push('b') }, 1000)
		await poller.refresh()
		expect([...seen].sort()).toEqual(['a', 'b'])
	})

	it('keeps loader errors isolated per task', async () => {
		const poller = new Poller()
		const seen = []
		poller.add('bad', async () => { throw new Error('boom') }, 1000)
		poller.add('good', async () => { seen.push('good') }, 1000)
		await poller.refresh()
		expect(seen).toEqual(['good'])
	})
})
