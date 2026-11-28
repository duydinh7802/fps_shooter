class_name TracerSpawner
extends Node
## Tạo vệt đạn mỗi phát bắn (signal `fired` của Weapon). Đặt làm con của root súng.
## Vệt được thả vào thế giới (không đi theo súng), bay từ đầu nòng tới điểm trúng.

@export var tracer_scene: PackedScene            ## tracer.tscn
@export_range(1, 10) var tracer_every := 1       ## 1 = phát nào cũng có vệt; 3 = 1 trên 3 phát (đạn vạch thật)
@export var speed := 250.0                       ## m/s
@export var length := 2.0                        ## m
@export var min_distance := 0.3                  ## m. Điểm trúng gần nòng hơn thế thì không vẽ

var _shot_count := 0


func _ready() -> void:
	var weapon := _find_weapon()
	if weapon != null:
		weapon.fired.connect(_on_weapon_fired)
	else:
		push_warning("%s: không nằm dưới node Weapon nào → không biết khi nào bắn" % name)


func _find_weapon() -> Weapon:
	var node := get_parent()
	while node != null and not (node is Weapon):
		node = node.get_parent()
	return node as Weapon


func _on_weapon_fired(from: Vector3, to: Vector3, _collider: Object) -> void:
	_shot_count += 1
	if tracer_scene == null or (_shot_count - 1) % tracer_every != 0:   # phát đầu tiên luôn có vệt
		return
	if from.distance_to(to) < min_distance:
		return
	var tracer := tracer_scene.instantiate() as Tracer
	tracer.speed = speed
	tracer.length = length
	var world := get_tree().current_scene if get_tree().current_scene != null else get_tree().root
	world.add_child(tracer)
	tracer.launch(from, to)