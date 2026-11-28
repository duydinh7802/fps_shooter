class_name AimCorrectionModifier
extends SkeletonModifier3D
## Chỉnh nòng: xoay thêm cột sống một chút để NÒNG SÚNG chĩa đúng hướng đạn bay
## (cùng công thức với Weapon._shot_direction). Chạy SAU SpineTwist + Lean, TRƯỚC IK tay trái
## → tay trái vẫn bám ốp súng ở vị trí mới.
##
## Vì sao cần: clip ngắm Mixamo làm cho súng khác (lệch khoảng 5°), clip đi ngang xoay hông theo nhịp bước,
## SpineTwist chỉ xoay NGỰC về hướng chuột chứ không biết súng nằm lệch bên vai phải.

## Nhân vật gán mỗi frame (giống Weapon)
var aim_point := Vector3.ZERO      ## điểm ngắm trong thế giới
var aim_at_point := false          ## true: chĩa thẳng vào điểm; false: chĩa NGANG theo hướng điểm
var weight := 0.0                  ## 0 = không chỉnh (súng hạ), 1 = chỉnh hết (đang ngắm)
var muzzle: Node3D:                ## node Muzzle của súng (nằm dưới một BoneAttachment3D)
	set(value):
		muzzle = value
		_find_attachment()

## Tỉ lệ góc chỉnh cho từng bone. Tổng = 1.0. Dồn nhiều lên ngực trên → lưng cong tự nhiên
@export var bone_weights := {&"Spine": 0.2, &"Chest": 0.3, &"UpperChest": 0.5}
@export_range(0.0, 90.0, 1.0) var max_angle := 40.0   ## độ. Chỉnh tối đa bấy nhiêu (điểm ngắm phía sau → để SpineTwist / xoay chân lo)
@export_range(1, 5) var iterations := 3                ## súng nằm lệch trục xoay → lặp vài lần cho khít
@export var min_distance := 0.6                        ## m. Điểm ngắm (tính ngang) gần nòng hơn thế thì không chỉnh, xa thêm 0.6 m thì chỉnh hết

var _bone_ids := {}
var _attachment: BoneAttachment3D
var _hand_bone := -1


func _ready() -> void:
	var skeleton := get_skeleton()
	for bone_name in bone_weights:
		_bone_ids[bone_name] = skeleton.find_bone(bone_name)


## Tìm BoneAttachment3D chứa súng → biết nòng gắn vào xương nào (RightHand)
func _find_attachment() -> void:
	_attachment = null
	var node: Node = muzzle
	while node != null and not (node is BoneAttachment3D):
		node = node.get_parent()
	_attachment = node as BoneAttachment3D
	var skeleton := get_skeleton()
	if _attachment != null and skeleton != null:
		_hand_bone = skeleton.find_bone(_attachment.bone_name)


func _process_modification() -> void:
	var skeleton := get_skeleton()
	if skeleton == null or muzzle == null or _attachment == null or _hand_bone < 0 or weight <= 0.001:
		return
	# Nòng so với xương tay: lấy từ cây node (không phụ thuộc lúc BoneAttachment cập nhật)
	var hand_to_muzzle := _attachment.global_transform.affine_inverse() * muzzle.global_transform
	var sk_xform := skeleton.global_transform
	var sk_inv := sk_xform.basis.inverse()
	var start := _muzzle_world(skeleton, sk_xform, hand_to_muzzle)
	var start_dir := (-start.basis.z).normalized()
	# Điểm ngắm sát nòng: chỉnh ít dần rồi thôi hẳn (không giật khi chuột lướt qua người)
	var near := Vector2(aim_point.x - start.origin.x, aim_point.z - start.origin.z).length()
	var amount := clampf(weight, 0.0, 1.0) * smoothstep(min_distance, min_distance + 0.6, near)
	if amount <= 0.001:
		return
	for i in iterations:
		var muzzle_now := _muzzle_world(skeleton, sk_xform, hand_to_muzzle)
		var dir := (-muzzle_now.basis.z).normalized()
		var wanted := _wanted_direction(skeleton, sk_xform, muzzle_now.origin, dir)
		if wanted == Vector3.ZERO:
			return
		var full := start_dir.angle_to(wanted)
		var limit := minf(1.0, deg_to_rad(max_angle) / full) if full > 0.0001 else 1.0
		var target := start_dir.slerp(wanted, amount * limit).normalized()   # chỉnh tối đa max_angle
		# 1. Xoay ngang (quanh trục đứng) cho nòng cùng hướng ngang với đích
		var flat := Vector3(dir.x, 0.0, dir.z)
		var target_flat := Vector3(target.x, 0.0, target.z)
		if flat.length_squared() < 0.0001 or target_flat.length_squared() < 0.0001:
			return
		var yaw := flat.signed_angle_to(target_flat, Vector3.UP)
		# 2. Ngẩng / chúc (quanh trục ngang bên phải nòng) cho khớp độ cao
		var pitch := asin(clampf(target.y, -1.0, 1.0)) - asin(clampf(dir.y, -1.0, 1.0))
		var side := flat.normalized().cross(Vector3.UP)   # quay dương quanh trục này = ngẩng nòng lên
		_rotate_spine(skeleton, (sk_inv * Vector3.UP).normalized(), yaw)
		_rotate_spine(skeleton, (sk_inv * side).normalized(), pitch)


