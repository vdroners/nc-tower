<template>
	<section class="nc-tower-landed-list" aria-label="Landed">
		<h3>Landed</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">No landed rows in this reading.</p>
		<ul v-else>
			<li v-for="(row, index) in rows" :key="`${row.slice}:${index}`" :data-outcome="row.outcome || null">
				<strong v-if="row.slice">{{ row.slice }}</strong>
				<span v-if="row.outcome">{{ outcomeLabel(row.outcome) }}</span>
				<span v-if="row.branch" class="nc-tower-muted">{{ row.branch }}</span>
				<code v-if="row.commit" class="nc-tower-muted">{{ row.commit }}</code>
				<span v-if="row.ts" class="nc-tower-muted">{{ row.ts }}</span>
				<span v-if="ageOf(row)" class="nc-tower-muted" :data-stale="ageOf(row).stale ? 'true' : 'false'">{{ ageOf(row).stale ? 'stale — ' : '' }}{{ ageOf(row).text }}</span>
				<span v-if="row.note" class="nc-tower-muted">{{ row.note }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
import { rowAge } from '../../services/dispatchBoard.js'

const OUTCOME_LABEL = {
	landed: 'landed',
	merged_external: 'merged outside the dispatcher',
}

/**
 * TFS-19: board.dispatch.landed items (TFS-14 history). Fields: slice,
 * outcome, branch, repo, commit, ts, note. Read-only, text nodes only.
 */
export default {
	name: 'LandedList',
	props: {
		/** Items of a read list; null = no reading. */
		rows: {
			type: Array,
			default: null,
		},
		/** Injectable clock (epoch ms) so the age can be pinned in tests. */
		nowMs: {
			type: Number,
			default: null,
		},
	},
	methods: {
		outcomeLabel(outcome) {
			return OUTCOME_LABEL[outcome] || outcome
		},
		/** Age of `ts`, or null when it does not parse (the raw text still shows). */
		ageOf(row) {
			return rowAge(row.ts, this.nowMs)
		},
	},
}
</script>

<style lang="scss" scoped>
ul {
	margin: 0;
	padding-left: 20px;
}

li > * + *::before {
	content: ' · ';
}
</style>
