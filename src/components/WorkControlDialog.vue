<template>
	<div v-if="open" class="nc-tower-work-dialog" role="dialog" aria-modal="true" :aria-label="title">
		<div class="nc-tower-work-dialog__panel">
			<h2 class="nc-tower-work-dialog__title">{{ title }}</h2>
			<p v-if="message" class="nc-tower-work-dialog__message">{{ message }}</p>

			<template v-if="kind === 'stop'">
				<p class="nc-tower-work-dialog__job">{{ jobTitle }}</p>
				<p class="nc-tower-work-dialog__builder">{{ builder }}</p>
				<p class="nc-tower-work-dialog__elapsed">{{ elapsed }}</p>
				<p class="nc-tower-work-dialog__progress">Verified progress: {{ progress }}</p>
				<p class="nc-tower-work-dialog__warn">uncommitted work may be lost</p>
				<label class="nc-tower-work-dialog__label">
					Reason
					<textarea class="nc-tower-work-reason"
						:value="reason"
						rows="3"
						@input="setField('reason', $event.target.value)" />
				</label>
			</template>

			<template v-else-if="kind === 'grade'">
				<label class="nc-tower-work-dialog__label">
					Grade
					<select class="nc-tower-work-grade"
						:value="grade"
						@change="setField('grade', $event.target.value)">
						<option value="">Choose</option>
						<option v-for="letter in grades" :key="letter" :value="letter">{{ letter }}</option>
					</select>
				</label>
				<label class="nc-tower-work-dialog__label">
					Note
					<textarea class="nc-tower-work-note"
						:value="note"
						rows="2"
						@input="setField('note', $event.target.value)" />
				</label>
			</template>

			<template v-else-if="kind === 'requeue' || kind === 'move'">
				<p v-if="kind === 'requeue'" class="nc-tower-work-dialog__held">held until Alfred writes the prompt</p>
				<label class="nc-tower-work-dialog__label">
					Builder
					<select class="nc-tower-work-builder-select"
						:value="builderId"
						@change="setField('builderId', $event.target.value)">
						<option v-for="option in builders"
							:key="option.id"
							:value="option.id"
							:disabled="option.disabled">{{ option.label }}</option>
					</select>
				</label>
				<p v-if="kind === 'move'" class="nc-tower-work-dialog__usage">Usage: {{ usageText }}</p>
			</template>

			<template v-else-if="kind === 'answer'">
				<label class="nc-tower-work-dialog__label">
					Answer
					<textarea class="nc-tower-work-answer"
						:value="answer"
						rows="3"
						@input="setField('answer', $event.target.value)" />
				</label>
				<p class="nc-tower-work-answer-preview">{{ answer }}</p>
			</template>

			<template v-else-if="kind === 'deploy'">
				<p>The server refuses if anything is armed or airborne.</p>
				<p>Alfred still runs the deploy.</p>
				<label class="nc-tower-work-dialog__label">
					Type {{ phrase }} to confirm
					<input class="nc-tower-work-deploy"
						type="text"
						:value="typed"
						@input="setField('typed', $event.target.value)" />
				</label>
			</template>

			<template v-else-if="kind === 'reorder'">
				<p class="nc-tower-work-dialog__old">Old: {{ oldText }}</p>
				<p class="nc-tower-work-dialog__new">New: {{ newText }}</p>
				<p v-for="line in lines" :key="line" class="nc-tower-work-order-line">{{ line }}</p>
			</template>

			<p v-if="error" class="nc-tower-work-dialog__error">{{ error }}</p>

			<div class="nc-tower-work-dialog__actions">
				<button type="button" class="nc-tower-work-cancel" :disabled="pending" @click="$emit('cancel')">Cancel</button>
				<button v-if="kind === 'stop' && phone"
					type="button"
					class="nc-tower-work-hold"
					:disabled="!allowed || pending"
					@pointerdown="startHold"
					@pointerup="endHold"
					@pointerleave="endHold"
					@pointercancel="endHold"
					@click.prevent>
					Hold to confirm
				</button>
				<button v-else
					type="button"
					class="nc-tower-work-confirm"
					:disabled="!allowed || pending"
					@click="submit">
					{{ confirmLabel }}
				</button>
			</div>
		</div>
	</div>
</template>

<script>
import { GRADE_SCALE, HOLD_MS } from '../services/workboardCommands.js'

/**
 * Confirm dialog for one work-board command.
 *
 * The parent owns the draft and keys this component by the item id, so a
 * draft cannot follow the operator onto another row (trap 8). Stop on a
 * phone uses a pointer timer: letting go early cancels, and a click does
 * not send.
 */
