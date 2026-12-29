extends RefCounted
## Minimal line-delimited JSON RPC server bound to 127.0.0.1.
## Transport code only; all Godot actions are delegated to bridge_actions.gd.

const MAX_LINE_BYTES := 8 * 1024 * 1024
const MAX_RESPONSE_CHARS := 32 * 1024 * 1024

var _server: TCPServer = null
var _clients := {}  # StreamPeerTCP -> PackedByteArray
var _queue: Array = []
var _busy := false
var _token := ""
var _actions = null
var _shutdown_requested := false
var _on_shutdown: Callable
var _running := false


func start(listen_port: int, auth_token: String, actions, on_shutdown: Callable = Callable()) -> Dictionary:
	_token = auth_token
	_actions = actions
	_on_shutdown = on_shutdown
	_server = TCPServer.new()
	var err = _server.listen(listen_port, "127.0.0.1")
	if err != OK:
		_server = null
		return {"ok": false, "code": "listen_failed", "message": "Could not listen on 127.0.0.1:%d (error %d)" % [listen_port, err]}
	_running = true
	return {"ok": true, "port": _server.get_local_port()}


func stop() -> void:
	_running = false
	for peer in _clients.keys():
		if is_instance_valid(peer):
			peer.disconnect_from_host()
	_clients.clear()
	if _server != null:
		_server.stop()
		_server = null


func poll(_delta: float = 0.0) -> void:
	if not _running or _server == null:
		return
	while _server.is_connection_available():
		var peer = _server.take_connection()
		if peer != null:
			peer.set_no_delay(true)
			_clients[peer] = PackedByteArray()
	for peer in _clients.keys():
		if not is_instance_valid(peer):
			_clients.erase(peer)
			continue
		peer.poll()
		var status = peer.get_status()
		if status == StreamPeerTCP.STATUS_ERROR:
			_clients.erase(peer)
			peer.disconnect_from_host()
			continue
		if status != StreamPeerTCP.STATUS_CONNECTED:
			continue
		var available = peer.get_available_bytes()
		if available <= 0:
			continue
		var got = peer.get_data(available)
		if got[0] != OK:
			_clients.erase(peer)
			peer.disconnect_from_host()
			continue
		var buf: PackedByteArray = _clients[peer]
		buf.append_array(got[1])
		var newline = buf.find(10)
		if newline == -1:
			if buf.size() > MAX_LINE_BYTES:
				var line_resp = _response_error(null, "request_too_large", "Request line exceeds %d bytes" % MAX_LINE_BYTES)
				_send(peer, line_resp)
				peer.disconnect_from_host()
				_clients.erase(peer)
			else:
				_clients[peer] = buf
			continue
		var line_bytes = buf.slice(0, newline)
		_clients.erase(peer)
		_queue.append({"peer": peer, "line": line_bytes.get_string_from_utf8()})
	if not _busy and not _queue.is_empty():
		_busy = true
		_run_next()


func _run_next() -> void:
	var item: Dictionary = _queue.pop_front()
	var peer = item["peer"]
	var response: Dictionary = await _process_line(str(item["line"]))
	if is_instance_valid(peer):
		_send(peer, response)
		peer.disconnect_from_host()
	_busy = false
	if _shutdown_requested:
		_shutdown_requested = false
		_running = false
		if _on_shutdown.is_valid():
			_on_shutdown.call()


func _process_line(line: String) -> Dictionary:
	var parsed = JSON.parse_string(line)
	if typeof(parsed) != TYPE_DICTIONARY:
		return _response_error(null, "invalid_request", "Request must be a JSON object")
	var id = parsed.get("id", null)
	var supplied = str(parsed.get("token", ""))
	if not _secure_eq(supplied, _token):
		return _response_error(id, "unauthorized", "Missing or invalid bridge token")
	var action = str(parsed.get("action", ""))
	var params = parsed.get("params", {})
	if typeof(params) != TYPE_DICTIONARY:
		return _response_error(id, "invalid_params", "params must be a JSON object")
	if action == "shutdown":
		if _on_shutdown.is_valid():
			_shutdown_requested = true
			return {"id": id, "ok": true, "result": {"shutting_down": true}}
		return _response_error(id, "unsupported", "This bridge is attached to an open editor and cannot be shut down remotely")
	if _actions == null or not _actions.has_method("dispatch"):
		return _response_error(id, "internal_error", "Bridge actions are not initialized")
	var res: Dictionary = await _actions.dispatch(action, params)
	if res.get("ok", false):
		return {"id": id, "ok": true, "result": res.get("data", {})}
	var error = res.get("error", {"code": "internal_error", "message": "Unknown bridge failure"})
	return {"id": id, "ok": false, "error": error}


func _response_error(id, code: String, message: String) -> Dictionary:
	return {"id": id, "ok": false, "error": {"code": code, "message": message}}


func _send(peer, response: Dictionary) -> void:
	var text = JSON.stringify(response)
	if text.length() > MAX_RESPONSE_CHARS:
		text = JSON.stringify(_response_error(response.get("id", null), "response_too_large", "Response exceeds the bridge limit"))
	peer.put_data((text + "\n").to_utf8_buffer())


func _secure_eq(a: String, b: String) -> bool:
	var diff = a.length() ^ b.length()
	var n = mini(a.length(), b.length())
	for i in range(n):
		diff |= a.unicode_at(i) ^ b.unicode_at(i)
	return diff == 0


static func write_json_atomic(path: String, data: Dictionary) -> bool:
	var dir = path.get_base_dir()
	DirAccess.make_dir_recursive_absolute(dir)
	var tmp = path + ".tmp"
	var file = FileAccess.open(tmp, FileAccess.WRITE)
	if file == null:
		return false
	file.store_string(JSON.stringify(data))
	file.close()
	return DirAccess.rename_absolute(tmp, path) == OK
