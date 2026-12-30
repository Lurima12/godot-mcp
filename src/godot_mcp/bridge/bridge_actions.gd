extends RefCounted
## Typed Godot bridge actions shared by the editor plugin and the headless session.
## All methods run on the main thread. Filesystem-heavy listing lives in the MCP server.

var mode: String = "headless"
var current_root: Node = null
var current_scene_path: String = ""
var _undo_keep: Array = []


class _McpLogCapture extends Logger:
	var entries: Array = []

	func _log_error(function, file, line, code, rationale, _editor_notify, error_type, _script_backtraces):
		var rationale_text = str(rationale)
		var code_text = str(code)
		entries.append({
			"function": str(function),
			"file": str(file),
			"line": int(line),
			"code": code_text,
			"message": rationale_text if rationale_text != "" else code_text,
			"type": int(error_type),
		})

	func _log_message(_message, _error):
		pass


func setup(run_mode: String) -> void:
	mode = run_mode


func _ok(data = {}) -> Dictionary:
	return {"ok": true, "data": data}


func _fail(code: String, message: String) -> Dictionary:
	return {"ok": false, "error": {"code": code, "message": message}}


func _version() -> String:
	return str(Engine.get_version_info().get("string", "unknown"))


func _project_dir() -> String:
	return ProjectSettings.globalize_path("res://").simplify_path().trim_suffix("/")


func dispatch(action: String, params: Dictionary) -> Dictionary:
	match action:
		"ping":
			return _ok({"service": "godot-mcp", "mode": mode, "version": _version(), "pid": OS.get_process_id()})
		"state":
			return _state()
		"scene.create":
			return await _scene_create(params)
		"scene.open":
			return await _scene_open(params)
		"scene.save":
			return _scene_save(params)
		"scene.tree":
			return _scene_tree(params)
		"node.get":
			return _node_get(params)
		"node.add":
			return _node_add(params)
		"node.set":
			return _node_set(params)
		"node.delete":
			return _node_delete(params)
		"script.attach":
			return _script_attach(params)
		"script.refresh":
			return _script_refresh(params)
		"script.execute":
			return await _script_execute(params)
		"asset.scan":
			return _asset_scan()
		_:
			return _fail("unknown_action", "Unknown action: %s" % action)


# --- state and helpers -----------------------------------------------------------------

func _get_root() -> Node:
	if mode == "live":
		if not Engine.is_editor_hint():
			return null
		var root = EditorInterface.get_edited_scene_root()
		if root != null and is_instance_valid(root):
			return root
		return null
	if current_root != null and is_instance_valid(current_root):
		return current_root
	return null


func _current_scene_path(root: Node) -> String:
	if root == null:
		return ""
	if mode == "live":
		return str(root.scene_file_path)
	return current_scene_path


func _mark_dirty() -> void:
	if mode == "live" and EditorInterface.has_method("mark_scene_as_unsaved"):
		EditorInterface.mark_scene_as_unsaved()


func _open_scenes(root: Node) -> Array:
	var scenes: Array = []
	if mode == "live":
		for path in EditorInterface.get_open_scenes():
			if str(path) != "":
				scenes.append(str(path))
	elif root != null:
		var path = _current_scene_path(root)
		if path != "":
			scenes.append(path)
	return scenes


func _state() -> Dictionary:
	var root = _get_root()
	return _ok({
		"service": "godot-mcp",
		"mode": mode,
		"godot_version": _version(),
		"pid": OS.get_process_id(),
		"project_path": _project_dir(),
		"project_name": str(ProjectSettings.get_setting("application/config/name", "")),
		"current_scene": _current_scene_path(root),
		"current_scene_root": (str(root.name) if root != null else null),
		"open_scenes": _open_scenes(root),
		"has_scene": root != null,
	})


func _norm_res(raw: String) -> String:
	var p = raw.strip_edges().replace("\\", "/")
	var root = _project_dir()
	if p.begins_with("res://"):
		p = p.substr(6)
	elif p.begins_with(root + "/"):
		p = p.substr(root.length() + 1)
	elif p.begins_with("/"):
		return ""
	p = p.simplify_path()
	while p.begins_with("./"):
		p = p.substr(2)
	if p == "" or p == "." or p == ".." or p.begins_with("../"):
		return ""
	return "res://" + p


