const path = require('path')
const { defineConfig } = require('vitest/config')
const { parse, compileTemplate, rewriteDefault } = require('vue/compiler-sfc')
const sass = require('sass')

// The SFC block parser (parseComponent) does not pass HTML unary-tag maps
// into its HTML parser, so a void <img> inside a template is reported as
// "has no matching end tag". The template compiler itself knows those tags.
// vue-loader ignores the warning; this test plugin must too.
const VOID_HTML = new Set([
	'area', 'base', 'br', 'col', 'embed', 'frame', 'hr', 'img', 'input',
	'isindex', 'keygen', 'link', 'meta', 'param', 'source', 'track', 'wbr',
])

/**
 * @param {Array<string|object>} errors SFC parse errors
 * @return {string[]} messages that are real failures
 */
function fatalSfcErrors(errors) {
	const fatal = []
	for (const error of errors || []) {
		const msg = typeof error === 'string' ? error : (error && error.msg) || String(error)
		const match = msg.match(/^tag <([^>]+)> has no matching end tag\.$/)
		if (match && VOID_HTML.has(match[1].toLowerCase())) {
			continue
		}
		fatal.push(msg)
	}
	return fatal
}

/**
 * Vue 2.7 SFC transform for vitest.
 *
 * The worktree must not npm-install (node_modules is the live checkout).
 * Vue 2.7's own compiler is already there, so mount tests can import .vue
 * files without adding @vitejs/plugin-vue2. Production builds still go
 * through webpack and vue-loader; this plugin is the test runner only.
 */
function vue2Sfc() {
	return {
		name: 'nc-tower-vue2-sfc',
		transform(source, id) {
			const filename = id.split('?')[0]
			if (!filename.endsWith('.vue') || id.includes('?')) {
				return null
			}
			const descriptor = parse({ source, filename, sourceMap: false })
			const fatal = fatalSfcErrors(descriptor.errors)
			if (fatal.length) {
				this.error(fatal.join('\n'))
			}
			const script = descriptor.script && descriptor.script.content
				? rewriteDefault(descriptor.script.content, '__script')
				: 'const __script = {}'
			let renderBlock = 'var render = function () { return null }\nvar staticRenderFns = []\n'
			if (descriptor.template) {
				const compiled = compileTemplate({
					source: descriptor.template.content,
					filename,
					prettify: false,
					compilerOptions: { whitespace: 'condense' },
				})
				if (compiled.errors && compiled.errors.length) {
					const text = compiled.errors.map((error) => (error && error.msg) || String(error)).join('\n')
					this.error(text)
				}
				renderBlock = compiled.code
			}
			const css = compileStyles(descriptor)
			const styleInject = css
				? `if (typeof document !== 'undefined') {\n`
					+ `  var styleId = ${JSON.stringify('nc-tower-sfc-' + filename)}\n`
					+ `  var styleEl = document.getElementById(styleId)\n`
					+ `  if (!styleEl) {\n`
					+ `    styleEl = document.createElement('style')\n`
					+ `    styleEl.id = styleId\n`
					+ `    document.head.appendChild(styleEl)\n`
					+ `  }\n`
					+ `  styleEl.textContent = ${JSON.stringify(css)}\n`
					+ `}\n`
				: ''
			const code = `${script}\n${renderBlock}\n__script.render = render\n__script.staticRenderFns = staticRenderFns\n${styleInject}export default __script\n`
			return { code, map: null }
		},
	}
}

/**
 * @param {object} descriptor SFC descriptor
 * @return {string} plain CSS, empty when the component has no styles
 */
function compileStyles(descriptor) {
	const chunks = []
	for (const style of descriptor.styles || []) {
		const content = style.content || ''
		if (!content.trim()) {
			continue
		}
		if (style.lang === 'scss' || style.lang === 'sass') {
			const result = sass.compileString(content, {
				syntax: style.lang === 'sass' ? 'indented' : 'scss',
			})
			chunks.push(String(result.css))
		} else {
			chunks.push(content)
		}
	}
	return chunks.join('\n')
}

// Mirrors nc-print's setup so the estate has one test story: happy-dom for
// every spec, specs under src/__tests__/, `npm run test` to run them.
module.exports = defineConfig({
	plugins: [vue2Sfc()],
	test: {
		environment: 'happy-dom',
		include: ['src/__tests__/**/*.spec.js'],
		clearMocks: true,
		// @nextcloud/vue ships ESM that imports .css. Node cannot load that
		// while the package stays external, so Vite has to transform it.
		server: {
			deps: {
				inline: [/@nextcloud\//],
			},
		},
	},
	resolve: {
		alias: {
			'@': path.resolve(__dirname, 'src'),
		},
	},
})
