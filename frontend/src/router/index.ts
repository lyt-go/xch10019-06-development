import { createRouter, createWebHistory } from 'vue-router'

import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'
import SampleSubmissionView from '@/views/SampleSubmissionView.vue'
import DataAnalysisView from '@/views/DataAnalysisView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/sample_submission', name: 'sample-submission', component: SampleSubmissionView },
    { path: '/data_analysis', name: 'data-analysis', component: DataAnalysisView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
