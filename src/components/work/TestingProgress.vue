<template>
	<div v-if="rows.length" class="nc-tower-freeroute-testing" role="group" aria-label="Testing progress">
		<h4 class="nc-tower-freeroute__heading">Testing progress</h4>
		<ul class="nc-tower-freeroute-testing__list">
			<li v-for="row in rows" :key="row.key" class="nc-tower-freeroute-testing__row" :data-lane="row.lane">
				<span class="nc-tower-freeroute-testing__model">{{ row.title }}</span>
				<span v-if="row.progress" class="nc-tower-freeroute-testing__progress">{{ row.progress }}</span>
				<span v-if="row.passFailText !== '—'" class="nc-tower-freeroute-testing__passfail">{{ row.passFailText }}</span>
				<span v-if="row.stateText" class="nc-tower-chip" :data-state="row.state">{{ row.stateText }}</span>
				<span v-if="row.probePending" class="nc-tower-chip nc-tower-freeroute-testing__probe" data-probe="pending">probe pending</span>
				<span v-if="row.timeoutText" class="nc-tower-freeroute-testing__timeout">{{ row.timeoutText }}</span>
				<span v-if="row.phrases.length" class="nc-tower-freeroute-testing__distance">{{ row.phrases.join(' · ') }}</span>
			</li>
		</ul>
	</div>
</template>

<script>
import { testingRows } from '../../services/workFreeRoute.js'

const STATE_TEXT = Object.freeze({
	testing: 'testing',
	probation: 'probation',
	probe_pending: 'probe pending',
	timeout: 'timeout',
	disabled: 'disabled',
})

/**
 * Per-model testing progress (plan r3): one compact row per
 * `freetier.testing[]` entry with jobs done out of target, pass/fail so far,
 * the distances to ranked / timeout / disabled, and the probe-pending mark.
 * Presentational only: the tab owns the data and the refresh.
 */
export default {
	name: 'TestingProgress',
	props: {
		freetier: {
			type: Object,
			default: null,
		},
	},
	computed: {
		/**
		 * @return {Array<object>} display rows, probe-pending first
		 */
		rows() {
			const rows = testingRows(this.freetier).map((row, index) => ({
				...row,
				key: `${row.lane}-${index}`,
				title: row.model || row.lane,
				stateText: row.state && row.state !== 'testing' ? (STATE_TEXT[row.state] || row.state) : '',
			}))
			return [...rows.filter((row) => row.probePending), ...rows.filter((row) => !row.probePending)]
		},
	},
}
</script>
