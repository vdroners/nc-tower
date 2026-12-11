/**
 * Tiered polling.
 *
 * 1.8 refreshed all thirteen Ops sections on one 12 s tick, which re-ran a
 * five-disk `smartctl -a` sweep every twelve seconds and rebuilt every table
 * from scratch. Each task now carries its own interval, nothing polls while
 * the tab is hidden, and a hidden tab catches up once on return.
 */
export default class Poller {

	constructor() {
		this.tasks = new Map()
		this.timers = new Map()
		// Per-task generation counter (Tower F18). Every run() bumps its
		// task's generation and captures it; when the loader settles, the
		// captured generation is compared against the current one and a
		// stale response is dropped instead of overwriting newer state.
		this.generations = new Map()
		this.running = false
		this.onVisibility = this.handleVisibility.bind(this)
	}

	/**
	 * @param {string} name task id
	 * @param {Function} fn async loader
	 * @param {number} intervalMs how often to repeat
	 * @param {{jitterMs?: number, single?: boolean}} [opts] jitterMs spreads each
	 *   wait by +/- that many ms; single shares the in-flight run instead of queueing another
	 */
	add(name, fn, intervalMs, opts = {}) {
		this.tasks.set(name, {
			fn,
			intervalMs,
			jitterMs: Number(opts.jitterMs) > 0 ? Number(opts.jitterMs) : 0,
			single: opts.single === true,
			active: null,
			queued: null,
		})
	}

	/** Run every task once, then schedule each on its own interval. */
	start() {
		this.running = true
		document.addEventListener('visibilitychange', this.onVisibility)
		for (const name of this.tasks.keys()) {
			this.run(name)
			this.schedule(name)
		}
	}

	stop() {
		this.running = false
		document.removeEventListener('visibilitychange', this.onVisibility)
		for (const timer of this.timers.values()) {
			clearInterval(timer)
			clearTimeout(timer)
		}
		this.timers.clear()
	}

	/**
	 * @param {string} [name] task to refresh; omit for all
	 * @return {Promise<void>} resolves once the run(s) settle
	 */
	async refresh(name) {
		const names = name ? [name] : [...this.tasks.keys()]
		await Promise.all(names.map((key) => this.run(key)))
	}

	/**
	 * @param {string} name task id
	 * @return {Promise<void>} resolves when the loader settles
	 */
	async run(name) {
		const task = this.tasks.get(name)
		if (!task) {
			return
		}
		if (task.single && task.active) {
			return task.active
		}
		if (task.active) {
			// Loaders write their own state the moment a response lands, so
			// two overlapping runs can finish out of order and leave the
			// older response on screen. Never overlap: queue one follow-up
			// run behind the active one. Callers arriving meanwhile share
			// that queued run, and it always starts (and so writes) last.
			if (!task.queued) {
				task.queued = task.active.then(() => {
					task.queued = null
					return this.launch(task, name)
				})
			}
			return task.queued
		}
		return this.launch(task, name)
	}

	/**
	 * @param {object} task the stored task
	 * @param {string} name task id
	 * @return {Promise<void>} resolves when the loader settles
	 */
	launch(task, name) {
		const call = this.call(name, task)
		task.active = call
		call.then(() => {
			if (task.active === call) {
				task.active = null
			}
		})
		return call
	}

	/**
	 * @param {string} name task id
	 * @param {object} task the stored task
	 * @return {Promise<void>} resolves when the loader settles
	 */
	async call(name, task) {
		// Bump this task's generation so any earlier in-flight run of the
		// same task is treated as stale when it settles (Tower F18).
		const generation = (this.generations.get(name) || 0) + 1
		this.generations.set(name, generation)
		try {
			await task.fn()
		} catch (error) {
			// Loaders own their error state; never let one poisoned task
			// tear down the interval for every other section.
			console.error(`[nc_tower] poll ${name}`, error)
		}
		// The loader has settled. If a newer run of this task started while
		// this one was in flight, this response is out of order: the newer
		// run owns the state now, so drop the stale completion.
		if (this.generations.get(name) !== generation) {
			return
		}
		this.onSettled(name, generation)
	}

	/**
	 * Hook for the newest settled generation of a task. The base Poller
	 * keeps no state of its own, but the generation check in run() guarantees
	 * this only ever fires for the latest generation, so a late response for
	 * an older generation can never apply after a newer one.
	 *
	 * @param {string} name task id
	 * @param {number} generation the generation that just settled
	 */
	onSettled(name, generation) {
		// No-op in the base class; tasks apply their own state inside fn().
	}

	/**
	 * @param {string} name task id
	 */
	schedule(name) {
		const task = this.tasks.get(name)
		if (!task || this.timers.has(name)) {
			return
		}
		if (task.jitterMs > 0) {
			const wait = () => {
				const delta = (Math.random() * 2 - 1) * task.jitterMs
				this.timers.set(name, setTimeout(() => {
					if (!this.running) {
						return
					}
					if (document.visibilityState !== 'hidden') {
						this.run(name)
					}
					wait()
				}, Math.max(1000, task.intervalMs + delta)))
			}
			wait()
			return
		}
		this.timers.set(name, setInterval(() => {
			if (document.visibilityState !== 'hidden') {
				this.run(name)
			}
		}, task.intervalMs))
	}

	handleVisibility() {
		if (document.visibilityState === 'visible' && this.running) {
			this.refresh()
		}
	}

}
