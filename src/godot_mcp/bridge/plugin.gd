@tool
extends EditorPlugin
## Live editor bridge. Starts a loopback-only RPC listener on a dynamic port and
## advertises it in ~/.config/godot-mcp/live.json (no token is written there).

const ActionsScript = preload("res://addons/godot_mcp_bridge/bridge_actions.gd")
const ServerScript = preload("res://addons/godot_mcp_bridge/bridge_server.gd")

var _bridge = null
var _actions = null
var _config_dir := ""
var _info_path := ""
var _legacy_info_path := ""
var _started := false


func _enter_tree() -> void:
	_config_dir = OS.get_environment("GODOT_MCP_CONFIG_DIR")
	if _config_dir.is_empty():
		_config_dir = OS.get_environment("HOME").path_join(".config/godot-mcp")
	var token_path = _config_dir.path_join("live.token")
	_legacy_info_path = _config_dir.path_join("live.json")
	_info_path = _config_dir.path_join("live-%d.json" % OS.get_process_id())
	if not FileAccess.file_exists(token_path):
		push_warning("Godot MCP Bridge: %s is missing. Run `godot-mcp install-bridge --project <project>` and reload the project." % token_path)
		set_process(false)
		return
	var token = FileAccess.get_file_as_string(token_path).strip_edges()
	if token.is_empty():
		push_warning("Godot MCP Bridge: live token is empty; bridge not started.")
		set_process(false)
		return
	_actions = ActionsScript.new()
	_actions.setup("live")
	_bridge = ServerScript.new()
	var res: Dictionary = _bridge.start(0, token, _actions)
	if not res.get("ok", false):
		push_warning("Godot MCP Bridge: %s" % str(res.get("message", "could not start listener")))
		_bridge = null
		set_process(false)
		return
	_started = true
	var project_path = ProjectSettings.globalize_path("res://").simplify_path().trim_suffix("/")
	var info = {
		"service": "godot-mcp",
		"mode": "live",
		"port": int(res.get("port", 0)),
		"pid": OS.get_process_id(),
		"project_path": project_path,
		"project_name": str(ProjectSettings.get_setting("application/config/name", "")),
		"godot_version": str(Engine.get_version_info().get("string", "unknown")),
		"started_at": Time.get_datetime_string_from_system(true),
	}
	if not ServerScript.write_json_atomic(_info_path, info):
		push_warning("Godot MCP Bridge: could not write %s" % _info_path)
		_bridge.stop()
		_bridge = null
		_started = false
		set_process(false)
		return
	# Legacy single-file discovery for older servers; new servers read live-<pid>.json files.
	ServerScript.write_json_atomic(_legacy_info_path, info)
	set_process(true)
	print("godot-mcp live bridge listening on 127.0.0.1:%d" % int(res.get("port", 0)))


func _process(delta: float) -> void:
	if _bridge != null:
		_bridge.poll(delta)


func _exit_tree() -> void:
	set_process(false)
	if _bridge != null:
		_bridge.stop()
		_bridge = null
	if _started:
		_remove_own_discovery(_info_path)
		_remove_own_discovery(_legacy_info_path)
	_started = false


func _remove_own_discovery(path: String) -> void:
	if path == "" or not FileAccess.file_exists(path):
		return
	var data = JSON.parse_string(FileAccess.get_file_as_string(path))
	if typeof(data) != TYPE_DICTIONARY or int(data.get("pid", -1)) == OS.get_process_id():
		DirAccess.remove_absolute(path)
