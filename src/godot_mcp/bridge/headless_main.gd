extends SceneTree
## Headless bridge process: godot --headless --path <project> --script headless_main.gd
## Reads the token/port files written by the MCP server, listens on 127.0.0.1,
## writes a non-secret ready file, then dispatches requests on the main thread.

var _bridge = null
var _actions = null
var _config_dir := ""
var _ready_path := ""
var _port := 0


func _initialize() -> void:
	_config_dir = OS.get_environment("GODOT_MCP_CONFIG_DIR")
	if _config_dir.is_empty():
		_config_dir = OS.get_environment("HOME").path_join(".config/godot-mcp")
	var session_id = OS.get_environment("GODOT_MCP_HEADLESS_ID").strip_edges()
	var prefix = "headless" if session_id == "" else "headless-" + session_id
	var token_path = _config_dir.path_join(prefix + ".token")
	var port_path = _config_dir.path_join(prefix + ".port")
	_ready_path = _config_dir.path_join(prefix + ".ready")
	var token = FileAccess.get_file_as_string(token_path).strip_edges()
	var port = int(FileAccess.get_file_as_string(port_path).strip_edges())
	if token.is_empty() or port <= 0 or port > 65535:
		push_error("godot-mcp: missing or invalid headless token/port in %s" % _config_dir)
		quit(2)
		return
	var base = get_script().resource_path.get_base_dir()
	var ActionsScript = load(base.path_join("bridge_actions.gd"))
	var ServerScript = load(base.path_join("bridge_server.gd"))
	if ActionsScript == null or ServerScript == null:
		push_error("godot-mcp: could not load bridge scripts from %s" % base)
		quit(3)
		return
	_actions = ActionsScript.new()
	_actions.setup("headless")
	_bridge = ServerScript.new()
	var res: Dictionary = _bridge.start(port, token, _actions, _on_shutdown)
	if not res.get("ok", false):
		push_error("godot-mcp: %s" % str(res.get("message", "bridge failed to start")))
		quit(4)
		return
	_port = int(res.get("port", 0))
	var ready = {
		"service": "godot-mcp",
		"mode": "headless",
		"port": _port,
		"pid": OS.get_process_id(),
		"project_path": ProjectSettings.globalize_path("res://").simplify_path().trim_suffix("/"),
		"project_name": str(ProjectSettings.get_setting("application/config/name", "")),
		"godot_version": str(Engine.get_version_info().get("string", "unknown")),
		"started_at": Time.get_datetime_string_from_system(true),
	}
	DirAccess.make_dir_recursive_absolute(_config_dir)
	if not ServerScript.write_json_atomic(_ready_path, ready):
		push_error("godot-mcp: could not write ready file %s" % _ready_path)
		quit(5)
		return
	print("godot-mcp headless bridge ready on 127.0.0.1:%d" % _port)


func _process(delta: float) -> bool:
	if _bridge != null:
		_bridge.poll(delta)
	return false


func _on_shutdown() -> void:
	_cleanup()
	quit(0)


func _finalize() -> void:
	_cleanup()


func _cleanup() -> void:
	if _bridge != null:
		_bridge.stop()
		_bridge = null
	if _ready_path != "" and FileAccess.file_exists(_ready_path):
		var text = FileAccess.get_file_as_string(_ready_path)
		var data = JSON.parse_string(text)
		if typeof(data) != TYPE_DICTIONARY or int(data.get("pid", -1)) == OS.get_process_id():
			DirAccess.remove_absolute(_ready_path)
