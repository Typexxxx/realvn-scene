// The page gets window.vn and nothing else.
const { contextBridge, ipcRenderer } = require('electron')

const calls = ['library', 'importFile', 'importBytes', 'start', 'setStory', 'load', 'removeSave', 'settings', 'setSettings', 'quit',
  'play', 'turn', 'stop', 'act', 'saveAs', 'rewind', 'leave', 'removeStory',
  'rewindTo', 'peek', 'savePicture', 'stopPlan', 'gameSettings', 'gamePresets',
  'say', 'hush', 'voices', 'setVoice']

contextBridge.exposeInMainWorld('vn', {
  ...Object.fromEntries(calls.map(name => [name, (...args) => ipcRenderer.invoke('vn', name, args)])),
  on(name, fn) {
    if (!['library', 'planning', 'beat', 'art', 'play'].includes(name)) return () => {}
    const heard = (event, value) => fn(value)
    ipcRenderer.on(`vn:${name}`, heard)
    return () => ipcRenderer.removeListener(`vn:${name}`, heard)
  }
})
