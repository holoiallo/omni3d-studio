extends SceneTree

# Headless Godot 4 validation script for glTF/GLB assets (`godot --headless --script ...`).
# Reads O3D_GODOT_INPUT_GLB and O3D_GODOT_RECEIPT_JSON from environment variables.

func _initialize() -> void:
	var in_glb := OS.get_environment("O3D_GODOT_INPUT_GLB")
	var receipt_path := OS.get_environment("O3D_GODOT_RECEIPT_JSON")
	var result := {
		"ok": false,
		"godot_version": Engine.get_version_info().get("string", "unknown"),
		"input_glb": in_glb,
	}

	if in_glb == "" or not FileAccess.file_exists(in_glb):
		result["error"] = "input_glb_missing"
		_write_receipt(receipt_path, result)
		quit(1)
		return

	var doc := GLTFDocument.new()
	var state := GLTFState.new()
	var err := doc.append_from_file(in_glb, state)
	if err != OK:
		result["error"] = "gltf_parse_failed"
		result["error_code"] = err
		_write_receipt(receipt_path, result)
		quit(1)
		return

	var root_node := doc.generate_scene(state)
	var mesh_count := 0
	var node_count := 0
	if root_node != null:
		var stack: Array[Node] = [root_node]
		while stack.size() > 0:
			var cur: Node = stack.pop_back()
			node_count += 1
			if cur is MeshInstance3D or cur.get_class() == "ImporterMeshInstance3D":
				mesh_count += 1
			for c in cur.get_children():
				stack.append(c)
		root_node.free()

	result["ok"] = true
	result["node_count"] = node_count
	result["mesh_count"] = mesh_count
	result["material_count"] = state.get_materials().size()
	result["animation_count"] = state.get_animations().size()
	_write_receipt(receipt_path, result)
	quit(0)


func _write_receipt(path: String, data: Dictionary) -> void:
	if path == "":
		print(JSON.stringify(data))
		return
	var f := FileAccess.open(path, FileAccess.WRITE)
	if f != null:
		f.store_string(JSON.stringify(data, "  "))
		f.close()
