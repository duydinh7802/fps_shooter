class_name PlayerController
extends Node

## Để trống = camera đang active
@export var camera: Camera3D
## Độ cao mặt phẳng nhìn so với chân nhân vật (~ngang mắt)
@export var look_height := 1.6

@onready var body := get_parent() as Humanoid


func _ready() -> void:
	# Chạy trước Humanoid (cha) để nó dùng ngay input của frame này
	process_priority = -1


func _process(_delta: float) -> void:
	if body == null:
		return
	var cam := camera if camera else get_viewport().get_camera_3d()
	if cam == null:
		return
	# Tia từ camera qua con trỏ, cắt mặt phẳng ngang ở độ cao mắt
	var mouse := get_viewport().get_mouse_position()
	var plane := Plane(Vector3.UP, body.global_position.y + look_height)
	var hit: Variant = plane.intersects_ray(cam.project_ray_origin(mouse), cam.project_ray_normal(mouse))
	body.has_look_target = hit != null
	if hit != null:
		body.look_target = hit
