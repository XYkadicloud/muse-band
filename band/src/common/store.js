// Local persistence via @system.storage (settings + offline cache).
// Vela storage stores strings only; empty string deletes the key.

import storage from '@system.storage'

export const KEY_SETTINGS = 'muse.settings.v1'
export const KEY_CACHE = 'muse.cache.v1'

export function storageGet(key) {
  return new Promise(function (resolve) {
    try {
      storage.get({
        key: key,
        default: '',
        success: function (data) { resolve(data || '') },
        fail: function () { resolve('') }
      })
    } catch (e) {
      resolve('')
    }
  })
}

export function storageSet(key, value) {
  return new Promise(function (resolve) {
    try {
      if (!value) {
        storage.delete({ key: key, success: function () { resolve(true) }, fail: function () { resolve(false) } })
        return
      }
      storage.set({
        key: key,
        value: String(value),
        success: function () { resolve(true) },
        fail: function () { resolve(false) }
      })
    } catch (e) {
      resolve(false)
    }
  })
}

export function loadSettings() {
  return storageGet(KEY_SETTINGS).then(function (raw) {
    if (!raw) return null
    try {
      var obj = JSON.parse(raw)
      if (obj && typeof obj === 'object') return obj
    } catch (e) {}
    return null
  })
}

export function saveSettings(settings, bookmarks) {
  var payload = {
    theme: settings.theme,
    accent: settings.accent,
    size: settings.size,
    vib: settings.vib,
    avatarSrc: settings.avatarSrc || '',
    bookmarks: bookmarks || {}
  }
  try {
    return storageSet(KEY_SETTINGS, JSON.stringify(payload))
  } catch (e) {
    return Promise.resolve(false)
  }
}

export function loadCache() {
  return storageGet(KEY_CACHE).then(function (raw) {
    if (!raw) return null
    try {
      var obj = JSON.parse(raw)
      if (obj && obj.data && typeof obj.data === 'object') return obj
    } catch (e) {}
    return null
  })
}

export function saveCache(data, codeBlocks, savedAt) {
  try {
    var payload = { savedAt: savedAt || Date.now(), data: data, codeBlocks: codeBlocks || {} }
    return storageSet(KEY_CACHE, JSON.stringify(payload))
  } catch (e) {
    return Promise.resolve(false)
  }
}
