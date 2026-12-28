import { createApp } from 'vue'
import App from './App.vue'
import { markHeads } from './heads'
import { opened } from './opened'
import { newRouter } from './router'
import './colours.css'
import './style.css'

markHeads()
void opened(createApp(App), newRouter())
