<template>
	<NcDialog class="nc-tower-work-dialog"
		:open="open"
		:name="title"
		:container="null"
		size="normal"
		dialog-classes="nc-tower-work-dialog"
		content-classes="nc-tower-work-dialog__content"
		@update:open="onDismiss">
		<p v-if="message" class="nc-tower-work-dialog__message">{{ message }}</p>

		<template v-if="kind === 'stop'">
			<p class="nc-tower-work-dialog__job">{{ jobTitle }}</p>
			<p class="nc-tower-work-dialog__builder">{{ builder }}</p>
			<p class="nc-tower-work-dialog__elapsed">{{ elapsed }}</p>
			<p class="nc-tower-work-dialog__progress">Verified progress: {{ progress }}</p>
			<p class="nc-tower-work-dialog__warn">uncommitted work may be lost</p>
			<NcTextField input-class="nc-tower-work-reason"
				:value="reason"
				label="Reason"
				@update:value="setField('reason', $event)" />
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
			<NcTextField input-class="nc-tower-work-note"
				:value="note"
				label="Note"
				@update:value="setField('note', $event)" />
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
			<NcTextField input-class="nc-tower-work-answer"
				:value="answer"
				label="Answer"
				@update:value="setField('answer', $event)" />
			<p class="nc-tower-work-answer-preview">{{ answer }}</p>
		</template>

		<template v-else-if="kind === 'deploy'">
			<p>The server refuses if anything is armed or airborne.</p>
			<p>Alfred still runs the deploy.</p>
			<NcTextField ref="deployField"
				input-class="nc-tower-work-deploy"
				:value="typed"
				:label="`Type ${phrase} to confirm`"
				@update:value="setField('typed', $event)" />
		</template>

		<template v-else-if="kind === 'reorder'">
			<p class="nc-tower-work-dialog__old">Old: {{ oldText }}</p>
			<p class="nc-tower-work-dialog__new">New: {{ newText }}</p>
			<p v-for="line in lines" :key="line" class="nc-tower-work-order-line">{{ line }}</p>
		</template>

		<p v-if="error" class="nc-tower-work-dialog__error">{{ error }}</p>

		<template #actions>
			<NcButton type="tertiary"
				class="nc-tower-work-cancel"
				:disabled="pending"
				@click="$emit('cancel')">
				Cancel
			</NcButton>
			<NcButton v-if="kind === 'stop' && phone"
				type="error"
				class="nc-tower-work-hold"
				:disabled="!allowed || pending"
				@pointerdown="startHold"
				@pointerup="endHold"
				@pointerleave="endHold"
				@pointercancel="endHold"
				@keydown="onHoldKey"
				@keyup="onHoldKeyUp"
				@blur="endHold"
				@click.prevent>
				Hold to confirm
			</NcButton>
			<NcButton v-else
				:type="confirmType"
				class="nc-tower-work-confirm"
				:disabled="!allowed || pending"
				@click="submit">
				{{ confirmLabel }}
			</NcButton>
		</template>
	</NcDialog>
</template>

<script>
import NcButton from '@nextcloud/vue/dist/Components/NcButton.js'
import NcDialog from '@nextcloud/vue/dist/Components/NcDialog.js'
import NcTextField from '@nextcloud/vue/dist/Components/NcTextField.js'
import { GRADE_SCALE, HOLD_MS } from '../services/workboardCommands.js'

/**
 * Confirm dialog for one work-board command.
 *
 * The parent owns the draft and keys this component by the item id, so a
 * draft cannot follow the operator onto another row (trap 8). Stop on a
 * phone uses a hold timer — pointer or keyboard (Enter/Space) — so the
 * confirm is reachable without a pointer: holding the key runs the same
 * timer, releasing early cancels, and a plain click does not send.
 * NcDialog supplies Escape, focus trap, and the themed shell.
 */
export default {
	name: 'WorkControlDialog',
	components: { NcButton, NcDialog, NcTextField },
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
		confirmType() {
			if (this.kind === 'stop' || this.kind === 'deploy') {
				return 'error'
			}
			return 'primary'
		},
	},
	watch: {
		reason(value) {
			if (this.kind === 'stop' && String(value || '').trim() === '') {
				this.endHold()
			}
		},
		open(value) {
			if (value) {
				this.queueFocus()
			} else {
				this.endHold()
			}
		},
		// The hold control is replaced when the layout leaves phone width or
		// the dialog kind changes; the replacement has no release handler, so
		// a live timer would otherwise fire with nothing left to cancel it.
		phone() {
			this.endHold()
		},
		kind() {
			this.endHold()
		},
	},
	mounted() {
		// A key or pointer released outside the page never reaches the button,
		// so window blur and a hidden page both count as letting go.
		this.onWindowBlur = () => this.endHold()
		this.onVisibility = () => {
			if (typeof document !== 'undefined' && document.visibilityState === 'hidden') {
				this.endHold()
			}
		}
		window.addEventListener('blur', this.onWindowBlur)
		document.addEventListener('visibilitychange', this.onVisibility)
		if (this.open) {
			this.queueFocus()
		}
	},
	beforeDestroy() {
		window.removeEventListener('blur', this.onWindowBlur)
		document.removeEventListener('visibilitychange', this.onVisibility)
		this.endHold()
	},
	methods: {
		/**
		 * NcDialog closes on Escape and on the shell close control.
		 * Both report here; the parent still owns the draft.
		 */
		onDismiss() {
			this.endHold()
			this.$emit('cancel')
		},
		/**
		 * Land the caret in the field that gates stop, grade, or deploy.
		 * Other kinds keep the dialog focus trap's own landing spot.
		 */
		queueFocus() {
			this.$nextTick(() => {
				this.$nextTick(() => {
					this.focusPrimary()
				})
			})
		},
		focusPrimary() {
			if (!this.open || this._isDestroyed || !this.$el || !this.$el.querySelector) {
				return
			}
			if (this.kind === 'deploy' && this.$refs.deployField && typeof this.$refs.deployField.focus === 'function') {
				this.$refs.deployField.focus()
				return
			}
			const selector = {
				stop: '.nc-tower-work-reason',
				grade: '.nc-tower-work-grade',
				deploy: '.nc-tower-work-deploy',
			}[this.kind]
			if (!selector) {
				return
			}
			const el = this.$el.querySelector(selector)
			if (el && typeof el.focus === 'function') {
				el.focus()
			}
		},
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
		/**
		 * Keyboard path for the compact stop control: holding Enter or Space
		 * runs the same timer as a pointer hold, so the confirm is reachable
		 * without a pointer. Key repeat must not restart the timer.
		 * @param {KeyboardEvent} event
		 */
		onHoldKey(event) {
			if (!event || event.repeat || (event.key !== 'Enter' && event.key !== ' ' && event.key !== 'Spacebar')) {
				return
			}
			if (event.preventDefault) {
				event.preventDefault()
			}
			this.startHold(null)
		},
		/**
		 * Releasing Enter or Space before the timer fires cancels, exactly
		 * like letting go of a pointer hold early.
		 * @param {KeyboardEvent} event
		 */
		onHoldKeyUp(event) {
			if (!event || (event.key !== 'Enter' && event.key !== ' ' && event.key !== 'Spacebar')) {
				return
			}
			this.endHold()
		},
	},
}
</script>

<style lang="scss" scoped>
.nc-tower-work-dialog.modal-mask {
	background-color: var(--color-box-shadow);
}

.nc-tower-work-dialog {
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
}

.nc-tower-work-grade,
.nc-tower-work-builder-select,
.nc-tower-work-cancel,
.nc-tower-work-confirm,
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
