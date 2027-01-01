// Interconnect transport adapter + protocol v1 session wrapper for the band.
// - Uses @system.interconnect (connect.send string frames, onmessage/onopen/onclose/onerror).
// - Degrades safely when no phone peer / no interconnect: keeps demo/cached data visible,
//   queues outgoing app frames in the protocol outbox, diagnostics shows real counts + reason.
// - Never stores message content in diagnostics (only direction/type/id/bytes/latency).

import interconnect from '@system.interconnect'
import { ProtocolSession } from './protocol/session.js'
import { utf8Encode } from './protocol/base64.js'

var ERR_TEXT = {
  version_incompatible: '协议版本不兼容，请更新应用',
  payload_too_large: '内容过大，无法发送',
  timeout: '超时，请重试',
  offline: '未连接',
  rejected: '服务端拒绝',
  stale: '数据已过期，请刷新',
  bad_frame: '通信数据异常',
  checksum_mismatch: '数据校验失败，请重试',
  unsupported: '当前版本不支持',
  bad_chunk: '分片数据异常',
  cancelled: '传输已取消'
}

function pad2(n) {
  return n < 10 ? ('0' + n) : String(n)
}

function clockNow() {
  var d = new Date()
  return pad2(d.getHours()) + ':' + pad2(d.getMinutes()) + ':' + pad2(d.getSeconds())
}

function parseMeta(raw) {
  try {
    var obj = JSON.parse(raw)
    if (obj && typeof obj === 'object') {
      return { type: String(obj.type || '?'), id: String(obj.id || ''), payload: obj.payload || {} }
    }
  } catch (e) {}
  return { type: '?', id: '', payload: {} }
}

function reasonTextOf(reason) {
  if (reason === 'hello_timeout') return '握手超时：手机同步器未运行，或两端包名/签名不一致'
  if (reason === 'heartbeat_timeout') return '心跳超时：链路可能断开'
  if (reason === 'transport_close') return '通道已断开（蓝牙/运动健康/同步服务）'
  if (reason === 'interconnect_unavailable') return 'interconnect 接口不可用（设备或系统不支持）'
  if (reason === 'version_incompatible') return '协议版本不兼容'
  if (reason === 'send_failed_1006') return '发送失败：连接断开'
  if (reason === 'send_failed_204') return '发送失败：链接超时'
  if (reason === 'send_failed') return '发送失败：通道不可用'
  return '尚未完成握手（手机同步器未运行 / 蓝牙断开 / 运动健康被停止，待真机区分）'
}

function versionNotice(payload) {
  var v = payload && payload.version
  if (typeof v === 'number') {
    if (v > 1) return '协议版本不兼容 · 请更新手环端'
    if (v < 1) return '协议版本不兼容 · 请更新手机端'
  }
  return '协议版本不兼容，请更新应用'
}