export default {
	name: 'WorkControlDialog',
	inheritAttrs: false,
	props: {
		open: { type: Boolean, default: false },
		kind: { type: String, default: '' },
		phone: { type: Boolean, default: false },
		title: { type: String, default: 'Confirm' },
		message: { type: String, default: '' },
		error: { type: String, default: '' },
		pending: { type: Boolean, default: false },
		confirmLabel: { type: String, default: 'Confirm' },
		jobTitle: { type: String, default: '' },
		builder: { type: String, default: '' },
		elapsed: { type: String, default: '' },
		progress: { type: String, default: '' },
		reason: { type: String, default: '' },
		grade: { type: String, default: '' },
		note: { type: String, default: '' },
		grades: { type: Array, default: () => GRADE_SCALE.slice() },
		builderId: { type: String, default: '' },
		builders: { type: Array, default: () => [] },
		usageText: { type: String, default: '' },
		answer: { type: String, default: '' },
		phrase: { type: String, default: '' },
		typed: { type: String, default: '' },
		lines: { type: Array, default: () => [] },
		oldText: { type: String, default: '' },
		newText: { type: String, default: '' },
	},
	data() {
		return { holdTimer: null }
	},
	computed: {
		allowed() {
			if (this.kind === 'stop') {
				return this.reason.trim() !== ''
			}
			if (this.kind === 'grade') {
				return this.grades.includes(this.grade)
			}
			if (this.kind === 'answer') {
				return this.answer.trim() !== ''
			}
			if (this.kind === 'deploy') {
				return this.typed === this.phrase && this.phrase !== ''
			}
			if (this.kind === 'move' || this.kind === 'requeue') {
				const option = this.builders.find((row) => row.id === this.builderId)
				return Boolean(option) && option.disabled !== true
			}
			return true
		},
	},
	watch: {
		reason(value) {
			if (this.kind === 'stop' && String(value || '').trim() === '') {
				this.endHold()
			}
		},
		open(value) {
			if (!value) {
				this.endHold()
			}
		},
	},
	beforeDestroy() {
		this.endHold()
	},
	methods: {
		/**
		 * @param {string} field
		 * @param {string} value
		 */
		setField(field, value) {
			this.$emit('field', { field, value })
		},
		submit() {
			if (!this.allowed || this.pending) {
				return
			}
			this.$emit('confirm')
		},
		/**
		 * @param {PointerEvent} event
		 */
		startHold(event) {
			if (!this.allowed || this.pending || this.holdTimer) {
				return
			}
			if (event && event.button != null && event.button !== 0) {
				return
			}
			this.holdTimer = setTimeout(() => {
				this.holdTimer = null
				if (this.allowed && !this.pending) {
					this.$emit('confirm')
				}
			}, HOLD_MS)
		},
		endHold() {
			if (this.holdTimer) {
				clearTimeout(this.holdTimer)
				this.holdTimer = null
			}
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-dialog {
	position: fixed;
	inset: 0;
	z-index: 5000;
	display: flex;
	align-items: center;
	justify-content: center;
	padding: 16px;
	background: rgba(0, 0, 0, 0.45);

	&__panel {
		width: min(100%, 440px);
		max-height: 90vh;
		overflow: auto;
		padding: 16px;
		border-radius: var(--border-radius-large, 8px);
		background: var(--color-main-background);
		color: var(--color-main-text);
	}

	&__title {
		margin: 0 0 8px;
		font-size: 1.1em;
	}

	&__message,
	&__warn,
	&__usage,
	&__error,
	&__held {
		margin: 6px 0;
		overflow-wrap: anywhere;
	}

	&__warn,
	&__error {
		color: var(--color-error);
	}

	&__label {
		display: flex;
		flex-direction: column;
		gap: 4px;
		margin: 8px 0;
	}

	&__actions {
		display: flex;
		justify-content: flex-end;
		gap: 8px;
		margin-top: 12px;
	}
}

.nc-tower-work-reason,
.nc-tower-work-note,
.nc-tower-work-answer,
.nc-tower-work-grade,
.nc-tower-work-builder-select,
.nc-tower-work-deploy,
.nc-tower-work-confirm,
.nc-tower-work-cancel,
.nc-tower-work-hold {
	min-height: 44px;
	font: inherit;
}

.nc-tower-work-answer-preview {
	margin: 6px 0;
	overflow-wrap: anywhere;
	white-space: pre-wrap;
}
</style>
