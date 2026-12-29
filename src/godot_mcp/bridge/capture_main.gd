extends SceneTree
## Renders one frame of a scene in a windowed Godot process and saves a PNG.
## Usage: godot --path <project> --resolution WxH --script capture_main.gd -- <scene> <png> <frames>

var _scene_path := ""
var _output_path := ""
var _frames := 3
var _count := 0
var _started := false
var _finished := false


func _initialize() -> void:
	var args = OS.get_cmdline_user_args()
	if args.size() < 3:
		push_error("godot-mcp capture: expected <scene> <output.png> <frames>")
		_finished = true
		quit(2)
		return
	_scene_path = args[0]
	_output_path = args[1]
	_frames = max(1, int(args[2]))


func _process(_delta: float) -> bool:
	if _finished:
		return false
	if not _started:
		_started = true
		var res = ResourceLoader.load(_scene_path, "PackedScene", ResourceLoader.CACHE_MODE_IGNORE)
		if res == null or not (res is PackedScene):
			push_error("godot-mcp capture: could not load scene %s" % _scene_path)
			_finished = true
			quit(3)
			return false
		var inst = res.instantiate()
		if inst == null:
			push_error("godot-mcp capture: could not instantiate scene %s" % _scene_path)
			_finished = true
			quit(4)
			return false
		root.add_child(inst)
		current_scene = inst
	_count += 1
	if _count <= _frames:
		return false
	var image = root.get_texture().get_image()
	if image == null or image.is_empty():
		push_error("godot-mcp capture: viewport image is empty (no rendering device?)")
		_finished = true
		quit(5)
		return false
	var err = image.save_png(_output_path)
	if err != OK:
		push_error("godot-mcp capture: could not save %s (error %d)" % [_output_path, err])
		_finished = true
		quit(6)
		return false
	print("GODOT_MCP_RENDERED %s %dx%d" % [_output_path, image.get_width(), image.get_height()])
	_finished = true
	quit(0)
	return false
