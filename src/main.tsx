import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import './index.css'
import { getCurrentWindow } from '@tauri-apps/api/window'
import App from './App.tsx'
import { OrbWindow } from './components/OrbWindow.tsx'
import { isTauri } from './lib/types.ts'

const isOrb = isTauri() ? getCurrentWindow().label === 'orb' : location.hash === '#orb'
if (isOrb) document.documentElement.dataset.orb = ''

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    {isOrb ? <OrbWindow /> : <App />}
  </StrictMode>,
)
