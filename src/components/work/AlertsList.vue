<template>
	<section class="nc-tower-alerts-list" aria-label="Alerts">
		<h3>Alerts</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">No alerts.</p>
		<ul v-else>
			<li v-for="row in rows" :key="row.id || row.alert" :data-severity="row.severity || null">
				<span>{{ row.alert || row.question }}</span>
				<span v-if="row.since" class="nc-tower-muted">{{ row.since }}</span>
				<span v-if="ageOf(row)" class="nc-tower-muted" :data-stale="ageOf(row).stale ? 'true' : 'false'">{{ ageOf(row).stale ? 'stale — ' : '' }}{{ ageOf(row).text }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
import { formatAge, parseReadAt, STALE_AFTER_MS } from '../../services/dispatchBoard.js'

export default {
	name: 'AlertsList',
	props: {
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
		/** Age of the row, or null when its time is not machine-readable (the raw text still shows). */
		ageOf(row) {
			const at = parseReadAt(row.sinceRaw)
			if (at == null) {
				return null
			}
			const age = Math.max(0, (this.nowMs == null ? Date.now() : this.nowMs) - at)
			return { text: formatAge(age), stale: age > STALE_AFTER_MS }
		},
	},
}
</script>

<style lang="scss" scoped>
ul {
	margin: 0;
	padding-left: 20px;
}

li > span + span::before {
	content: ' · ';
}
</style>
