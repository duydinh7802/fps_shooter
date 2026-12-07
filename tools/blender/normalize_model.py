"""Chuẩn hoá một MODEL nhân vật đã rig (mesh + armature) cho Godot.

Khác normalize_skeleton.py (dành cho file animation, xoá hết mesh), script này
GIỮ mesh đã skin vào armature.

Việc script làm:
  1. Mở .blend (hoặc import .fbx với Automatic Bone Orientation).
  2. Xoá phần không dùng: empty, camera, đèn, mesh không gắn vào armature,
     animation/pose còn sót, material/ảnh không ai dùng.
  3. Bỏ prefix "xxx:" ở tên bone và vertex group (swat:Hips -> Hips).
  4. Gộp bone Godot không map được (Neck1) vào bone cha.
     Cho bone chĩa vào bone con (giống hệt các file animation đã chuẩn hoá),
     nên rest pose của model và của animation khớp nhau.
  5. Nhúng (pack) texture vào .blend, để Godot import có đủ texture.
  6. Lưu model. Nếu có --skeleton-out thì lưu thêm một file CHỈ có armature
     (skeleton reference) để rig các model khác.

Chạy:
  blender -b --factory-startup --python-exit-code 1 -P normalize_model.py -- \
      <input.blend|.fbx> <output.blend> [--skeleton-out skeleton_reference.blend]
"""

import os
import sys

import bpy

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rig_utils  # noqa: E402


def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    skel = None
    if "--skeleton-out" in argv:
        i = argv.index("--skeleton-out")
        skel = os.path.abspath(argv[i + 1])
        del argv[i:i + 2]
    if len(argv) != 2:
        raise SystemExit("Cách dùng: ... -- <input.blend|.fbx> <output.blend> "
                         "[--skeleton-out skeleton_reference.blend]")
    return os.path.abspath(argv[0]), os.path.abspath(argv[1]), skel


def load(src):
    if src.lower().endswith(".blend"):
        bpy.ops.wm.open_mainfile(filepath=src, load_ui=False)
    else:
        bpy.ops.wm.read_factory_settings(use_empty=True)
        bpy.ops.import_scene.fbx(filepath=src, automatic_bone_orientation=True,
                                 ignore_leaf_bones=True)


def skinned_to(obj, arm):
    return obj.type == "MESH" and any(
        m.type == "ARMATURE" and m.object == arm for m in obj.modifiers)


def evaluated_verts(meshes):
    dg = bpy.context.evaluated_depsgraph_get()
    out = {}
    for o in meshes:
        ev = o.evaluated_get(dg)
        out[o.name] = [ev.matrix_world @ v.co for v in ev.data.vertices]
    return out


def main():
    src, dst, skel_out = parse_args()
    load(src)

    arms = [o for o in bpy.data.objects if o.type == "ARMATURE"]
    if len(arms) != 1:
        raise SystemExit(f"Cần đúng 1 Armature, tìm thấy {len(arms)}")
    arm = arms[0]

    # 1. Xoá object không dùng.
    removed = []
    for o in list(bpy.data.objects):
        if o is arm or skinned_to(o, arm):
            continue
        removed.append(f"{o.name} ({o.type})")
        bpy.data.objects.remove(o, do_unlink=True)
    meshes = [o for o in bpy.data.objects if o.type == "MESH"]
    if not meshes:
        raise SystemExit("Không có mesh nào skin vào armature")

    # 2. Về rest pose, bỏ animation còn sót.
    arm.animation_data_clear()
    for pb in arm.pose.bones:
        pb.location = (0, 0, 0)
        pb.rotation_quaternion = (1, 0, 0, 0)
        pb.rotation_euler = (0, 0, 0)
        pb.scale = (1, 1, 1)
    for a in list(bpy.data.actions):
        bpy.data.actions.remove(a)
    before = evaluated_verts(meshes)

    # 3. Bỏ prefix: bone (Blender tự đổi vertex group theo) + vertex group còn sót.
    renamed = rig_utils.strip_bone_prefixes(arm)
    for o in meshes:
        for vg in o.vertex_groups:
            vg.name = rig_utils.strip_prefix(vg.name)

    # 4. Chỉnh hướng bone (chỉ đổi hướng, không đổi vị trí khớp).
    dissolved = rig_utils.dissolve_bones(arm)   # bone Godot không map được (Neck1), weight -> cha
    aimed = rig_utils.aim_bones(arm)

    # Kiểm tra: ở rest pose mesh không được xê dịch.
    after = evaluated_verts(meshes)
    moved = max((a - b).length for n in before for a, b in zip(before[n], after[n]))
    if moved > 1e-4:
        raise SystemExit(f"Mesh bị xê dịch {moved:.6f} m sau khi chỉnh bone")

    # 5. Đặt tên gọn, dọn data thừa, nhúng texture.
    arm.name = "Armature"
    arm.data.name = "Armature"
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
    missing = [i.name for i in bpy.data.images
               if i.source == "FILE" and not i.packed_file and not i.has_data]
    if missing:
        print(f"[model] CẢNH BÁO: không tìm thấy file ảnh: {missing}")
    bpy.ops.file.pack_all()

    os.makedirs(os.path.dirname(dst), exist_ok=True)
    rig_utils.save_blend(dst)
    imgs = [i.name for i in bpy.data.images if i.packed_file]
    print(f"[model] {os.path.basename(src)} -> {dst}")
    print(f"[model] xoá {len(removed)} object {removed}, đổi tên {renamed} bone, "
          f"gộp bone {dissolved}, chỉnh hướng {aimed} bone, mesh xê dịch {moved:.2e} m")
    print(f"[model] giữ mesh {[o.name for o in meshes]}, {len(arm.data.bones)} bone, "
          f"nhúng {len(imgs)} ảnh")

    # 6. Skeleton reference: chỉ giữ armature.
    if skel_out:
        for o in list(bpy.data.objects):
            if o is not arm:
                bpy.data.objects.remove(o, do_unlink=True)
        bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)
        os.makedirs(os.path.dirname(skel_out), exist_ok=True)
        rig_utils.save_blend(skel_out)
        print(f"[model] skeleton reference -> {skel_out} "
              f"({len(arm.data.bones)} bone, {len(bpy.data.objects)} object)")


main()