func _resolve_node(root: Node, raw_path: String) -> Node:
	var p = raw_path.strip_edges().replace("\\", "/")
	if p == "" or p == "." or p == str(root.name):
		return root
	if p.begins_with("./"):
		p = p.substr(2)
		if p == "":
			return root
	var prefix = str(root.name) + "/"
	if p.begins_with(prefix):
		p = p.substr(prefix.length())
	return root.get_node_or_null(NodePath(p))


func _node_path(root: Node, node: Node) -> String:
	if node == root:
		return "."
	var rel = str(root.get_path_to(node))
	return rel if rel != "" else "."


func _script_path(node: Node) -> Variant:
	var script = node.get_script()
	if script != null and script is Script:
		var p = str(script.resource_path)
		if p != "":
			return p
	return null


func _node_summary(root: Node, node: Node) -> Dictionary:
	return {
		"name": str(node.name),
		"path": _node_path(root, node),
		"type": node.get_class(),
		"script": _script_path(node),
		"child_count": node.get_child_count(),
	}


func _to_json(value):
	if value == null:
		return null
	var t = typeof(value)
	match t:
		TYPE_BOOL:
			return bool(value)
		TYPE_INT:
			return int(value)
		TYPE_FLOAT:
			var f = float(value)
			if is_nan(f) or is_inf(f):
				return str(f)
			return f
		TYPE_STRING, TYPE_STRING_NAME, TYPE_NODE_PATH:
			return str(value)
		TYPE_OBJECT:
			if value is Node:
				return {"object": value.get_class(), "name": str(value.name)}
			if value is Resource:
				var out = {"object": value.get_class()}
				var rp = str(value.resource_path)
				if rp != "":
					out["resource_path"] = rp
				return out
			return {"object": value.get_class()}
		TYPE_DICTIONARY:
			var d = {}
			for key in value.keys():
				d[str(key)] = _to_json(value[key])
			return d
		TYPE_ARRAY:
			var a = []
			for item in value:
				a.append(_to_json(item))
			return a
		TYPE_VECTOR2:
			return [value.x, value.y]
		TYPE_VECTOR2I:
			return [value.x, value.y]
		TYPE_VECTOR3:
			return [value.x, value.y, value.z]
		TYPE_VECTOR3I:
			return [value.x, value.y, value.z]
		TYPE_VECTOR4:
			return [value.x, value.y, value.z, value.w]
		TYPE_VECTOR4I:
			return [value.x, value.y, value.z, value.w]
		TYPE_QUATERNION:
			return [value.x, value.y, value.z, value.w]
		TYPE_COLOR:
			return [value.r, value.g, value.b, value.a]
		TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, TYPE_PACKED_INT64_ARRAY, \
		TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_FLOAT64_ARRAY, TYPE_PACKED_STRING_ARRAY, \
		TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, TYPE_PACKED_COLOR_ARRAY, \
		TYPE_PACKED_VECTOR4_ARRAY:
			var items = []
			for item in value:
				items.append(_to_json(item))
			return items
		TYPE_CALLABLE, TYPE_SIGNAL, TYPE_RID:
			return str(value)
		_:
			var converted = JSON.from_native(value)
			if converted == null and value != null:
				return str(value)
			return converted


func _editable_props(node: Node) -> Dictionary:
	var allowed = {}
	for prop in node.get_property_list():
		var usage = int(prop.get("usage", 0))
		var name = str(prop.get("name", ""))
		if usage & (PROPERTY_USAGE_CATEGORY | PROPERTY_USAGE_GROUP | PROPERTY_USAGE_SUBGROUP):
			continue
		if not (usage & (PROPERTY_USAGE_EDITOR | PROPERTY_USAGE_STORAGE)):
			continue
		if name == "script" or name == "name" or name.begins_with("metadata/") or name.begins_with("_"):
			continue
		allowed[name] = true
	return allowed


func _coerce_number_array(raw, expected: int) -> Variant:
	if raw is Array and raw.size() == expected:
		for item in raw:
			if not (item is int or item is float):
				return null
		return raw
	if raw is PackedFloat32Array or raw is PackedFloat64Array or raw is PackedInt32Array:
		if raw.size() == expected:
			var arr = []
			for item in raw:
				arr.append(item)
			return arr
	return null


