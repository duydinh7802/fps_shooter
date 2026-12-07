class_name Humanoid
extends CharacterBody3D

@export_group("Animation")
@export var idle_animation := &"humanoid/idle"

@export_group("Head Look")
@export_range(0.0, 120.0, 1.0, "radians_as_degrees") var max_head_yaw := deg_to_rad(70.0)
@export var head_turn_speed := 8.0

## Điểm muốn nhìn (thế giới), controller gán
var look_target := Vector3.ZERO
var has_look_target := false

var head_yaw := 0.0
var _head_look: HeadLookModifier

@onready var visual: Node3D = $Visual
@onready var anim_player: AnimationPlayer = $AnimationPlayer


func _ready() -> void:
	setup_skeleton()


## Thay model trong Visual (bỏ model cũ), rồi gắn lại modifier vào skeleton mới
func set_model(model: Node3D) -> void:
	var holder: Node3D = $Visual  # không dùng biến @onready: có thể được gọi trước _ready
	for child in holder.get_children():
		holder.remove_child(child)  # gỡ ngay, queue_free chỉ xoá cuối frame
		child.queue_free()
	holder.add_child(model)
	if is_node_ready():
		setup_skeleton()


## Tìm Skeleton3D trong Visual: gắn HeadLookModifier, trỏ animation vào model đó
func setup_skeleton() -> void:
	if _head_look:
		_head_look.queue_free()
		_head_look = null
	var skeletons := visual.find_children("*", "Skeleton3D", true, false)
	if skeletons.is_empty():
		return
	var skeleton: Skeleton3D = skeletons[0]
	_head_look = HeadLookModifier.new()
	skeleton.add_child(_head_look)
	# Track clip dạng "%GeneralSkeleton:Hips" -> root_node phải là gốc scene model (owner của skeleton)
	anim_player.root_node = anim_player.get_path_to(skeleton.owner if skeleton.owner else skeleton)
	anim_player.play(idle_animation)


# _process thay vì _physics_process: đầu quay mượt theo FPS màn hình
func _process(delta: float) -> void:
	_update_facing(delta)


func _update_facing(delta: float) -> void:
	var target_yaw := 0.0
	if has_look_target:
		var to_target := look_target - global_position
		to_target.y = 0.0
		if to_target.length_squared() > 0.01:
			# Góc từ hướng mặt thân (+Z) tới điểm nhìn, kẹp trong max_head_yaw
			var forward := global_basis.z
			forward.y = 0.0
			target_yaw = forward.signed_angle_to(to_target, Vector3.UP)
			target_yaw = clampf(target_yaw, -max_head_yaw, max_head_yaw)
	head_yaw = lerp_angle(head_yaw, target_yaw, 1.0 - exp(-head_turn_speed * delta))
	if _head_look:
		_head_look.yaw = head_yaw
