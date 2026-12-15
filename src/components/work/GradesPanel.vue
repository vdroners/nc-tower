<template>
	<Section
		id="work-lane-grades"
		title="Lane grades"
		:summary="model.summary"
		:severity="model.severity"
		:default-open="model.defaultOpen"
		@refresh="$emit('refresh')">
		<p v-if="!model.reported" class="nc-tower-muted" data-grades-empty>{{ model.emptyText }}</p>
		<div v-else class="nc-tower-work-list" data-grades>
			<article v-for="row in model.rows" :key="row.id" class="nc-tower-work-lane" :data-grade-lane="row.id">
				<div class="nc-tower-work-lane__head">
					<span class="nc-tower-work-lane__id">{{ row.id }}</span>
					<span v-if="row.model" class="nc-tower-muted">{{ row.model }}</span>
					<span v-if="row.provider" class="nc-tower-muted">{{ row.provider }}</span>
					<span v-if="row.grade" class="nc-tower-chip" :class="row.gradeClass" :data-grade="row.grade">{{ row.grade }}</span>
					<span v-if="row.probation" class="nc-tower-chip nc-tower-chip--warn" data-probation="true">probation</span>
					<span v-if="row.disabled" class="nc-tower-chip nc-tower-chip--warn" data-disabled="true">disabled</span>
				</div>
				<p v-if="row.successText" class="nc-tower-muted nc-tower-work-lane__counts">{{ row.successText }}</p>
				<p v-if="row.verdictText && row.verdictText !== '—'" class="nc-tower-muted nc-tower-work-lane__counts">verdicts {{ row.verdictText }}</p>
				<p v-if="row.attempts != null" class="nc-tower-muted nc-tower-work-lane__counts">{{ row.built == null ? row.attempts : row.built }}/{{ row.attempts }} built</p>
				<p v-if="row.lastError" class="nc-tower-muted nc-tower-work-lane__counts">last error: {{ row.lastError }}</p>
				<p v-if="row.disabledReason" class="nc-tower-muted nc-tower-work-lane__counts">disabled: {{ row.disabledReason }}</p>
			</article>
		</div>
	</Section>
</template>

<script>
import Section from '../Section.vue'

export default {
	name: 'GradesPanel',
	components: { Section },
	props: {
		model: {
			type: Object,
			required: true,
		},
	},
}
</script>
