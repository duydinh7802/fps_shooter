"""Từ animation đi thẳng (đã chuẩn hoá), sinh các biến thể đi chéo / đi ngang.

Ý tưởng (cho mỗi frame):
  - Phần thân dưới (Hips -> Spine -> chân) xoay quanh trục đứng một góc `angle`
    theo hướng đi (right / left). Xoay cả vị trí Hips quanh trục đứng, nên nếu
    clip có root motion thì quỹ đạo cũng đổi hướng theo.
  - Bone COUNTER (mặc định Spine1) được xoay ngược lại, nên từ Spine1 trở lên
    (ngực, đầu, tay, súng) vẫn giữ nguyên hướng như clip gốc.
  => Chân bước về phía phải/trái, thân trên vẫn nhìn thẳng (dùng cho strafe 8 hướng).

Chiều "phải" được tính từ skeleton: right = RightUpLeg - LeftUpLeg (rest pose),
không đoán theo trục, nên chạy được với rig không phải Mixamo nếu tên bone giống.

Chạy:
  blender -b --factory-startup --python-exit-code 1 -P gen_walk_turn_poses.py -- \
      <base.blend> <thư_mục_ra> [--counter Spine1] [--angles 45,90] [--prefix walk_forward]

Ví dụ (tạo walk_forward_right_45/90, walk_forward_left_45/90):
  blender -b --factory-startup --python-exit-code 1 -P tools/blender/gen_walk_turn_poses.py -- \
      assets/animation/humanoid/walk_forward.blend assets/animation/humanoid
"""

import math
import os
import sys

import bpy
from mathutils import Matrix, Vector

ROOT_BONE = "Hips"
LEFT_LEG = "LeftUpLeg"
RIGHT_LEG = "RightUpLeg"


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    pos, opts = [], {"--counter": "Spine1", "--angles": "45,90", "--prefix": None}
    i = 0
    while i < len(argv):
        if argv[i] in opts:
            opts[argv[i]] = argv[i + 1]
            i += 2
        else:
            pos.append(argv[i])
            i += 1
    if len(pos) != 2:
        raise SystemExit("Cách dùng: ... -- <base.blend> <out_dir> [--counter Spine1] "
                         "[--angles 45,90] [--prefix walk_forward]")
    base, out_dir = (os.path.abspath(p) for p in pos)
    prefix = opts["--prefix"] or os.path.splitext(os.path.basename(base))[0]
    angles = [float(a) for a in opts["--angles"].split(",") if a.strip()]
    return base, out_dir, opts["--counter"], angles, prefix


def get_armature():
    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit(f"Cần đúng 1 Armature, tìm thấy {len(arms)}")
    return arms[0]


def up_axis_in_armature(arm):
    """Trục đứng của thế giới (Z) đổi sang không gian armature (Mixamo: +Y)."""
    return (arm.matrix_world.to_3x3().inverted() @ Vector((0, 0, 1))).normalized()


def signed_angle_for(arm, up, direction, degrees):
    """Góc (radian, có dấu) để hướng mặt thân dưới quay về phía `direction`."""
    bones = arm.data.bones
    right = bones[RIGHT_LEG].head_local - bones[LEFT_LEG].head_local
    right = (right - right.project(up)).normalized()
    forward = up.cross(right).normalized()
    a = math.radians(degrees)
    turned = Matrix.Rotation(a, 3, up) @ forward
    # Góc dương quay forward về phía right? Nếu không thì đổi dấu.
    toward_right = turned.dot(right) > 0
    if (direction == "right") != toward_right:
        a = -a
    return a


def chain_to(arm, bone_name):
    """Danh sách bone từ ROOT_BONE xuống tới bone_name (kể cả 2 đầu)."""
    pb = arm.pose.bones[bone_name]
    chain = []
    while pb is not None:
        chain.append(pb)
        if pb.name == ROOT_BONE:
            return list(reversed(chain))
        pb = pb.parent
    raise SystemExit(f"'{bone_name}' không nằm dưới '{ROOT_BONE}'")


def key_bone(pb, basis, frame, prev_quat):
    loc, quat, _scale = basis.decompose()
    if prev_quat is not None:
        quat.make_compatible(prev_quat)  # tránh quaternion lật dấu giữa 2 frame
    pb.location = loc
    pb.keyframe_insert("location", frame=frame, group=pb.name)
    if pb.rotation_mode == "QUATERNION":
        pb.rotation_quaternion = quat
        pb.keyframe_insert("rotation_quaternion", frame=frame, group=pb.name)
    else:
        pb.rotation_euler = quat.to_euler(pb.rotation_mode, pb.rotation_euler)
        pb.keyframe_insert("rotation_euler", frame=frame, group=pb.name)
    return quat


def make_variant(base, out_path, counter_name, direction, degrees):
    bpy.ops.wm.open_mainfile(filepath=base)
    arm = get_armature()
    action = arm.animation_data.action
    sc = bpy.context.scene
    start, end = (int(round(v)) for v in action.frame_range)

    up = up_axis_in_armature(arm)
    angle = signed_angle_for(arm, up, direction, degrees)
    R = Matrix.Rotation(angle, 4, up)

    chain = chain_to(arm, counter_name)  # Hips ... Spine, Spine1
    root, counter = chain[0], chain[-1]
    counter_parent = chain[-2]

    # Lượt 1: đọc pose gốc (không gian armature) của mọi frame trước khi sửa key.
    original = {}
    for f in range(start, end + 1):
        sc.frame_set(f)
        original[f] = (root.matrix.copy(), counter_parent.matrix.copy(), counter.matrix.copy())

    # Lượt 2: ghi key mới.
    root_rest_inv = root.bone.matrix_local.inverted()
    counter_rest_rel = counter_parent.bone.matrix_local.inverted() @ counter.bone.matrix_local
    q_root = q_counter = None
    for f in range(start, end + 1):
        m_root, m_parent, m_counter = original[f]

        # Thân dưới: xoay cả hướng lẫn vị trí Hips quanh trục đứng.
        new_root = R @ m_root
        q_root = key_bone(root, root_rest_inv @ new_root, f, q_root)

        # Các bone giữa Hips và Spine1 giữ key cũ, nên chúng cũng bị xoay R.
        new_parent = R @ m_parent
        # Spine1: vị trí đi theo thân dưới, hướng giữ như cũ.
        want = m_counter.copy()
        want.translation = (R @ m_counter).translation
        basis = (new_parent @ counter_rest_rel).inverted() @ want
        q_counter = key_bone(counter, basis, f, q_counter)

    name = os.path.splitext(os.path.basename(out_path))[0]
    action.name = name
    bpy.context.preferences.filepaths.save_version = 0  # không tạo file backup .blend1
    bpy.ops.wm.save_as_mainfile(filepath=out_path, compress=False)
    print(f"[turn] {name}: {direction} {degrees:g} deg (xoay {math.degrees(angle):+.0f} deg "
          f"quanh trục đứng), giữ thân trên từ '{counter_name}', frame {start}-{end}")


def main():
    base, out_dir, counter, angles, prefix = parse_args()
    os.makedirs(out_dir, exist_ok=True)
    for direction in ("right", "left"):
        for deg in angles:
            out = os.path.join(out_dir, f"{prefix}_{direction}_{deg:g}.blend")
            make_variant(base, out, counter, direction, deg)


main()