## Vị trí + hướng của nòng trong thế giới, tính từ tư thế xương HIỆN TẠI (đã qua các modifier trước)
func _muzzle_world(skeleton: Skeleton3D, sk_xform: Transform3D, hand_to_muzzle: Transform3D) -> Transform3D:
	return sk_xform * skeleton.get_bone_global_pose(_hand_bone) * hand_to_muzzle


## Hướng nòng cần có SAU KHI xoay cột sống, để đường đạn (cùng công thức Weapon._shot_direction) đi qua aim_point.
## Súng nằm lệch bên vai phải: xoay quanh cột sống thì khoảng cách vuông góc h từ tâm xoay tới đường nòng
## KHÔNG đổi. Đường nòng mới phải đi qua đích → góc nòng = góc(tâm → đích) + asin(h / khoảng cách).
func _wanted_direction(skeleton: Skeleton3D, sk_xform: Transform3D, from: Vector3, dir: Vector3) -> Vector3:
	var pivot := _pivot(skeleton, sk_xform)
	var to_target := Vector2(aim_point.x - pivot.x, aim_point.z - pivot.z)
	var offset := Vector2(from.x - pivot.x, from.z - pivot.z)
	var dir2 := Vector2(dir.x, dir.z).normalized()
	var h := offset.cross(dir2)                      # khoảng cách có dấu từ tâm xoay tới đường nòng
	var r := to_target.length()
	if r < absf(h) + 0.05:
		return Vector3.ZERO
	var angle := to_target.angle() + asin(h / r)
	var pitch := 0.0                                 # aim_at_point = false: bắn NGANG
	if aim_at_point:
		var to := aim_point - from
		pitch = atan2(to.y, Vector2(to.x, to.z).length())
	return Vector3(cos(angle) * cos(pitch), sin(pitch), sin(angle) * cos(pitch)).normalized()


## Tâm xoay gần đúng: trung bình vị trí các bone cột sống theo tỉ lệ góc
func _pivot(skeleton: Skeleton3D, sk_xform: Transform3D) -> Vector3:
	var sum := Vector3.ZERO
	var total := 0.0
	for bone_name in bone_weights:
		var bone_id: int = _bone_ids.get(bone_name, -1)
		if bone_id < 0:
			continue
		sum += sk_xform * skeleton.get_bone_global_pose(bone_id).origin * bone_weights[bone_name]
		total += bone_weights[bone_name]
	return sum / total if total > 0.0 else sk_xform.origin


## Chia góc `angle` quanh trục `axis` (hệ skeleton) cho các bone cột sống
func _rotate_spine(skeleton: Skeleton3D, axis: Vector3, angle: float) -> void:
	if is_zero_approx(angle):
		return
	for bone_name in bone_weights:
		var bone_id: int = _bone_ids.get(bone_name, -1)
		if bone_id < 0:
			continue
		var bone_basis := skeleton.get_bone_global_pose(bone_id).basis.orthonormalized()
		var axis_in_bone := (bone_basis.inverse() * axis).normalized()
		var extra := Quaternion(axis_in_bone, angle * bone_weights[bone_name])
		skeleton.set_bone_pose_rotation(bone_id, skeleton.get_bone_pose_rotation(bone_id) * extra)
