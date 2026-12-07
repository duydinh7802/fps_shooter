"""Chuẩn hoá một animation Mixamo (FBX) thành .blend sạch cho Godot.

Việc script làm:
  1. Import FBX vào một scene trống, bật Automatic Bone Orientation để bone
     chĩa đúng hướng (không bị dựng đứng hết lên).
  2. Xoá mọi object không phải Armature (các Empty *_End, mesh nếu có).
  3. Bỏ prefix "xxx:" ở tên bone (swat:Hips -> Hips, mixamorig:Spine -> Spine).
     Đổi tên bone thì Blender tự sửa đường dẫn keyframe; script vẫn kiểm tra lại
     và sửa nốt phần còn sót (đường dẫn fcurve, tên nhóm fcurve).
  4. Đổi tên Armature, action theo tên file đầu ra.
  5. Dọn dữ liệu thừa (mesh, material, action rác) rồi lưu .blend.

Chạy (không cần mở Blender):
  blender -b --factory-startup --python-exit-code 1 -P normalize_skeleton.py -- <input.fbx> <output.blend>

Ví dụ:
  blender -b --factory-startup --python-exit-code 1 -P tools/blender/normalize_skeleton.py -- \
      "C:/Users/User/Downloads/Walking (1).fbx" assets/animation/humanoid/walk_forward.blend
"""

import os
import re
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rig_utils  # noqa: E402  (hàm dùng chung: bỏ prefix, chỉnh hướng bone)

strip_prefix = rig_utils.strip_prefix


def action_fcurves(action, slot=None):
    """Lấy fcurve của action, chạy được cả Blender 4.4+ (layered action) lẫn bản cũ."""
    if hasattr(action, "layers") and len(action.layers) > 0:
        curves = []
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    if slot is None or bag.slot == slot:
                        curves.extend(bag.fcurves)
        return curves
    return list(getattr(action, "fcurves", []))


def action_groups(action):
    if hasattr(action, "layers") and len(action.layers) > 0:
        groups = []
        for layer in action.layers:
            for strip in layer.strips:
                for bag in strip.channelbags:
                    groups.extend(bag.groups)
        return groups
    return list(getattr(action, "groups", []))


def aim_bones_and_rebake(arm, action, start, end):
    """Đặt tail mỗi bone vào head của bone con, giữ roll gần như cũ.

    Đổi rest pose thì keyframe cũ (tính theo rest cũ) sẽ sai, nên:
      1. Ghi lại pose (không gian armature) của mọi bone ở mọi frame.
      2. Sửa bone trong Edit Mode (gộp bone thừa như Neck1, chỉnh hướng).
      3. Giữ PHẦN BIẾN DẠNG so với rest (không giữ ma trận pose cũ, vì nó mang
         hướng bone cũ): pose_mới = pose_cũ @ rest_cũ^-1 @ rest_mới.
      4. basis = (pose_mới_cha @ rest_cha^-1 @ rest)^-1 @ pose_mới, ghi key mới.
    Kết quả: khớp và hướng xoay y hệt trước khi sửa, location các bone (trừ Hips) ~ 0.
    """
    sc = bpy.context.scene
    poses = {}
    for f in range(start, end + 1):
        sc.frame_set(f)
        poses[f] = {pb.name: pb.matrix.copy() for pb in arm.pose.bones}
    old_rest = {b.name: b.matrix_local.copy() for b in arm.data.bones}

    removed = rig_utils.dissolve_bones(arm)   # bone Godot không map được (Neck1)
    if removed:
        print(f"[normalize] gộp bone {removed} vào bone cha")
    names = [b.name for b in arm.data.bones]  # thứ tự cha trước con
    aimed = rig_utils.aim_bones(arm)
    new_rest = {b.name: b.matrix_local.copy() for b in arm.data.bones}
    delta = {n: old_rest[n].inverted() @ new_rest[n] for n in names}
    for f in poses:
        poses[f] = {n: poses[f][n] @ delta[n] for n in names}

    # Xoá key cũ rồi bake lại theo rest mới.
    for layer in getattr(action, "layers", []):
        for strip in layer.strips:
            for bag in strip.channelbags:
                for fc in list(bag.fcurves):
                    bag.fcurves.remove(fc)
    for f in range(start, end + 1):
        for n in names:
            pb = arm.pose.bones[n]
            rest = pb.bone.matrix_local
            if pb.parent is None:
                basis = rest.inverted() @ poses[f][n]
            else:
                p = pb.parent
                basis = (poses[f][p.name] @ p.bone.matrix_local.inverted() @ rest).inverted() @ poses[f][n]
            loc, rot, scale = basis.decompose()
            if f > start:
                rot.make_compatible(prev[n])  # tránh quaternion lật dấu giữa 2 frame
            pb.rotation_mode = "QUATERNION"
            pb.location, pb.rotation_quaternion, pb.scale = loc, rot, scale
            for prop in ("location", "rotation_quaternion", "scale"):
                pb.keyframe_insert(prop, frame=f, group=n)
        prev = {pb.name: pb.rotation_quaternion.copy() for pb in arm.pose.bones}
    return aimed


