import { createApp } from 'vue'
import App from './App.vue'
import { opened } from './opened'
import { newRouter } from './router'
import './style.css'

void opened(createApp(App), newRouter())