func _coerce_value(current, raw) -> Dictionary:
	var t = typeof(current)
	match t:
		TYPE_NIL:
			return {"ok": true, "value": raw}
		TYPE_BOOL:
			if raw is bool:
				return {"ok": true, "value": raw}
			if raw is int or raw is float:
				return {"ok": true, "value": bool(raw)}
			return {"ok": false, "message": "expected a boolean"}
		TYPE_INT:
			if raw is int or raw is float:
				return {"ok": true, "value": int(raw)}
			return {"ok": false, "message": "expected an integer"}
		TYPE_FLOAT:
			if raw is int or raw is float:
				return {"ok": true, "value": float(raw)}
			return {"ok": false, "message": "expected a number"}
		TYPE_STRING:
			if raw is String or raw is StringName or raw is int or raw is float or raw is bool:
				return {"ok": true, "value": str(raw)}
			return {"ok": false, "message": "expected a string"}
		TYPE_STRING_NAME:
			return {"ok": true, "value": StringName(str(raw))}
		TYPE_NODE_PATH:
			return {"ok": true, "value": NodePath(str(raw))}
		TYPE_VECTOR2:
			var a = _coerce_number_array(raw, 2)
			if a == null:
				return {"ok": false, "message": "expected [x, y]"}
			return {"ok": true, "value": Vector2(a[0], a[1])}
		TYPE_VECTOR2I:
			var a = _coerce_number_array(raw, 2)
			if a == null:
				return {"ok": false, "message": "expected [x, y]"}
			return {"ok": true, "value": Vector2i(int(a[0]), int(a[1]))}
		TYPE_VECTOR3:
			var a = _coerce_number_array(raw, 3)
			if a == null:
				return {"ok": false, "message": "expected [x, y, z]"}
			return {"ok": true, "value": Vector3(a[0], a[1], a[2])}
		TYPE_VECTOR3I:
			var a = _coerce_number_array(raw, 3)
			if a == null:
				return {"ok": false, "message": "expected [x, y, z]"}
			return {"ok": true, "value": Vector3i(int(a[0]), int(a[1]), int(a[2]))}
		TYPE_VECTOR4:
			var a = _coerce_number_array(raw, 4)
			if a == null:
				return {"ok": false, "message": "expected [x, y, z, w]"}
			return {"ok": true, "value": Vector4(a[0], a[1], a[2], a[3])}
		TYPE_VECTOR4I:
			var a = _coerce_number_array(raw, 4)
			if a == null:
				return {"ok": false, "message": "expected [x, y, z, w]"}
			return {"ok": true, "value": Vector4i(int(a[0]), int(a[1]), int(a[2]), int(a[3]))}
		TYPE_QUATERNION:
			var a = _coerce_number_array(raw, 4)
			if a == null:
				return {"ok": false, "message": "expected [x, y, z, w]"}
			return {"ok": true, "value": Quaternion(a[0], a[1], a[2], a[3])}
		TYPE_COLOR:
			if raw is String:
				return {"ok": true, "value": Color.from_string(raw, Color.WHITE)}
			if raw is Array and (raw.size() == 3 or raw.size() == 4):
				var nums = _coerce_number_array(raw, raw.size())
				if nums != null:
					if raw.size() == 3:
						return {"ok": true, "value": Color(nums[0], nums[1], nums[2], 1.0)}
					return {"ok": true, "value": Color(nums[0], nums[1], nums[2], nums[3])}
			return {"ok": false, "message": "expected a hex/name string or [r, g, b, a]"}
		TYPE_DICTIONARY, TYPE_ARRAY, TYPE_PACKED_BYTE_ARRAY, TYPE_PACKED_INT32_ARRAY, \
		TYPE_PACKED_INT64_ARRAY, TYPE_PACKED_FLOAT32_ARRAY, TYPE_PACKED_FLOAT64_ARRAY, \
		TYPE_PACKED_STRING_ARRAY, TYPE_PACKED_VECTOR2_ARRAY, TYPE_PACKED_VECTOR3_ARRAY, \
		TYPE_PACKED_COLOR_ARRAY, TYPE_PACKED_VECTOR4_ARRAY:
			if typeof(raw) == t:
				return {"ok": true, "value": raw}
			if raw is Array and t != TYPE_DICTIONARY:
				return {"ok": true, "value": type_convert(raw, t)}
			return {"ok": false, "message": "expected a value compatible with the existing property"}
		TYPE_OBJECT:
			return {"ok": false, "message": "object/resource properties are not settable from JSON; use godot_execute_script"}
		_:
			if typeof(raw) == t:
				return {"ok": true, "value": raw}
			return {"ok": false, "message": "unsupported property conversion from JSON"}


