<template>
	<Section v-if="freePanel.show"
		id="work-free-lanes"
		title="Free lanes"
		:summary="freePanel.summary"
		:severity="freePanel.severity"
		:default-open="freePanel.defaultOpen"
		@refresh="$emit('refresh')">
		<p class="nc-tower-work-free-summary">
			<span>{{ freePanel.freeLine }}</span>
			<span class="nc-tower-chip">{{ freePanel.orText }}</span>
			<span v-if="freePanel.cooldownLabel" class="nc-tower-chip nc-tower-chip--warn">{{ freePanel.cooldownLabel }}</span>
		</p>
		<div class="nc-tower-work-list">
			<article v-for="lane in freePanel.lanes" :key="lane.key" class="nc-tower-work-lane">
				<div class="nc-tower-work-lane__head">
					<span class="nc-tower-work-lane__id">{{ lane.id }}</span>
					<span v-if="lane.model" class="nc-tower-muted">{{ lane.model }}</span>
					<span class="nc-tower-chip" :data-badge="lane.badge">{{ lane.badge }}</span>
					<span v-if="lane.status" class="nc-tower-chip" :class="lane.statusClass" :data-status="lane.status">{{ lane.status }}</span>
					<span v-if="lane.job" class="nc-tower-work-lane__job">{{ lane.job }}</span>
				</div>
				<p v-if="lane.counts" class="nc-tower-muted nc-tower-work-lane__counts">{{ lane.counts }}</p>
			</article>
		</div>
		<p v-if="freePanel.catalog" class="nc-tower-work-catalog">catalog: +{{ freePanel.catalog.newCount }} new, <span class="nc-tower-warn">{{ freePanel.catalog.deadCount }} dead</span>, <span class="nc-tower-muted">{{ freePanel.catalog.disabledCount }} disabled</span>, {{ freePanel.catalog.proposedCount }} proposed<span v-if="freePanel.catalog.age"> · age {{ freePanel.catalog.age }}</span></p>
		<div v-if="freePanel.escalations.length">
			<h4 class="nc-tower-work-detail__title">Escalations</h4>
			<ul class="nc-tower-work-free-list">
				<li v-for="(row, index) in freePanel.escalations" :key="'esc-' + index">{{ row.id }} · {{ row.state }}</li>
			</ul>
		</div>
		<div v-if="freePanel.holds.length">
			<h4 class="nc-tower-work-detail__title">Holds</h4>
			<ul class="nc-tower-work-free-list">
				<li v-for="(row, index) in freePanel.holds" :key="'hold-' + index">{{ row.id }} · {{ row.state }}</li>
			</ul>
		</div>
		<p v-if="freePanel.digest" class="nc-tower-muted nc-tower-work-digest">{{ freePanel.digest }}</p>
	</Section>
</template>

<script>
import Section from '../Section.vue'

export default {
	name: 'FreeLanesPanel',
	components: { Section },
	props: {
		freePanel: {
			type: Object,
			required: true,
		},
	},
}
</script>
