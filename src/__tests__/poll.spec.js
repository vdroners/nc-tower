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
// start() touches document; give bare-node runs a minimal stand-in so the
// spec behaves the same with or without happy-dom installed.
const ensureDocument = () => {
	if (typeof document === 'undefined') {
		vi.stubGlobal('document', {
			visibilityState: 'visible',
			addEventListener: () => {},
			removeEventListener: () => {},
		})
	}
}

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

	it('never overlaps runs of one task and ends on the newest response', async () => {
		const poller = new Poller()
		const state = { value: null }
		const gates = [deferred(), deferred()]
		let call = 0
		let live = 0
		let peak = 0
		// Existing-style loader: writes state directly, no generation check.
		poller.add('host', async () => {
			const index = call
			call += 1
			live += 1
			peak = Math.max(peak, live)
			const value = await gates[index].promise
			state.value = value
			live -= 1
		})
		const run1 = poller.run('host')
		const run2 = poller.refresh('host')
		expect(call).toBe(1) // second run waits for the first
		gates[0].resolve('older')
		await run1
		await Promise.resolve()
		expect(call).toBe(2)
		gates[1].resolve('newer')
		await run2
		expect(state.value).toBe('newer')
		expect(peak).toBe(1)
	})

	it('shares one queued run between callers that arrive while busy', async () => {
		const poller = new Poller()
		let call = 0
		const gate = deferred()
		poller.add('smart', async () => {
			call += 1
			if (call === 1) {
				await gate.promise
			}
		})
		const first = poller.run('smart')
		const second = poller.run('smart')
		const third = poller.run('smart')
		gate.resolve()
		await Promise.all([first, second, third])
		expect(call).toBe(2)
	})

	it('keeps the newer manual refresh when an interval response lands late', async () => {
		vi.useFakeTimers()
		ensureDocument()
		try {
			const poller = new Poller()
			const state = { value: null }
			const gates = [deferred(), deferred(), deferred()]
			let call = 0
			// Existing-style loader writing state straight from the response.
			poller.add('host', async () => {
				const index = call
				call += 1
				state.value = await gates[index].promise
			}, 1000)
			poller.start() // startup run
			gates[0].resolve('startup')
			await vi.advanceTimersByTimeAsync(0)
			vi.advanceTimersByTime(1000) // interval run, response held
			expect(call).toBe(2)
			const manual = poller.refresh('host')
			gates[2].resolve('newer') // manual response is ready first
			await vi.advanceTimersByTimeAsync(0)
			expect(state.value).not.toBe('newer') // still queued behind interval
			gates[1].resolve('older')
			await vi.advanceTimersByTimeAsync(0)
			await manual
			expect(state.value).toBe('newer')
			poller.stop()
		} finally {
			vi.useRealTimers()
			vi.unstubAllGlobals()
			vi.unstubAllGlobals()
		}
	})

	it('shares the in-flight run for single tasks', async () => {
		const poller = new Poller()
		let call = 0
		const gate = deferred()
		poller.add('one', async () => { call += 1; await gate.promise }, 1000, { single: true })
		const a = poller.run('one')
		const b = poller.run('one')
		gate.resolve()
		await Promise.all([a, b])
		expect(call).toBe(1)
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