func _prepare_properties(node: Node, props: Dictionary) -> Dictionary:
	if typeof(props) != TYPE_DICTIONARY:
		return _fail("invalid_params", "properties must be an object")
	var allowed = _editable_props(node)
	for key in props.keys():
		if str(key) == "name":
			continue
		if not allowed.has(str(key)):
			return _fail("invalid_property", "Property '%s' is not an editable/stored property of %s" % [str(key), node.get_class()])
	var new_name = ""
	if props.has("name"):
		new_name = str(props["name"]).strip_edges().validate_node_name()
		if new_name == "" or new_name == "." or new_name == "..":
			return _fail("invalid_property_value", "Property 'name': invalid node name")
	var changes = {}
	var old_values = {}
	for key in props.keys():
		var key_s = str(key)
		if key_s == "name":
			continue
		var current = node.get(key_s)
		var converted = _coerce_value(current, props[key])
		if not converted.get("ok", false):
			return _fail("invalid_property_value", "Property '%s': %s" % [key_s, str(converted.get("message", "invalid value"))])
		changes[key_s] = converted.get("value")
		old_values[key_s] = current
	return {
		"ok": true,
		"changes": changes,
		"old_values": old_values,
		"new_name": new_name if props.has("name") else null,
		"old_name": str(node.name),
	}


func _apply_prepared(node: Node, changes: Dictionary, new_name) -> void:
	for key in changes.keys():
		node.set(str(key), changes[key])
	if new_name is String:
		node.name = new_name


func _apply_properties(_root: Node, node: Node, props: Dictionary) -> Dictionary:
	var prepared = _prepare_properties(node, props)
	if not prepared.get("ok", false):
		return prepared
	_apply_prepared(node, prepared["changes"], prepared.get("new_name"))
	return {"ok": true}


# Live-mode UndoRedo callbacks (called through EditorUndoRedoManager do/undo methods).
func _undo_add_node(parent: Node, node: Node, root: Node, index: int) -> void:
	if not is_instance_valid(parent) or not is_instance_valid(node):
		return
	if node.get_parent() != null:
		node.get_parent().remove_child(node)
	parent.add_child(node, true)
	var count = parent.get_child_count()
	if index >= 0 and index < count - 1:
		parent.move_child(node, index)
	if is_instance_valid(root):
		node.owner = root


func _undo_remove_node(parent: Node, node: Node) -> void:
	if is_instance_valid(parent) and is_instance_valid(node) and node.get_parent() == parent:
		parent.remove_child(node)


func _undo_apply_changes(node: Node, changes: Dictionary, new_name) -> void:
	if not is_instance_valid(node):
		return
	for key in changes.keys():
		node.set(str(key), changes[key])
	if new_name is String:
		node.name = new_name


func _build_tree(root: Node, node: Node, depth: int) -> Dictionary:
	var item = _node_summary(root, node)
	var children: Array = []
	for child in node.get_children():
		if depth > 0:
			children.append(_build_tree(root, child, depth - 1))
	item["children"] = children
	if depth <= 0 and node.get_child_count() > 0:
		item["truncated"] = true
	return item


# --- scenes ----------------------------------------------------------------------------