export function createConnectClient(handlers) {
  handlers = handlers || {}
  var client = {
    conn: null,
    session: null,
    phase: 'idle', // idle | connecting | online | offline
    reason: '',
    reasonText: '',
    notice: '',
    diagnosis: '',
    diagnosisCode: -1,
    lastError: '',
    events: [],
    pingSentAt: 0,
    lastPingLatency: 0,
    stats: { txFrames: 0, txBytes: 0, rxFrames: 0, rxBytes: 0, retries: 0, chunksSent: 0, chunksRecv: 0 },
    transportAvailable: false,
    destroyed: false,
    _diagTimer: null
  }

  function emitState() {
    if (client.destroyed) return
    if (handlers.onState) {
      try { handlers.onState(client.getState()) } catch (e) { console.log('onState error', e) }
    }
  }

  function pushEvent(dir, type, bytes, latency) {
    var ev = { dir: dir, type: type, bytes: bytes || 0, latency: latency || 0, time: clockNow() }
    client.events.push(ev)
    if (client.events.length > 12) client.events.shift()
  }

  function setDiag(code, text) {
    client.diagnosisCode = code
    client.diagnosis = text || ''
    emitState()
  }

  function onRaw(raw) {
    if (typeof raw !== 'string' || !raw) return
    var meta = parseMeta(raw)
    var bytes = 0
    try { bytes = utf8Encode(raw).length } catch (e) { bytes = raw.length }
    var latency = 0
    if (meta.type === 'pong' && client.pingSentAt) {
      latency = Math.max(0, Date.now() - client.pingSentAt)
      client.lastPingLatency = latency
      client.pingSentAt = 0
    }
    pushEvent('↓', meta.type, bytes, latency)
    if (!client.session) return
    try {
      client.session.handleRaw(raw)
    } catch (e) {
      client.lastError = 'handleRaw: ' + (e && e.message ? e.message : String(e))
      console.log('protocol handleRaw error', e)
      emitState()
    }
  }

  function transportSend(raw) {
    var meta = parseMeta(raw)
    var bytes = 0
    try { bytes = utf8Encode(raw).length } catch (e) { bytes = raw.length }
    pushEvent('↑', meta.type, bytes, 0)
    if (meta.type === 'ping') client.pingSentAt = Date.now()
    if (!client.conn) {
      client.lastError = 'interconnect unavailable'
      throw new Error('interconnect unavailable')
    }
    try {
      client.conn.send({
        data: raw,
        success: function () {},
        fail: function (data, code) {
          var c = code === undefined ? 0 : code
          client.reason = c === 1006 ? 'send_failed_1006' : (c === 204 ? 'send_failed_204' : 'send_failed')
          client.reasonText = reasonTextOf(client.reason)
          client.lastError = 'send fail code=' + c + ' ' + String(data || '')
          if (c === 1006 && client.session) {
            try { client.session.onTransportClose(c, String(data || '')) } catch (e) {}
          }
          emitState()
        }
      })
    } catch (e) {
      client.lastError = 'send throw: ' + (e && e.message ? e.message : String(e))
      throw e
    }
  }

  function makeSession() {
    var session = new ProtocolSession({
      role: 'band',
      transport: { send: transportSend },
      hello: {
        role: 'band',
        appVersion: '1.0.0',
        deviceId: 'band-9',
        caps: {
          fragments: true,
          maxSegChars: 400,
          fragmentTypes: ['p', 'h', 'li', 'quote', 'hr', 'code', 'img', 'file', 'card', 'options'],
          chunkBytes: 512
        }
      }
    })
    session.on('ready', function (peerHello) {
      client.phase = 'online'
      client.reason = ''
      client.reasonText = ''
      client.notice = ''
      client.lastError = ''
      emitState()
      if (handlers.onReady) {
        try { handlers.onReady(peerHello) } catch (e) { console.log('onReady error', e) }
      }
    })
    session.on('reconnecting', function () {
      client.phase = 'connecting'
      emitState()
    })
    session.on('offline', function (reason) {
      client.phase = 'offline'
      client.reason = reason || ''
      client.reasonText = reasonTextOf(reason)
      emitState()
      if (handlers.onOffline) {
        try { handlers.onOffline(reason) } catch (e) {}
      }
    })
    session.on('incompatible', function (payload) {
      client.phase = 'offline'
      client.reason = 'version_incompatible'
      client.notice = versionNotice(payload)
      client.reasonText = client.notice
      emitState()
    })
    session.on('error', function (err) {
      if (!err) return
      var code = err.code || 'error'
      client.lastError = ERR_TEXT[code] || String(err.msg || code)
      if (code === 'version_incompatible') {
        client.notice = client.notice || '协议版本不兼容，请更新应用'
      }
      emitState()
    })
    session.on('ack_timeout', function (frame) {
      client.lastError = 'ack_timeout ' + (frame ? frame.type : '')
      emitState()
      if (handlers.onAckTimeout) {
        try { handlers.onAckTimeout(frame) } catch (e) {}
      }
    })
    session.on('peer_error', function (payload) {
      if (handlers.onPeerError) {
        try { handlers.onPeerError(payload) } catch (e) {}
      }
    })
    session.on('frame', function (frame) {
      if (!frame) return
      if (handlers.onFrame) {
        try { handlers.onFrame(frame.type, frame.payload || {}, frame) } catch (e) { console.log('onFrame error', e) }
      }
    })
    session.on('heartbeat_missed', function (n) {
      client.lastError = '心跳丢失 ' + n + ' 次'
      emitState()
    })
    return session
  }

  function attach() {
    try {
      var conn = interconnect.instance()
      if (!conn) {
        client.transportAvailable = false
        client.lastError = 'interconnect.instance() returned empty'
        return false
      }
      client.conn = conn
      client.transportAvailable = true
      conn.onmessage = function (data) {
        var raw = data
        if (raw && typeof raw === 'object') {
          if (typeof raw.data === 'string') raw = raw.data
          else {
            try { raw = JSON.stringify(raw) } catch (e) { raw = '' }
          }
        }
        onRaw(raw)
      }
      conn.onopen = function (data) {
        var reconnected = !!(data && data.isReconnected)
        if (client.session) {
          if (client.session.state === 'offline' || client.session.state === 'idle') {
            client.session.reconnect()
          } else if (client.session.state === 'ready') {
            try { client.session.sendSync(handlers.buildSyncInfo ? handlers.buildSyncInfo() : {}) } catch (e) {}
          }
        }
        if (handlers.onTransportOpen) {
          try { handlers.onTransportOpen(reconnected) } catch (e) {}
        }
        emitState()
      }
      conn.onclose = function (data) {
        client.lastError = 'interconnect close code=' + (data && data.code)
        if (client.session) {
          try { client.session.onTransportClose(data && data.code, data && data.data) } catch (e) {}
        }
        emitState()
      }
      conn.onerror = function (data) {
        var code = data && data.code
        client.lastError = 'interconnect error code=' + code
        if (code === 1001) {
          client.diagnosisCode = 1001
          client.diagnosis = '手机端未安装同步器（包名/签名需一致）'
        } else if (code === 1006) {
          client.reason = 'transport_close'
          client.reasonText = reasonTextOf('transport_close')
          if (client.session) {
            try { client.session.onTransportClose(code, data && data.data) } catch (e) {}
          }
        } else if (code === 1000) {
          client.diagnosisCode = 1000
          client.diagnosis = '通道其他错误'
        }
        emitState()
      }
      try {
        conn.getReadyState({
          success: function (d) {
            if (d && d.status === 1) {
              if (!client.diagnosis) client.diagnosis = '通道已就绪（待握手）'
            } else if (d && d.status === 2) {
              client.diagnosis = '通道未连接（status=2）'
            }
            emitState()
          },
          fail: function (data, code) {
            client.lastError = 'getReadyState fail code=' + code
            emitState()
          }
        })
      } catch (e) {}
      try {
        conn.diagnosis({
          timeout: 1500,
          success: function (d) {
            var status = d ? d.status : -1
            if (status === 0) setDiag(0, '通道诊断正常（等待 hello 握手）')
            else if (status === 204) setDiag(204, '连接超时：手机同步器未运行或未连接')
            else if (status === 1001) setDiag(1001, '手机端未安装同步器（包名/签名需一致）')
            else if (status === 1000) setDiag(1000, '通道其他错误')
            else setDiag(status, '通道诊断状态 ' + status)
          },
          fail: function (data, code) {
            setDiag(code === undefined ? -1 : code, '通道诊断失败 code=' + code)
          }
        })
      } catch (e) {}
      return true
    } catch (e) {
      client.conn = null
      client.transportAvailable = false
      client.lastError = 'interconnect unavailable: ' + (e && e.message ? e.message : String(e))
      return false
    }
  }

  client.getState = function () {
    var st = client.session ? client.session.stats() : client.stats
    return {
      online: !!(client.session && client.session.state === 'ready'),
      phase: client.phase,
      state: client.session ? client.session.state : 'offline',
      reason: client.reason,
      reasonText: client.reasonText,
      notice: client.notice,
      diagnosis: client.diagnosis,
      diagnosisCode: client.diagnosisCode,
      lastError: client.lastError,
      events: client.events.slice(),
      stats: st || client.stats,
      transportAvailable: client.transportAvailable
    }
  }

  client.start = function () {
    client.destroyed = false
    if (!client.session) client.session = makeSession()
    var ok = attach()
    if (!ok) {
      client.phase = 'offline'
      client.reason = 'interconnect_unavailable'
      client.reasonText = reasonTextOf('interconnect_unavailable')
      client.session.state = 'offline'
      emitState()
      return
    }
    client.phase = 'connecting'
    emitState()
    try {
      client.session.start()
    } catch (e) {
      client.lastError = 'session start: ' + (e && e.message ? e.message : String(e))
      client.phase = 'offline'
      emitState()
    }
  }

  client.reconnect = function () {
    if (!client.conn) attach()
    if (!client.conn) {
      client.phase = 'offline'
      client.reason = 'interconnect_unavailable'
      client.reasonText = reasonTextOf('interconnect_unavailable')
      emitState()
      return false
    }
    client.phase = 'connecting'
    client.reason = ''
    client.notice = ''
    emitState()
    try {
      client.session.reconnect()
      return true
    } catch (e) {
      client.lastError = 'reconnect: ' + (e && e.message ? e.message : String(e))
      emitState()
      return false
    }
  }

  client.onAppShow = function () {
    if (!client.session) return
    if (!client.conn) attach()
    if (client.conn && (client.session.state === 'offline' || client.session.state === 'idle')) {
      client.reconnect()
    } else {
      emitState()
    }
  }

  client.sendChat = function (sessionId, text, clientMsgId) {
    if (!client.session) return ''
    return client.session.sendFrame('send', {
      clientMsgId: clientMsgId,
      sessionId: sessionId || 'main',
      text: String(text || ''),
      ts: Date.now()
    })
  }

  client.sendApprovalResult = function (approvalId, decision) {
    if (!client.session) return ''
    return client.session.sendApprovalResult(approvalId, decision)
  }

  client.sendAction = function (payload) {
    if (!client.session) return ''
    return client.session.sendFrame('action', payload)
  }

  client.requestHistory = function (sessionId, limit) {
    if (!client.session) return ''
    return client.session.sendFrame('history_req', { sessionId: sessionId || 'main', limit: limit || 20 })
  }

  client.requestCode = function (codeId, messageId, offset, limit) {
    if (!client.session) return ''
    return client.session.sendFrame('code_req', { codeId: codeId, messageId: messageId || '', offset: offset || 0, limit: limit || 400 })
  }

  client.requestImage = function (imageId, messageId) {
    if (!client.session) return ''
    return client.session.sendFrame('img_req', { imageId: imageId, messageId: messageId || '' })
  }

  client.sendSync = function (info) {
    if (!client.session) return ''
    return client.session.sendSync(info || {})
  }

  client.destroy = function () {
    client.destroyed = true
    if (client._diagTimer) {
      clearTimeout(client._diagTimer)
      client._diagTimer = null
    }
    if (client.session) {
      try { client.session.destroy() } catch (e) {}
    }
    if (client.conn) {
      try {
        client.conn.onmessage = null
        client.conn.onopen = null
        client.conn.onclose = null
        client.conn.onerror = null
      } catch (e) {}
    }
  }

  return client
}
