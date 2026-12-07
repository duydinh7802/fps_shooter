"""Lật gương trái-phải một animation đã chuẩn hoá (vd turn_right_90 -> turn_left_90).

Logic mỗi frame:
  - Bone Left* lấy chuyển động của Right* (và ngược lại), bone giữa lấy của chính nó.
  - Lật qua mặt phẳng giữa người: S = đảo trục ngang (X của armature Mixamo).
  - Rest trái/phải không đối xứng hoàn toàn (roll khác), nên lật PHẦN CHUYỂN ĐỘNG
    so với rest rồi áp lên rest của bone đích:
        pose_đích = S @ (pose_nguồn @ rest_nguồn^-1) @ S @ rest_đích
  - Đổi pose (không gian armature) về basis local rồi ghi key.

Chạy:
  blender -b --factory-startup --python-exit-code 1 -P mirror_animation.py -- <input.blend> <output.blend>
"""

import os
import sys

import bpy
from mathutils import Matrix

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rig_utils  # noqa: E402


def mirror_name(n):
    if n.startswith("Left"):
        return "Right" + n[4:]
    if n.startswith("Right"):
        return "Left" + n[5:]
    return n


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 2:
        raise SystemExit("Cách dùng: ... -- <input.blend> <output.blend>")
    src, dst = (os.path.abspath(p) for p in argv)

    bpy.ops.wm.open_mainfile(filepath=src, load_ui=False)
    arm = next(o for o in bpy.data.objects if o.type == "ARMATURE")
    action = arm.animation_data.action
    sc = bpy.context.scene
    start, end = (int(round(v)) for v in action.frame_range)

    # Trục ngang của nhân vật trong không gian armature: hướng từ hông phải sang hông trái
    bones = arm.data.bones
    side = (bones["LeftUpLeg"].head_local - bones["RightUpLeg"].head_local).normalized()
    S = Matrix.Identity(3)                          # phép lật: I - 2·side·sideᵀ
    for i in range(3):
        for j in range(3):
            S[i][j] -= 2 * side[i] * side[j]
    S = S.to_4x4()

    names = [b.name for b in bones]                 # cha trước con
    rest = {n: bones[n].matrix_local.copy() for n in names}
    rest_inv = {n: m.inverted() for n, m in rest.items()}

    # Lượt 1: đọc pose gốc mọi frame.
    poses = {}
    for f in range(start, end + 1):
        sc.frame_set(f)
        poses[f] = {pb.name: pb.matrix.copy() for pb in arm.pose.bones}

    # Lượt 2: xoá key cũ, ghi pose đã lật.
    for layer in action.layers:
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in list(bag.fcurves):
                    bag.fcurves.remove(fc)
    prev = {}
    for f in range(start, end + 1):
        want = {}
        for n in names:
            m = mirror_name(n)
            want[n] = S @ (poses[f][m] @ rest_inv[m]) @ S @ rest[n]
        for n in names:
            pb = arm.pose.bones[n]
            if pb.parent is None:
                basis = rest_inv[n] @ want[n]
            else:
                p = pb.parent.name
                basis = (want[p] @ rest_inv[p] @ rest[n]).inverted() @ want[n]
            loc, rot, scale = basis.decompose()
            if n in prev:
                rot.make_compatible(prev[n])         # tránh quaternion lật dấu giữa 2 frame
            prev[n] = rot
            pb.rotation_mode = "QUATERNION"
            pb.location, pb.rotation_quaternion, pb.scale = loc, rot, scale
            for prop in ("location", "rotation_quaternion", "scale"):
                pb.keyframe_insert(prop, frame=f, group=n)

    action.name = os.path.splitext(os.path.basename(dst))[0]
    rig_utils.save_blend(dst)
    print(f"[mirror] {os.path.basename(src)} -> {dst} (action '{action.name}', frame {start}-{end})")


main()