func _scene_create(params: Dictionary) -> Dictionary:
	var path = _norm_res(str(params.get("path", "")))
	if path == "" or not (path.ends_with(".tscn") or path.ends_with(".scn")):
		return _fail("invalid_path", "path must be a project-relative .tscn or .scn file")
	if FileAccess.file_exists(path):
		return _fail("scene_exists", "Scene already exists: %s" % path)
	var root_type = str(params.get("root_type", "Node3D"))
	if not ClassDB.class_exists(root_type) or not ClassDB.can_instantiate(root_type):
		return _fail("unknown_node_type", "Unknown or non-instantiable node type: %s" % root_type)
	var inst = ClassDB.instantiate(root_type)
	if not (inst is Node):
		return _fail("not_a_node", "Class is not a Node: %s" % root_type)
	var root_name = str(params.get("root_name", "")).strip_edges()
	if root_name == "":
		root_name = path.get_file().get_basename().to_pascal_case()
	root_name = root_name.validate_node_name()
	if root_name == "":
		root_name = root_type
	inst.name = root_name
	var dir_err = DirAccess.make_dir_recursive_absolute(ProjectSettings.globalize_path(path.get_base_dir()))
	if dir_err != OK and dir_err != ERR_ALREADY_EXISTS:
		inst.free()
		return _fail("scene_save_failed", "Could not create scene directory (error %d)" % dir_err)
	var packed = PackedScene.new()
	var err = packed.pack(inst)
	if err != OK:
		inst.free()
		return _fail("scene_pack_failed", "PackedScene.pack failed (error %d)" % err)
	err = ResourceSaver.save(packed, path)
	if err != OK:
		inst.free()
		return _fail("scene_save_failed", "Could not save scene %s (error %d)" % [path, err])
	if mode == "live":
		inst.free()
		var fs = EditorInterface.get_resource_filesystem()
		if fs != null:
			fs.update_file(path)
		return await _open_scene_live(path)
	if current_root != null and is_instance_valid(current_root):
		current_root.free()
	current_root = inst
	inst.scene_file_path = path
	current_scene_path = path
	return _ok({"path": path, "root": _node_summary(inst, inst)})


func _scene_open(params: Dictionary) -> Dictionary:
	var path = _norm_res(str(params.get("path", "")))
	if path == "":
		return _fail("invalid_path", "path must be inside the project")
	return await _open_scene_live(path)


func _open_scene_live(path: String) -> Dictionary:
	if not FileAccess.file_exists(path):
		return _fail("scene_not_found", "Scene not found: %s" % path)
	if mode == "live":
		EditorInterface.open_scene_from_path(path)
		var loop = Engine.get_main_loop()
		if loop is SceneTree:
			await loop.process_frame
			await loop.process_frame
		var root_after = _get_root()
		if root_after == null or str(root_after.scene_file_path) != path:
			var active = "none"
			if root_after != null:
				active = str(root_after.scene_file_path)
			return _fail("scene_open_failed", "Editor did not activate %s (active scene: %s)" % [path, active])
		return _ok({"path": path, "root": _node_summary(root_after, root_after)})
	var res = ResourceLoader.load(path, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE)
	if res == null or not (res is PackedScene):
		return _fail("scene_load_failed", "Could not load scene: %s" % path)
	var inst = res.instantiate()
	if inst == null:
		return _fail("scene_load_failed", "Could not instantiate scene: %s" % path)
	if current_root != null and is_instance_valid(current_root):
		current_root.free()
	current_root = inst
	current_scene_path = path
	return _ok({"path": path, "root": _node_summary(inst, inst)})


func _scene_save(params: Dictionary) -> Dictionary:
	if mode == "live":
		if bool(params.get("all", false)):
			EditorInterface.save_all_scenes()
			return _ok({"saved": _open_scenes(null)})
		var root = _get_root()
		if root == null:
			return _fail("no_scene", "No scene is open")
		var path = str(root.scene_file_path)
		if path == "":
			return _fail("scene_unsaved", "The current scene has never been saved")
		var err = EditorInterface.save_scene()
		if err != OK:
			return _fail("scene_save_failed", "EditorInterface.save_scene failed (error %d)" % err)
		return _ok({"saved": path})
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	if current_scene_path == "":
		return _fail("scene_unsaved", "The current scene has never been saved")
	var packed = PackedScene.new()
	var perr = packed.pack(root)
	if perr != OK:
		return _fail("scene_pack_failed", "PackedScene.pack failed (error %d)" % perr)
	var serr = ResourceSaver.save(packed, current_scene_path)
	if serr != OK:
		return _fail("scene_save_failed", "Could not save scene %s (error %d)" % [current_scene_path, serr])
	return _ok({"saved": current_scene_path})


func _scene_tree(params: Dictionary) -> Dictionary:
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	var max_depth = clampi(int(params.get("max_depth", 4)), 0, 32)
	return _ok({"scene": _current_scene_path(root), "tree": _build_tree(root, root, max_depth)})


# --- nodes -----------------------------------------------------------------------------