def main():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    if len(argv) != 2:
        raise SystemExit("Cách dùng: ... -- <input.fbx> <output.blend>")
    src, dst = (os.path.abspath(p) for p in argv)
    name = os.path.splitext(os.path.basename(dst))[0]

    bpy.ops.wm.read_factory_settings(use_empty=True)
    # automatic_bone_orientation: FBX không lưu hướng bone, mặc định Blender dựng mọi
    #   bone đứng thẳng theo trục Y. Bật lên thì mỗi bone chĩa về bone con của nó
    #   (chân chĩa xuống, tay chĩa ra ngoài). Blender tự đổi keyframe cho khớp,
    #   nên chuyển động không đổi.
    # ignore_leaf_bones: bỏ các bone/empty "_End" (đầu ngón, đỉnh đầu) mà Mixamo thêm vào.
    bpy.ops.import_scene.fbx(
        filepath=src,
        automatic_bone_orientation=True,
        ignore_leaf_bones=True,
    )

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit(f"Cần đúng 1 Armature trong FBX, tìm thấy {len(arms)}")
    arm = arms[0]

    # 1. Xoá phần dư: mọi object khác armature.
    removed = [o.name for o in bpy.data.objects if o != arm]
    for o in list(bpy.data.objects):
        if o != arm:
            bpy.data.objects.remove(o, do_unlink=True)

    # 2. Bỏ prefix tên bone (Blender tự đổi đường dẫn keyframe của armature).
    renamed = rig_utils.strip_bone_prefixes(arm)

    # 3. Kiểm tra / sửa nốt đường dẫn keyframe và nhóm còn prefix.
    ad = arm.animation_data
    if ad is None or ad.action is None:
        raise SystemExit("FBX không có animation")
    action = ad.action
    fixed = 0
    for fc in action_fcurves(action):
        new_path = re.sub(r'pose\.bones\["[^"\]:]+:', 'pose.bones["', fc.data_path)
        if new_path != fc.data_path:
            fc.data_path = new_path
            fixed += 1
    for g in action_groups(action):
        g.name = strip_prefix(g.name)

    # 4. Đặt tên gọn. Godot lấy tên action làm tên clip.
    action.name = name
    arm.name = "Armature"
    arm.data.name = "Armature"
    if hasattr(ad, "action_slot") and ad.action_slot is not None:
        ad.action_slot.name_display = "Armature"

    # Khoảng frame của scene khớp với action.
    start, end = (int(round(v)) for v in action.frame_range)
    sc = bpy.context.scene
    sc.frame_start, sc.frame_end = start, end

    # 5. Cho bone chĩa đúng vào bone con, rồi bake lại keyframe giữ nguyên chuyển động.
    aimed = aim_bones_and_rebake(arm, action, start, end)

    # 6. Dọn data không còn dùng (mesh, material, action rác của FBX).
    for a in list(bpy.data.actions):
        if a != action:
            bpy.data.actions.remove(a)
    action.use_fake_user = True
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)

    # Kiểm tra cuối: không bone / keyframe nào còn dấu ":".
    bad_bones = [b.name for b in arm.data.bones if ":" in b.name]
    bad_paths = [fc.data_path for fc in action_fcurves(action) if ":" in fc.data_path]
    if bad_bones or bad_paths:
        raise SystemExit(f"Còn prefix: bones={bad_bones[:5]} paths={bad_paths[:5]}")

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    rig_utils.save_blend(dst)

    print(f"[normalize] {os.path.basename(src)} -> {dst}")
    print(f"[normalize] xoá {len(removed)} object dư, đổi tên {renamed} bone, "
          f"sửa thêm {fixed} đường dẫn keyframe, chỉnh hướng {aimed} bone")
    print(f"[normalize] action '{action.name}' frame {start}-{end}, "
          f"{len(arm.data.bones)} bone, {len(action_fcurves(action))} fcurve")


main()
