import { h, type FunctionalComponent } from 'vue'

// One set for the remote view: 20-unit grid, one thin round stroke. Element Plus mixes outlines with solid shapes.
const icon = (d: string, solid = false): FunctionalComponent => () => h('svg', {
  viewBox: '0 0 20 20', fill: solid ? 'currentColor' : 'none', stroke: solid ? undefined : 'currentColor',
  'stroke-width': 1.35, 'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'aria-hidden': 'true',
}, h('path', { d }))
const frame = 'M5.8 3.5h8.4a2.3 2.3 0 0 1 2.3 2.3v8.4a2.3 2.3 0 0 1-2.3 2.3H5.8a2.3 2.3 0 0 1-2.3-2.3V5.8a2.3 2.3 0 0 1 2.3-2.3z'

export const Compose = icon('M9.6 3.8H6a2.2 2.2 0 0 0-2.2 2.2v8A2.2 2.2 0 0 0 6 16.2h8a2.2 2.2 0 0 0 2.2-2.2v-3.6M14.6 3.4a1.42 1.42 0 0 1 2 2L10.7 11.3l-2.7.7.7-2.7z')
export const Search = icon('M9 3.6a5.4 5.4 0 1 0 0 10.8A5.4 5.4 0 0 0 9 3.6zM13 13l3.4 3.4')
export const Sort = icon('M3.5 6h13M6 10h8M8.5 14h3')
export const Sidebar = icon(frame + 'M7.8 3.7v12.6')
export const Files = icon(frame + 'M12.2 3.7v12.6')
export const Expand = icon('M11.8 4.2h4v4M15.8 4.2l-4.6 4.6M8.2 15.8h-4v-4M4.2 15.8l4.6-4.6')
export const Shrink = icon('M15.8 8.8h-4.6V4.2M11.2 8.8l4.6-4.6M4.2 11.2h4.6v4.6M8.8 11.2l-4.6 4.6')
export const Folder = icon('M3.2 6A1.7 1.7 0 0 1 4.9 4.3h2.6c.5 0 .9.2 1.2.5l1.1 1.3h5.3a1.7 1.7 0 0 1 1.7 1.7v6.2a1.7 1.7 0 0 1-1.7 1.7H4.9A1.7 1.7 0 0 1 3.2 14zM3.2 8.7h13.6')
export const FolderOpen = icon('M3.2 14V6a1.7 1.7 0 0 1 1.7-1.7h2.6c.5 0 .9.2 1.2.5l1.1 1.3h4.3a1.7 1.7 0 0 1 1.7 1.7v.9M3.2 14l1.5-4.2a1.7 1.7 0 0 1 1.6-1.1h9.9c.9 0 1.5.9 1.2 1.7l-1.5 4.2a1.7 1.7 0 0 1-1.6 1.1H4.9A1.7 1.7 0 0 1 3.2 14z')
export const Chat = icon('M10 3.7a6.3 6.3 0 1 1-2.9 11.9l-3.1.7.7-3A6.3 6.3 0 0 1 10 3.7z')
export const Pin = icon('M7.3 3.5h5.4M8.2 3.5v4.7L6 11.3h8l-2.2-3.1V3.5M10 11.3v5.2')
export const Computer = icon('M4.8 4h10.4a1.5 1.5 0 0 1 1.5 1.5v6.2a1.5 1.5 0 0 1-1.5 1.5H4.8a1.5 1.5 0 0 1-1.5-1.5V5.5A1.5 1.5 0 0 1 4.8 4zM7.3 16.3h5.4M10 13.2v3.1')
export const Plus = icon('M10 4.2v11.6M4.2 10h11.6')
export const Close = icon('M5.6 5.6l8.8 8.8M14.4 5.6l-8.8 8.8')
export const Refresh = icon('M16.2 9.2A6.3 6.3 0 0 0 4.9 6.3L3.7 7.7M3.7 4.2v3.5h3.5M3.8 10.8a6.3 6.3 0 0 0 11.3 2.9l1.2-1.4M16.3 15.8v-3.5h-3.5')
export const Copy = icon('M8.8 7.3h5.9a1.5 1.5 0 0 1 1.5 1.5v5.9a1.5 1.5 0 0 1-1.5 1.5H8.8a1.5 1.5 0 0 1-1.5-1.5V8.8a1.5 1.5 0 0 1 1.5-1.5zM12.7 7.3v-2a1.5 1.5 0 0 0-1.5-1.5H5.3a1.5 1.5 0 0 0-1.5 1.5v5.9a1.5 1.5 0 0 0 1.5 1.5h2')
export const Quote = icon('M5.3 4.2h9.4a1.7 1.7 0 0 1 1.7 1.7v6.2a1.7 1.7 0 0 1-1.7 1.7h-4.2L7 16.5v-2.7H5.3a1.7 1.7 0 0 1-1.7-1.7V5.9a1.7 1.7 0 0 1 1.7-1.7zM7 7.7h6M7 10.3h3.7')
export const Up = icon('M10 16V4.5M5.2 9.2L10 4.4l4.8 4.8')
export const Down = icon('M10 4v11.5M5.2 10.8l4.8 4.8 4.8-4.8')
export const Back = icon('M12.3 4.5L6.8 10l5.5 5.5')
export const Check = icon('M4.8 10.6l3.4 3.4 7-7.6')
export const Download = icon('M10 3.8v8.7M6.3 9l3.7 3.7L13.7 9M4 16.2h12')
export const ChevronDown = icon('M6 8l4 4 4-4')
export const ChevronRight = icon('M8 6l4 4-4 4')
export const More = icon('M5 8.7a1.3 1.3 0 1 0 0 2.6 1.3 1.3 0 0 0 0-2.6zM10 8.7a1.3 1.3 0 1 0 0 2.6 1.3 1.3 0 0 0 0-2.6zM15 8.7a1.3 1.3 0 1 0 0 2.6 1.3 1.3 0 0 0 0-2.6z', true)
export const Stop = icon('M7.2 5.7h5.6a1.5 1.5 0 0 1 1.5 1.5v5.6a1.5 1.5 0 0 1-1.5 1.5H7.2a1.5 1.5 0 0 1-1.5-1.5V7.2a1.5 1.5 0 0 1 1.5-1.5z', true)
