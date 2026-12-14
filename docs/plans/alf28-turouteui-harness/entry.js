import Vue from 'vue'
import App from '../../../src/App.vue'
// Real app shell (global styles) with the real Work view; data comes from mock-axios.js.
new Vue({ render: (h) => h(App, { props: { page: 'work' } }) }).$mount('#app')
