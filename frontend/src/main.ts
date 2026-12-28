import { createApp } from 'vue'
import { createPinia } from 'pinia'
import ElementPlus from 'element-plus'
import zhCn from 'element-plus/es/locale/lang/zh-cn'
import 'dayjs/locale/zh-cn' // Element Plus date pickers: weeks start on Monday
import 'element-plus/dist/index.css'
import './styles/theme.css'
import './layouts/theme'
import { figure } from './styles/figure'
import App from './App.vue'
import { router } from './router'

document.documentElement.style.setProperty('--lab-figure', figure([3, 2])) // the logo's; a module's page sets its own
createApp(App).use(createPinia()).use(router).use(ElementPlus, { locale: zhCn }).mount('#app')
