<template>
	<Section v-if="panel.show"
		id="work-free-health"
		title="Lane health"
		:summary="summary"
		severity="ok">
		<p v-if="!panel.rows.length" class="nc-tower-freehealth__empty">No lanes reported</p>
		<div v-else class="nc-tower-work-list">
			<article v-for="row in panel.rows" :key="row.id" class="nc-tower-freehealth__lane" :data-lane="row.id" :data-health="row.health">
				<div class="nc-tower-freehealth__head">
					<span class="nc-tower-freehealth__id">{{ row.id }}</span>
					<span v-if="row.model" class="nc-tower-muted">{{ row.model }}</span>
					<span class="nc-tower-chip" :data-age="row.stale ? 'stale' : 'fresh'">{{ row.ageText }}</span>
				</div>
				<p v-if="row.holdUntil" class="nc-tower-freehealth__line">hold until {{ row.holdUntil }}</p>
				<p v-if="row.briefCap" class="nc-tower-freehealth__line">{{ row.briefCap }}</p>
				<p v-if="row.skip" class="nc-tower-freehealth__line">{{ row.skip }}</p>
			</article>
		</div>
	</Section>
</template>

<script>
import Section from '../Section.vue'
import { freeHealthPanel } from '../../services/workFreeHealth.js'

/**
 * Per-lane free-lane health (TFS-3). Read-only display of plan section 3.1:
 * one row per lane with its reading age ("no reading" when the collector did
 * not report one, "stale" past 10 minutes), the hold-until, the brief cap,
 * and the switch skip with its reason. Reason strings are interpolated as
 * text nodes, never HTML — a reason containing markup shows as text.
 * No button: the panel never polls or sends a command; the page refreshes
 * the board it is handed.
 */
export default {
	name: 'FreeHealthPanel',
	components: { Section },
	props: {
		board: {
			type: Object,
			default: null,
		},
	},
	computed: {
		/**
		 * @return {object} whole-panel view-model
		 */
		panel() {
			return freeHealthPanel(this.board)
		},
		/**
		 * @return {string} section summary line
		 */
		summary() {
			return this.panel.laneCount === 1
				? '1 lane'
				: `${this.panel.laneCount} lanes`
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-freehealth__empty {
	margin: 0;
	color: var(--color-text-maxcontrast);
}

.nc-tower-freehealth__lane {
	padding: 6px 0;
	border-top: 1px solid var(--color-border);
}

.nc-tower-freehealth__head {
	display: flex;
	align-items: baseline;
	gap: 8px;
	flex-wrap: wrap;
}

.nc-tower-freehealth__id {
	font-weight: 600;
}

.nc-tower-freehealth__line {
	margin: 2px 0 0;
	font-size: 0.9em;
	overflow-wrap: anywhere;
}
</style>