func _node_get(params: Dictionary) -> Dictionary:
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	var node = _resolve_node(root, str(params.get("node_path", ".")))
	if node == null:
		return _fail("node_not_found", "Node not found: %s" % str(params.get("node_path", ".")))
	var item = _node_summary(root, node)
	var props = {}
	for key in _editable_props(node).keys():
		props[key] = _to_json(node.get(key))
	item["properties"] = props
	var children: Array = []
	for child in node.get_children():
		children.append(_node_summary(root, child))
	item["children"] = children
	return _ok(item)


func _node_add(params: Dictionary) -> Dictionary:
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	var parent_path = str(params.get("parent_path", "."))
	var parent = _resolve_node(root, parent_path)
	if parent == null:
		return _fail("parent_not_found", "Parent node not found: %s" % parent_path)
	var node_type = str(params.get("node_type", "Node3D"))
	if not ClassDB.class_exists(node_type) or not ClassDB.can_instantiate(node_type):
		return _fail("unknown_node_type", "Unknown or non-instantiable node type: %s" % node_type)
	var node = ClassDB.instantiate(node_type)
	if not (node is Node):
		return _fail("not_a_node", "Class is not a Node: %s" % node_type)
	var wanted = str(params.get("name", "")).strip_edges()
	if wanted == "":
		wanted = node_type
	wanted = wanted.validate_node_name()
	if wanted == "":
		wanted = node_type
	node.name = wanted
	var props = params.get("properties", {})
	if typeof(props) != TYPE_DICTIONARY:
		node.free()
		return _fail("invalid_params", "properties must be an object")
	if not props.is_empty():
		var prepared = _prepare_properties(node, props)
		if not prepared.get("ok", false):
			node.free()
			return prepared
		_apply_prepared(node, prepared["changes"], prepared.get("new_name"))
	if mode == "live":
		var index = parent.get_child_count()
		var undo = EditorInterface.get_editor_undo_redo()
		undo.create_action("MCP: Add %s" % node_type, UndoRedo.MERGE_DISABLE, root)
		undo.add_do_method(self, "_undo_add_node", parent, node, root, index)
		undo.add_undo_method(self, "_undo_remove_node", parent, node)
		undo.commit_action()
		_undo_keep.append(node)
		_mark_dirty()
		return _ok(_node_summary(root, node))
	parent.add_child(node, true)
	node.owner = root
	_mark_dirty()
	return _ok(_node_summary(root, node))


func _node_set(params: Dictionary) -> Dictionary:
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	var node = _resolve_node(root, str(params.get("node_path", ".")))
	if node == null:
		return _fail("node_not_found", "Node not found: %s" % str(params.get("node_path", ".")))
	var props = params.get("properties", {})
	if typeof(props) != TYPE_DICTIONARY or props.is_empty():
		return _fail("invalid_params", "properties must be a non-empty object")
	var prepared = _prepare_properties(node, props)
	if not prepared.get("ok", false):
		return prepared
	if mode == "live":
		var undo = EditorInterface.get_editor_undo_redo()
		undo.create_action("MCP: Set Node Properties", UndoRedo.MERGE_DISABLE, root)
		undo.add_do_method(self, "_undo_apply_changes", node, prepared["changes"], prepared.get("new_name"))
		undo.add_undo_method(self, "_undo_apply_changes", node, prepared["old_values"], prepared.get("old_name"))
		undo.commit_action()
	else:
		_apply_prepared(node, prepared["changes"], prepared.get("new_name"))
	_mark_dirty()
	var item = _node_summary(root, node)
	var changed = {}
	for key in props.keys():
		changed[str(key)] = _to_json(node.get(str(key))) if str(key) != "name" else str(node.name)
	item["properties"] = changed
	return _ok(item)


func _node_delete(params: Dictionary) -> Dictionary:
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	var node = _resolve_node(root, str(params.get("node_path", ".")))
	if node == null:
		return _fail("node_not_found", "Node not found: %s" % str(params.get("node_path", ".")))
	if node == root:
		return _fail("cannot_delete_root", "The scene root cannot be deleted")
	var path = _node_path(root, node)
	var parent = node.get_parent()
	if parent == null:
		return _fail("cannot_delete_root", "Node has no parent")
	if mode == "live":
		var index = node.get_index()
		var undo = EditorInterface.get_editor_undo_redo()
		undo.create_action("MCP: Delete %s" % str(node.name), UndoRedo.MERGE_DISABLE, root)
		undo.add_do_method(self, "_undo_remove_node", parent, node)
		undo.add_undo_method(self, "_undo_add_node", parent, node, root, index)
		undo.commit_action()
		_undo_keep.append(node)
		_mark_dirty()
		return _ok({"deleted": path})
	parent.remove_child(node)
	node.queue_free()
	_mark_dirty()
	return _ok({"deleted": path})


