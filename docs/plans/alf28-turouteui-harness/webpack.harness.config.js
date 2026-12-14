const path = require('path')
const { merge } = require('webpack-merge')
const base = require('@nextcloud/webpack-vue-config')
const config = merge(base, {
	devtool: false,
	output: { path: process.env.HARNESS_OUT, filename: 'harness.js', clean: true },
	resolve: { alias: { '@nextcloud/axios$': path.resolve(__dirname, 'mock-axios.js') } },
})
config.entry = { harness: path.resolve(__dirname, 'entry.js') }
module.exports = config
