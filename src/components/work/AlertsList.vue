<template>
	<section class="nc-tower-alerts-list" aria-label="Alerts">
		<h3>Alerts</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">No alerts.</p>
		<ul v-else>
			<li v-for="(row, index) in rows" :key="row.id || `${row.slice}:${index}`" :data-severity="row.severity || null">
				<span>{{ row.text }}</span>
				<strong v-if="row.slice">{{ row.slice }}</strong>
				<span v-if="row.ts" class="nc-tower-muted">{{ row.ts }}</span>
				<span v-if="ageOf(row)" class="nc-tower-muted" :data-stale="ageOf(row).stale ? 'true' : 'false'">{{ ageOf(row).stale ? 'stale — ' : '' }}{{ ageOf(row).text }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
import { rowAge } from '../../services/dispatchBoard.js'

/**
 * TFS-19: board.dispatch.alerts items (TFS-14). Fields: id, kind,
 * severity, slice, ts, text. Read-only, text nodes only.
 */
export default {
	name: 'AlertsList',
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