# --- scripts and assets ----------------------------------------------------------------

func _script_attach(params: Dictionary) -> Dictionary:
	var root = _get_root()
	if root == null:
		return _fail("no_scene", "No scene is open")
	var node = _resolve_node(root, str(params.get("node_path", ".")))
	if node == null:
		return _fail("node_not_found", "Node not found: %s" % str(params.get("node_path", ".")))
	var path = _norm_res(str(params.get("script_path", "")))
	if path == "" or not path.ends_with(".gd"):
		return _fail("invalid_path", "script_path must be a project-relative .gd file")
	if not FileAccess.file_exists(path):
		return _fail("script_not_found", "Script not found: %s" % path)
	# Live uses the editor's cached script resource; headless reloads fresh from disk.
	var cache_mode = ResourceLoader.CACHE_MODE_REUSE if mode == "live" else ResourceLoader.CACHE_MODE_IGNORE
	var res = ResourceLoader.load(path, "Script", cache_mode)
	if res == null or not (res is Script):
		return _fail("script_load_failed", "Could not load script: %s" % path)
	# Non-@tool scripts cannot be instantiated while the editor is running, so only
	# enforce can_instantiate() outside live mode. Compile errors still surface in Godot's log.
	if mode != "live" and not res.can_instantiate():
		return _fail("script_load_failed", "Script has compile errors or cannot be instantiated: %s" % path)
	node.set_script(res)
	_mark_dirty()
	var item = _node_summary(root, node)
	item["attached_script"] = path
	return _ok(item)


func _script_refresh(params: Dictionary) -> Dictionary:
	var path = _norm_res(str(params.get("path", "")))
	if path == "":
		return _fail("invalid_path", "path must be inside the project")
	if mode == "live":
		var fs = EditorInterface.get_resource_filesystem()
		if fs != null:
			fs.update_file(path)
	return _ok({"path": path, "refreshed": mode == "live"})


func _asset_scan() -> Dictionary:
	if mode == "live":
		var fs = EditorInterface.get_resource_filesystem()
		if fs != null:
			fs.scan()
		return _ok({"scan_started": true})
	return _ok({"scan_started": false, "note": "Headless sessions have no editor filesystem; imports run through the host."})


func _script_execute(params: Dictionary) -> Dictionary:
	var code = str(params.get("code", ""))
	if code.strip_edges() == "":
		return _fail("invalid_params", "code must not be empty")
	# @tool lets the dynamic script instantiate while the editor is running (live mode).
	var source = "@tool\nextends RefCounted\n"
	source += "var current_root: Node = null\n"
	source += "var current_scene_path: String = \"\"\n"
	source += "var mode: String = \"headless\"\n"
	source += "var bridge = null\n"
	source += "func run():\n"
	if code.strip_edges() == "":
		source += "\tpass\n"
	else:
		for line in code.split("\n"):
			if line.strip_edges() == "":
				source += "\n"
			else:
				source += "\t" + line + "\n"
	var capture = _McpLogCapture.new()
	OS.add_logger(capture)
	var gd = GDScript.new()
	gd.source_code = source
	var err = gd.reload()
	if err != OK or not gd.can_instantiate():
		OS.remove_logger(capture)
		var detail = ""
		if not capture.entries.is_empty():
			detail = ": " + str(capture.entries[capture.entries.size() - 1].get("message", ""))
		return _fail("script_compile_failed", "GDScript compilation failed (error %d)%s" % [err, detail])
	var inst = gd.new()
	if inst == null:
		OS.remove_logger(capture)
		return _fail("script_compile_failed", "GDScript instance could not be created")
	var root = _get_root()
	inst.current_root = root
	inst.current_scene_path = _current_scene_path(root)
	inst.mode = mode
	inst.bridge = self
	var result = await inst.run()
	OS.remove_logger(capture)
	return _ok({"result": _to_json(result), "mode": mode, "errors": _to_json(capture.entries)})
