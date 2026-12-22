<template>
	<section class="nc-tower-dispatch-board" data-tab-panel="pipeline" aria-label="Pipeline">
		<h2 class="nc-tower-dispatch-board__heading">Pipeline</h2>
		<p v-if="!model.hasReading" class="nc-tower-dispatch-board__snapshot" data-testid="dispatch-no-reading">no reading</p>
		<p v-else class="nc-tower-dispatch-board__snapshot" :data-stale="model.stale ? 'true' : 'false'">
			<template v-if="model.stale">snapshot stale — {{ model.ageText }}</template><template v-else>snapshot {{ model.ageText }}</template><span v-if="model.truncated" class="nc-tower-muted"> · truncated</span>
		</p>
		<section v-if="model.hasReading && model.problems.reported && (model.problems.open || model.problems.olderCount)"
			class="nc-tower-dispatch-board__problems"
			data-testid="dispatch-problems"
			aria-label="Problems">
			<h3 class="nc-tower-dispatch-board__column-title">Problems <span class="nc-tower-muted">({{ model.problems.open }} open)</span></h3>
			<section v-for="group in model.problems.groups"
				:key="group.cause"
				class="nc-tower-dispatch-board__problem-group"
				:data-cause="group.cause">
				<h4 class="nc-tower-dispatch-board__group-title">{{ group.cause }} <span class="nc-tower-muted">({{ group.count }})</span></h4>
				<div v-for="card in group.cards" :key="card.id">
					<SliceCard :card="card" />
					<p v-if="card.alertText" class="nc-tower-dispatch-board__alert">alert: {{ card.alertText }}</p>
				</div>
			</section>
			<button v-if="model.problems.olderCount"
				type="button"
				class="nc-tower-dispatch-board__older-toggle"
				data-testid="dispatch-older-toggle"
				:aria-expanded="showOlder ? 'true' : 'false'"
				@click="showOlder = !showOlder">
				{{ showOlder ? 'Hide' : 'Show' }} {{ model.problems.olderCount }} older / superseded
			</button>
			<div v-if="showOlder" class="nc-tower-dispatch-board__older" data-testid="dispatch-older">
				<div v-for="card in model.problems.older" :key="card.id">
					<SliceCard :card="card" />
					<p v-if="card.alertText" class="nc-tower-dispatch-board__alert">alert: {{ card.alertText }}</p>
				</div>
			</div>
		</section>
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
import SliceCard from './SliceCard.vue'

/**
 * Detail view, Pipeline tab (TFS-16): the seven dispatcher columns
 * (queued … held) filled from the board.dispatch snapshot. Shows the
 * snapshot age (stale after 10 minutes) and "no reading" when no
 * snapshot arrived. Read-only; no action button is rendered here.
 */
export default {
	name: 'DispatchBoard',
	components: { SliceCard },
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
	data() {
		return { showOlder: false }
	},
	computed: {
		model() {
			return dispatchBoard(this.board, this.nowMs)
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

.nc-tower-dispatch-board__columns {
	display: flex;
	gap: 12px;
	overflow-x: auto;
	align-items: flex-start;
}

.nc-tower-dispatch-board__problems {
	margin: 0 0 16px;
}

.nc-tower-dispatch-board__group-title {
	margin: 8px 0 4px;
	font-size: 0.9em;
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
