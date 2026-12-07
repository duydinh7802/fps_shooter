class_name HeadLookModifier
extends SkeletonModifier3D

## Góc quay đầu (rad) quanh trục đứng, Humanoid gán mỗi frame
var yaw := 0.0

## Bone được xoay và phần góc mỗi bone gánh (cổ ít, đầu nhiều)
@export var bones: Dictionary[StringName, float] = {&"Neck": 0.4, &"Head": 0.6}


func _process_modification() -> void:
	var skeleton := get_skeleton()
	if skeleton == null or is_zero_approx(yaw):
		return
	# Trục đứng của thế giới đổi sang không gian skeleton
	var up := (skeleton.global_basis.inverse() * Vector3.UP).normalized()
	for bone_name in bones:
		var idx := skeleton.find_bone(bone_name)
		if idx < 0:
			continue
		var pose := skeleton.get_bone_global_pose(idx)
		pose.basis = Basis(up, yaw * bones[bone_name]) * pose.basis
		skeleton.set_bone_global_pose(idx, pose)
