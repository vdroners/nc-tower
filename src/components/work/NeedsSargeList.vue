<template>
	<section class="nc-tower-needs-sarge-list" aria-label="Needs you">
		<h3>Needs you</h3>
		<p v-if="rows === null" class="nc-tower-muted">no reading</p>
		<p v-else-if="!rows.length" class="nc-tower-muted">Nothing is waiting on you.</p>
		<ul v-else>
			<li v-for="row in rows" :key="row.id || row.question">
				<span v-if="row.item" class="nc-tower-muted">{{ row.item }}</span>
				<span>{{ row.question }}</span>
				<span v-if="row.askedAt" class="nc-tower-muted">{{ row.askedAt }}</span>
			</li>
		</ul>
	</section>
</template>

<script>
export default {
	name: 'NeedsSargeList',
	props: {
		rows: {
			type: Array,
			default: null,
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
