<template>
	<section class="nc-tower-needs-sarge-list" aria-label="Needs you">
		<h3>Needs you</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">Nothing is waiting on you.</p>
		<ul v-else>
			<li v-for="(row, index) in rows" :key="row.id || `${row.kind}:${row.slice}:${index}`" :data-kind="row.kind || null">
				<strong v-if="row.slice">{{ row.slice }}</strong>
				<span v-if="row.detail">{{ row.detail }}</span>
				<span v-if="row.branch" class="nc-tower-muted">{{ row.branch }}</span>
				<span v-if="row.since" class="nc-tower-muted">{{ row.since }}</span>
				<span v-if="ageOf(row)" class="nc-tower-muted" :data-stale="ageOf(row).stale ? 'true' : 'false'">{{ ageOf(row).stale ? 'stale — ' : '' }}{{ ageOf(row).text }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
import { rowAge } from '../../services/dispatchBoard.js'

/**
 * TFS-19: board.dispatch.needs_sarge items (TFS-14). Fields: id, kind,
 * slice, branch, repo, since, detail. Read-only, text nodes only.
 */
export default {
	name: 'NeedsSargeList',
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
		/** Age of `since`, or null when it does not parse (the raw text still shows). */
		ageOf(row) {
			return rowAge(row.since, this.nowMs)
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
