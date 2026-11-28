class_name Tracer
extends MeshInstance3D
## Một vệt đạn: bay từ nòng (from) tới điểm trúng (to) rồi tự xoá. Chỉ là hiệu ứng nhìn,
## trúng / trượt đã do hitscan của Weapon quyết định ngay lúc bắn.
## Đầu vệt dừng ở `to` (không xuyên tường), đuôi đuổi theo rồi biến mất.
## Hình vệt do shader tracer.gdshader vẽ (instance uniform `tracer_length`).

signal arrived(position: Vector3)   ## đầu vệt chạm đích (sau này: tia lửa chỗ trúng)

@export var speed := 250.0          ## m/s (đạn thật khoảng 900 m/s: quá nhanh, không kịp thấy)
@export var length := 2.0           ## m, độ dài vệt khi bay
@export var head_start := 0.5       ## m, frame đầu đầu vệt đã ra trước nòng (không bị trống 1 frame)

var _from := Vector3.ZERO
var _dir := Vector3.FORWARD
var _distance := 0.0
var _traveled := 0.0
var _arrived := false


func _ready() -> void:
	# Vị trí do _process đặt mỗi frame hình → tắt nội suy vật lý (Bước 17) cho node này
	physics_interpolation_mode = Node.PHYSICS_INTERPOLATION_MODE_OFF
	# Shader kéo dài tấm quad 1×1 ra cả mét → nới vùng cắt khi ra ngoài camera
	extra_cull_margin = length + 1.0


## Gọi ngay sau khi add_child: bắt đầu bay
func launch(from: Vector3, to: Vector3) -> void:
	_from = from
	_distance = from.distance_to(to)
	_dir = (to - from) / _distance if _distance > 0.001 else Vector3.FORWARD
	_traveled = minf(head_start, _distance)
	_update()


func _process(delta: float) -> void:
	_traveled += speed * delta
	_update()


func _update() -> void:
	var head := minf(_traveled, _distance)           # đầu vệt không vượt quá điểm trúng
	var tail := clampf(_traveled - length, 0.0, _distance)
	if head >= _distance and not _arrived:
		_arrived = true
		arrived.emit(_from + _dir * _distance)
	if tail >= _distance - 0.001:
		queue_free()
		return
	var up := Vector3.UP if absf(_dir.y) < 0.99 else Vector3.FORWARD
	global_transform = Transform3D(Basis.looking_at(_dir, up), _from + _dir * (head + tail) * 0.5)
	set_instance_shader_parameter(&"tracer_length", head - tail)