<template>
	<section class="nc-tower-dispatch-board" data-tab-panel="pipeline" aria-label="Pipeline">
		<h2 class="nc-tower-dispatch-board__heading">Pipeline</h2>
		<p v-if="!model.hasReading" class="nc-tower-dispatch-board__snapshot" data-testid="dispatch-no-reading">no reading</p>
		<p v-else class="nc-tower-dispatch-board__snapshot" :data-stale="model.stale ? 'true' : 'false'">
			<template v-if="model.stale">snapshot stale — {{ model.ageText }}</template><template v-else>snapshot {{ model.ageText }}</template><span v-if="model.truncated" class="nc-tower-muted"> · truncated</span>
		</p>
		<div class="nc-tower-dispatch-board__lists">
			<NeedsSargeList :rows="needsRows" :now-ms="nowMs" />
			<LandedList :rows="landedRows" />
			<AlertsList :rows="alertRows" :now-ms="nowMs" />
		</div>
		<div class="nc-tower-dispatch-board__columns">
			<section v-for="column in model.columns"
				:key="column.id"
				class="nc-tower-dispatch-board__column"
				:data-column="column.id"
				:aria-label="column.label">
				<h3 class="nc-tower-dispatch-board__column-title">{{ column.label }} <span class="nc-tower-muted">({{ column.cards.length }})</span></h3>
				<SliceCard v-for="card in column.cards" :key="card.id" :card="card" />
				<p v-if="!column.cards.length" class="nc-tower-muted nc-tower-dispatch-board__empty">none</p>
			</section>
		</div>
	</section>
</template>

<script>
import { dispatchBoard } from '../../services/dispatchBoard.js'
import { needsSargeRows } from '../../services/workboard.js'
import SliceCard from './SliceCard.vue'
import NeedsSargeList from './NeedsSargeList.vue'
import LandedList from './LandedList.vue'
import AlertsList from './AlertsList.vue'

/**
 * Detail view, Pipeline tab (TFS-16): the seven dispatcher columns
 * (queued … held) filled from the board.dispatch snapshot. Shows the
 * snapshot age (stale after 10 minutes) and "no reading" when no
 * snapshot arrived. Read-only; no action button is rendered here.
 */
export default {
	name: 'DispatchBoard',
	components: { SliceCard, NeedsSargeList, LandedList, AlertsList },
	props: {
		board: {
			type: Object,
			default: null,
		},
		/** Injectable clock (epoch ms) so tests can pin the snapshot age. */
		nowMs: {
			type: Number,
			default: null,
		},
	},
	computed: {
		model() {
			return dispatchBoard(this.board, this.nowMs)
		},
		/** needs_sarge as sent, or null when the board did not carry a list (no reading, not "empty"). */
		askList() {
			let src = this.board && typeof this.board === 'object' ? this.board : null
			if (src && !Array.isArray(src.needs_sarge) && src.data && typeof src.data === 'object') {
				src = src.data
			}
			return src && Array.isArray(src.needs_sarge) ? needsSargeRows(src.needs_sarge) : null
		},
		needsRows() {
			return this.askList === null ? null : this.askList.filter((row) => row.alert === undefined)
		},
		alertRows() {
			return this.askList === null ? null : this.askList.filter((row) => row.alert !== undefined)
		},
		landedRows() {
			if (!this.model.hasReading) {
				return null
			}
			const landed = this.model.columns.find((column) => column.id === 'landed')
			return landed ? landed.cards.map((card) => ({ id: card.id, title: card.id, branch: card.branch, stageLabel: card.statusLabel })) : []
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-dispatch-board {
	margin: 0 0 16px;
	padding: 16px;
	border: 1px solid var(--color-border);
	border-radius: var(--border-radius-large, var(--border-radius, 4px));
}

.nc-tower-dispatch-board__heading {
	margin: 0 0 4px;
	font-size: 1.05em;
}

.nc-tower-dispatch-board__snapshot {
	margin: 0 0 12px;
	color: var(--color-text-maxcontrast);
}

.nc-tower-dispatch-board__lists {
	display: flex;
	flex-wrap: wrap;
	gap: 16px;
	margin: 0 0 12px;
}

.nc-tower-dispatch-board__lists > section {
	flex: 1 1 220px;
}

.nc-tower-dispatch-board__columns {
	display: flex;
	gap: 12px;
	overflow-x: auto;
	align-items: flex-start;
}

.nc-tower-dispatch-board__column {
	flex: 1 0 170px;
	max-width: 280px;
	min-width: 170px;
}

.nc-tower-dispatch-board__column-title {
	margin: 0 0 8px;
	font-size: 0.95em;
}
</style>
