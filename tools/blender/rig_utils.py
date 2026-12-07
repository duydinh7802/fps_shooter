"""Hàm dùng chung cho các script Blender trong tools/blender.

Các script khác import bằng:
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import rig_utils
"""

import re

import bpy
from mathutils import Vector

PREFIX_RE = re.compile(r"^[^:\"\[\]]+:")  # "swat:" / "mixamorig:" ở đầu tên

# Bone có nhiều con thì chĩa về con nào.
PREFERRED_CHILD = {
    "Hips": "Spine",
    "Spine2": "Neck",
    "LeftHand": "LeftHandMiddle1",
    "RightHand": "RightHandMiddle1",
}
# Bone không có con hợp lệ: giữ hướng của bone cha (con của Head là mắt, hàm).
NO_TARGET = {"Head"}


# Bone bị gộp vào bone cha: SkeletonProfileHumanoid của Godot không có chỗ cho chúng,
# để lại thì retarget đổi sai track của bone con (Neck1 làm Head gập xuống ~75°).
DISSOLVE = ("Neck1",)


def strip_prefix(name):
    return PREFIX_RE.sub("", name, count=1)


def up_axis(arm):
    """Trục đứng của thế giới (Z) đổi sang không gian armature (Mixamo: +Y)."""
    return (arm.matrix_world.to_3x3().inverted() @ Vector((0, 0, 1))).normalized()


def strip_bone_prefixes(arm):
    """Bỏ prefix ở tên bone. Blender tự đổi theo: đường dẫn keyframe, vertex group
    của mesh gắn vào armature. Trả về số bone đã đổi tên."""
    renamed = 0
    for b in arm.data.bones:
        new = strip_prefix(b.name)
        if new != b.name:
            b.name = new
            renamed += 1
    return renamed


def dissolve_bones(arm, names=DISSOLVE):
    """Xoá bone, con của nó nối thẳng vào bone cha. Weight của nó cộng vào bone cha
    (mesh skin vào armature). Animation phải bake lại sau đó. Trả về danh sách đã xoá."""
    present = [n for n in names if n in arm.data.bones]
    if not present:
        return []
    parent_of = {n: arm.data.bones[n].parent.name for n in present}
    for o in bpy.data.objects:
        if o.type != "MESH" or not any(m.type == "ARMATURE" and m.object == arm for m in o.modifiers):
            continue
        for n in present:
            src = o.vertex_groups.get(n)
            if src is None:
                continue
            dst = o.vertex_groups.get(parent_of[n]) or o.vertex_groups.new(name=parent_of[n])
            for v in o.data.vertices:
                for g in v.groups:
                    if g.group == src.index and g.weight > 0:
                        dst.add([v.index], g.weight, "ADD")
            o.vertex_groups.remove(src)
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    for n in present:
        eb = ebs[n]
        for c in eb.children:
            c.use_connect = False
            c.parent = eb.parent
        ebs.remove(eb)
    bpy.ops.object.mode_set(mode="OBJECT")
    return present


def aim_bones(arm):
    """Đặt tail mỗi bone vào head bone con, giữ roll gần như cũ. Chỉ đổi HƯỚNG bone,
    không đổi vị trí khớp (head), nên mesh đã skin không bị biến dạng ở rest pose.

    Lưu ý: nếu armature có animation, keyframe cũ tính theo hướng cũ sẽ sai,
    phải bake lại (xem normalize_skeleton.aim_bones_and_rebake).
    Trả về số bone đã chỉnh.
    """
    up = up_axis(arm)
    names = [b.name for b in arm.data.bones]  # thứ tự cha trước con
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    aimed = 0
    for n in names:
        eb = ebs[n]
        old_z = eb.z_axis.copy()
        length = eb.length
        target = None
        if n not in NO_TARGET:
            kids = {c.name: c for c in eb.children}
            want = PREFERRED_CHILD.get(n)
            if want in kids:
                target = kids[want].head.copy()
            elif len(kids) == 1:
                target = next(iter(kids.values())).head.copy()
        if target is not None and (target - eb.head).length > 1e-4:
            eb.tail = target
        elif eb.parent is not None:
            # Lá: kéo dài theo hướng bone cha, giữ độ dài cũ.
            d = eb.parent.vector.normalized()
            if n.endswith("ToeBase"):
                # Mũi chân nằm ngang, chĩa về trước (bỏ thành phần thẳng đứng).
                d = (d - d.project(up)).normalized()
            eb.tail = eb.head + d * length
        else:
            continue
        eb.align_roll(old_z)
        aimed += 1
    bpy.ops.object.mode_set(mode="OBJECT")
    return aimed


def save_blend(path):
    """Lưu .blend, không tạo file backup .blend1."""
    bpy.context.preferences.filepaths.save_version = 0
    bpy.ops.wm.save_as_mainfile(filepath=path, compress=False)
