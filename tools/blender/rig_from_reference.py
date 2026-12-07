"""Rig một mesh tĩnh (chưa có xương) bằng skeleton reference.

Ý tưởng:
  1. Nạp skeleton reference (armature chuẩn) và một model mẫu ĐÃ rig cùng skeleton
     (ví dụ default_swat.blend) để lấy weight (độ bám của da vào từng xương).
  2. Đặt khớp theo model mẫu (LẤY MẪU LÀM CHUẨN): với mỗi khớp chính (cột sống,
     vai, khuỷu, cổ tay, hông, gối, cổ chân, mũi chân), cắt ngang thân mẫu tại khớp,
     đo khớp nằm ở bao nhiêu % trong mặt cắt (vd khuỷu: 45% trước-sau, 50% trên-dưới),
     rồi đặt khớp mới vào đúng % đó trong mặt cắt của mesh mới. Vị trí DỌC theo
     chi dùng phép kéo giãn f (theo độ cao tay, sải tay, độ dạng chân).
     Khớp phụ (ngón tay, mắt, hàm) đi theo khớp chính gần nhất.
  3. Chỉnh lại hướng bone (giống skeleton reference).
  4. Kéo mesh mẫu theo khớp mới (mỗi đỉnh dời theo xương nó bám), rồi chép weight
     sang mesh mới theo bề mặt gần nhất (BVHTree, nội suy theo mặt).
     Giới hạn 4 xương / đỉnh (chuẩn Godot).
  5. Tổ chức giống model mẫu: Armature và mesh cùng trong "Collection", mesh là con
     của Armature với transform local = 0 (dữ liệu đỉnh nằm trong không gian armature).
  6. Gắn texture còn thiếu (tìm theo tên file trong --texture-dir), đổi normal map
     .exr sang .png cho nhẹ, nhúng hết vào .blend.

Yêu cầu: mesh mới đứng T-pose như model mẫu, nhìn về cùng hướng, đơn vị mét.

Chạy:
  blender -b --factory-startup --python-exit-code 1 -P rig_from_reference.py -- \
      <mesh.blend> <skeleton_reference.blend> <model_mẫu.blend> <output.blend> \
      [--texture-dir thư_mục_ảnh] [--work-dir thư_mục_tạm]
"""

import os
import statistics
import sys

import bpy
import numpy as np
from mathutils import Vector
from mathutils.bvhtree import BVHTree
from mathutils.interpolate import poly_3d_calc

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import rig_utils  # noqa: E402


# ---------------------------------------------------------------- tham số dòng lệnh
def parse_args():
    argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
    opts = {"--texture-dir": None, "--work-dir": None}
    pos, i = [], 0
    while i < len(argv):
        if argv[i] in opts:
            opts[argv[i]] = os.path.abspath(argv[i + 1])
            i += 2
        else:
            pos.append(os.path.abspath(argv[i]))
            i += 1
    if len(pos) != 4:
        raise SystemExit("Cách dùng: ... -- <mesh.blend> <skeleton_reference.blend> "
                         "<model_mẫu.blend> <output.blend> [--texture-dir DIR] [--work-dir DIR]")
    return (*pos, opts["--texture-dir"], opts["--work-dir"])


def append_objects(path, want):
    """Nạp object từ file .blend khác vào scene hiện tại."""
    with bpy.data.libraries.load(path, link=False) as (src, dst):
        dst.objects = [n for n in src.objects if want(n)]
    objs = [o for o in dst.objects if o is not None]
    for o in objs:
        bpy.context.scene.collection.objects.link(o)
    return objs


def world_verts(objs):
    pts = []
    for o in objs:
        W = o.matrix_world
        pts += [W @ v.co for v in o.data.vertices]
    return pts


# ---------------------------------------------------------------- đo cơ thể
def measure(pts, x_sh):
    """Các mốc của cơ thể T-pose (toạ độ thế giới, Z lên trên, mét)."""
    arm = [p for p in pts if 0.55 < abs(p.x) < 0.85]           # cẳng tay, chưa tới bàn tay
    legs = [p for p in pts if 0.25 < p.z < 0.6 and abs(p.x) < x_sh]
    return {
        "arm_z": statistics.median(p.z for p in arm),
        "span": max(abs(p.x) for p in pts),
        "leg_x": statistics.median(abs(p.x) for p in legs),
    }


def smoothstep(a, b, x):
    t = min(max((x - a) / (b - a), 0.0), 1.0)
    return t * t * (3 - 2 * t)


def make_warp(src, dst, x_sh, hip_z):
    """Phép kéo giãn thô f (cao/thấp, tay dài/ngắn, chân rộng/hẹp).
    Chỉ dùng cho vị trí DỌC theo chi; độ sâu/ngang do fit_joints đo theo mặt cắt."""
    sz = dst["arm_z"] / src["arm_z"]
    sx = (dst["span"] - x_sh) / (src["span"] - x_sh)
    slx = dst["leg_x"] / src["leg_x"]

    def f(p):
        ax = abs(p.x)
        s = 1.0 if p.x >= 0 else -1.0
        t_arm = smoothstep(x_sh - 0.05, x_sh + 0.15, ax)        # 0 ở thân, 1 ở tay
        t_leg = (1.0 - smoothstep(hip_z - 0.1, hip_z + 0.05, p.z)) * (1.0 - t_arm)
        x = ax + t_arm * max(0.0, ax - x_sh) * (sx - 1.0)
        x *= 1.0 + t_leg * (slx - 1.0)
        return Vector((s * x, p.y, p.z * sz))

    return f, dict(sz=sz, sx=sx, slx=slx)


# ---------------------------------------------------------------- đặt khớp theo mẫu
# Chỉ đo theo mặt cắt ở chỗ hình dáng 2 model tương đương nhau. Cổ, đầu, xương đòn
# KHÔNG đo (cổ áo cao, mũ, đệm vai làm mặt cắt khác hẳn), chúng đi theo Spine2.
SPINE = {"Hips", "Spine", "Spine1", "Spine2"}
ARM = {"LeftArm", "LeftForeArm", "LeftHand", "RightArm", "RightForeArm", "RightHand"}
LEG = {"LeftUpLeg", "LeftLeg", "LeftFoot", "LeftToeBase",
       "RightUpLeg", "RightLeg", "RightFoot", "RightToeBase"}
HALVES = (0.015, 0.03, 0.05)   # nửa bề dày lát cắt (m), nới dần nếu lát cắt quá thưa
MAX_FIX = 0.08                 # khớp lệch tối đa 8 cm so với phép kéo giãn thô
# Khớp mà lát cắt hay bị đồ đạc làm sai: lấy trung bình độ sửa của các khớp lân cận.
#   Spine1: ngang túi áo giáp.  LeftArm/RightArm: lát cắt ở vai xuyên cả hông áo giáp.
DERIVED = {
    "Spine1": ("Spine", "Spine2"),
    "LeftArm": ("Spine2", "LeftForeArm"),
    "RightArm": ("Spine2", "RightForeArm"),
}


def slice_box(P, name, at, half):
    """Hộp bao của lát cắt thân tại khớp `name`, vị trí `at` (thế giới).
    Trả về (trục cắt, 2 trục còn lại, min, max) hoặc None nếu lát cắt rỗng."""
    side = 1.0 if at.x >= 0 else -1.0
    if name in ARM:          # cắt vuông góc trục X (dọc cánh tay)
        axis, other = 0, (1, 2)
        m = (np.abs(P[:, 0] - at.x) < half) & (P[:, 0] * side > 0) \
            & (P[:, 2] > 1.2) & (P[:, 2] < 1.7)
    elif name in LEG:        # cắt vuông góc trục Z, chỉ một bên chân
        axis, other = 2, (0, 1)
        z = max(at.z, half)                                     # mũi chân nằm sát đất
        m = (np.abs(P[:, 2] - z) < half) & (P[:, 0] * side > 0) & (np.abs(P[:, 0]) < 0.35)
    else:                    # cột sống, cổ, đầu, xương đòn: cắt ngang, bỏ phần tay
        axis, other = 2, (0, 1)
        m = (np.abs(P[:, 2] - at.z) < half) & (np.abs(P[:, 0]) < 0.16)
    sel = P[m][:, other]
    if len(sel) < 8:
        return None
    return axis, other, sel.min(axis=0), sel.max(axis=0)


def is_anchor(n):
    return n in SPINE or n in ARM or n in LEG


def measure_fix(Ps, Pd, n, p, q):
    """Độ sửa (so với kéo giãn thô q) để khớp nằm cùng % trong mặt cắt như ở mẫu."""
    for half in HALVES:                                       # cùng bề dày cho cả 2 mesh
        bs, bd = slice_box(Ps, n, p, half), slice_box(Pd, n, q, half)
        if bs and bd:
            break
    else:
        return None, "KHÔNG cắt được, dùng kéo giãn thô"
    _axis, other, mn, mx = bs
    _, _, mn2, mx2 = bd
    r = (np.array([p[i] for i in other]) - mn) / np.maximum(mx - mn, 1e-6)
    fitted = q.copy()
    for k, i in enumerate(other):
        fitted[i] = mn2[k] + r[k] * (mx2[k] - mn2[k])
    return fitted - q, f"{tuple(round(float(x), 2) for x in r)}"


def fit_joints(arm, src_pts, dst_pts, f):
    """Vị trí khớp mới (thế giới) cho từng bone, lấy model mẫu làm chuẩn.

    Lượt 1: khớp chính đo được  -> độ sửa theo mặt cắt.
    Lượt 2: khớp DERIVED        -> trung bình độ sửa của 2 khớp lân cận.
    Lượt 3: dựng vị trí mới. Khớp chính = kéo giãn thô + độ sửa (tối đa MAX_FIX);
            khớp phụ đi theo khớp chính gần nhất phía trên.
    """
    A = arm.matrix_world
    Ps, Pd = np.array(src_pts), np.array(dst_pts)
    bones = list(arm.data.bones)                              # cha trước con
    old = {b.name: A @ b.head_local for b in bones}
    fixes, report = {}, []

    for b in bones:                                           # lượt 1
        n = b.name
        if is_anchor(n) and n not in DERIVED:
            fix, info = measure_fix(Ps, Pd, n, old[n], f(old[n]))
            fixes[n] = fix if fix is not None else Vector()
            report.append(f"{n} {info}")
    for n, (a, c) in DERIVED.items():                         # lượt 2
        fixes[n] = (fixes[a] + fixes[c]) / 2
        report.append(f"{n} = trung bình {a}, {c}")

    new = {}
    for b in bones:                                           # lượt 3
        n, p = b.name, old[b.name]
        if is_anchor(n):
            fix = fixes[n]
            if fix.length > MAX_FIX:                          # đo bất thường: chỉ sửa tối đa
                report.append(f"{n} sửa {fix.length*100:.1f}cm -> giới hạn {MAX_FIX*100:.0f}cm")
                fix = fix.normalized() * MAX_FIX
            new[n] = f(p) + fix
        else:
            anc = b.parent
            while anc and not is_anchor(anc.name):
                anc = anc.parent
            new[n] = f(p) + (new[anc.name] - f(old[anc.name])) if anc else f(p)
    # Ép đối xứng trái-phải (model T-pose đối xứng; đo 2 bên có thể lệch vài mm).
    for n, q in new.items():
        if n.startswith("Left") and "Right" + n[4:] in new:
            r = new["Right" + n[4:]]
            avg = Vector(((q.x - r.x) / 2, (q.y + r.y) / 2, (q.z + r.z) / 2))
            new[n] = avg
            new["Right" + n[4:]] = Vector((-avg.x, avg.y, avg.z))
        elif not n.startswith("Right") and abs(old[n].x) < 1e-4:
            q.x = 0.0                                         # bone ở giữa: x = 0 như mẫu
    report.append("độ sửa (cm): " + ", ".join(
        f"{n} {min(fixes[n].length, MAX_FIX)*100:.1f}" for n in fixes))
    return old, new, report


def warp_by_bones(obj, base, old_seg, new_seg):
    """Dời mỗi đỉnh của mesh mẫu theo các xương nó bám (trộn theo weight),
    để mesh mẫu khớp với vị trí khớp mới trước khi chép weight.
    base: toạ độ thế giới GỐC của các đỉnh (chưa kéo), nên gọi lại nhiều lần được."""
    names = {vg.index: vg.name for vg in obj.vertex_groups}
    Wi = obj.matrix_world.inverted()
    for v, p in zip(obj.data.vertices, base):
        d, tw = Vector(), 0.0
        for g in v.groups:
            seg = old_seg.get(names[g.group])
            if seg is None or g.weight <= 0:
                continue
            a, b = seg
            ab = b - a
            t = min(max((p - a).dot(ab) / max(ab.length_squared, 1e-9), 0.0), 1.0)
            na, nb = new_seg[names[g.group]]
            d += ((na - a) * (1 - t) + (nb - b) * t) * g.weight
            tw += g.weight
        if tw > 0:
            v.co = Wi @ (p + d / tw)


# ---------------------------------------------------------------- ngón tay
FINGERS = ("Thumb", "Index", "Middle", "Ring", "Pinky")
FINGER_PASSES = 1      # đo 1 lượt từ weight ban đầu (đo lại theo weight mới dễ dồn sai số)
DIGIT_MIN_W = 0.5      # đỉnh thuộc một ngón nếu tổng weight vào 3 đốt của ngón >= chừng này
SLICE_T = (0.004, 0.008, 0.012)   # nửa bề dày lát cắt dọc ngón (m)


def is_finger(n):
    return n.startswith(("LeftHand", "RightHand")) and any(k in n for k in FINGERS)


def digit_points(coords, weights, side, digit, segs=(1, 2, 3)):
    """Các đỉnh thuộc một ngón (vd side="Left", digit="Index"), theo các đốt segs."""
    names = [f"{side}Hand{digit}{i}" for i in segs]
    return [p for p, w in zip(coords, weights) if sum(w.get(n, 0.0) for n in names) >= DIGIT_MIN_W]


def digit_frame(pts, base):
    """Hệ trục riêng của ngón: d = trục dọc (PCA, chĩa từ gốc ra đầu ngón),
    e2 = hướng 'lên' vuông góc d, e1 = d x e2. tmin..tmax = đoạn ngón trên trục d.
    pts: chỉ đốt 2 + 3 (phần ngón tách rời); đốt 1 bám cả lòng bàn tay nên làm lệch trục."""
    P = np.array([tuple(p) for p in pts])
    c = P.mean(axis=0)
    _u, _s, vt = np.linalg.svd(P - c, full_matrices=False)
    d = Vector(vt[0])
    c = Vector(c)
    if (c - base).dot(d) < 0:
        d = -d
    up = Vector((0, 0, 1))
    e2 = (up - up.project(d)).normalized()
    e1 = d.cross(e2)
    t = [(p - c).dot(d) for p in pts]
    return c, d, e1, e2, min(t), max(t)


def digit_slice(pts, frame, t0):
    """Hộp bao (theo e1, e2) của lát cắt ngón tại vị trí t0 trên trục dọc."""
    c, d, e1, e2, _tmin, _tmax = frame
    for h in SLICE_T:
        sel = [p - c for p in pts if abs((p - c).dot(d) - t0) < h]
        if len(sel) >= 6:
            a = [q.dot(e1) for q in sel]
            b = [q.dot(e2) for q in sel]
            return (min(a), max(a)), (min(b), max(b))
    return None


def fit_fingers(src_coords, src_weights, src_heads, dst_coords, dst_weights, base_of, cur_heads):
    """Khớp ngón mới (thế giới), lấy ngón của model mẫu làm chuẩn:
    cùng % chiều dài ngón (tính từ knuckle tới đầu ngón), cùng % trong mặt cắt ngón.

    Riêng đốt 1:
      - Khớp gốc ngón (knuckle) nằm trong lòng bàn tay, trước đoạn ngón đo được ->
        đặt theo khớp đốt 2 mới, giữ nguyên khoảng cách knuckle -> đốt 2 như mẫu.
      - Thumb1 nằm trong lòng bàn tay, không có hình ngón để đo -> giữ nguyên.
    cur_heads: vị trí khớp hiện tại (sau bước đặt khớp chính)."""
    heads, report = {}, []
    for side in ("Left", "Right"):
        for digit in FINGERS:
            # Trục + chiều dài: đốt 2, 3. Mặt cắt: cả 3 đốt (để cắt được ở khớp gốc ngón).
            sp_axis = digit_points(src_coords, src_weights, side, digit, (2, 3))
            dp_axis = digit_points(dst_coords, dst_weights, side, digit, (2, 3))
            sp = digit_points(src_coords, src_weights, side, digit)
            dp = digit_points(dst_coords, dst_weights, side, digit)
            if min(len(sp_axis), len(dp_axis)) < 15:
                report.append(f"{side}{digit}: thiếu đỉnh ({len(sp_axis)}/{len(dp_axis)}), giữ nguyên")
                continue
            fs = digit_frame(sp_axis, base_of[side])
            fd = digit_frame(dp_axis, base_of[side])
            ratio = (fd[5] - fd[4]) / max(fs[5] - fs[4], 1e-6)
            if not 0.6 < ratio < 1.4:
                report.append(f"{side}{digit}: dài {ratio:.2f} lần mẫu, đo hỏng, giữ nguyên")
                continue
            for i in (1, 2, 3):
                n = f"{side}Hand{digit}{i}"
                if i == 1 and digit == "Thumb":
                    continue                                     # giữ nguyên
                if i == 1:
                    continue                                     # knuckle: đặt sau, theo đốt 2
                j = src_heads[n]
                cs, ds, e1s, e2s, tmin, tmax = fs
                cd, dd, e1d, e2d, tmin2, tmax2 = fd
                # Vị trí dọc ngón: chia tỉ lệ giữa 2 mốc chắc chắn là knuckle (theo bàn tay)
                # và đầu ngón (tmax, theo hình mesh). Ngón police dài hơn thì khớp giãn theo.
                k = f"{side}Hand{digit}1"
                tk_s = (src_heads[k] - cs).dot(ds)
                tk_d = (cur_heads[k] - cd).dot(dd)
                t = (j - cs).dot(ds)
                t2 = tk_d + (t - tk_s) * (tmax2 - tk_d) / max(tmax - tk_s, 1e-6)
                bs, bd = digit_slice(sp, fs, t), digit_slice(dp, fd, t2)
                if bs and bd:
                    a, b = (j - cs).dot(e1s), (j - cs).dot(e2s)
                    ra = (a - bs[0][0]) / max(bs[0][1] - bs[0][0], 1e-6)
                    rb = (b - bs[1][0]) / max(bs[1][1] - bs[1][0], 1e-6)
                    a2 = bd[0][0] + ra * (bd[0][1] - bd[0][0])
                    b2 = bd[1][0] + rb * (bd[1][1] - bd[1][0])
                else:                                            # lát cắt hỏng: nằm trên trục ngón
                    a2 = b2 = 0.0
                heads[n] = cd + dd * t2 + e1d * a2 + e2d * b2
            if digit != "Thumb":
                # Knuckle = khớp đốt 2 mới + (knuckle - đốt 2) hiện tại: giữ hình lòng bàn tay
                # của mẫu, chỉ dời theo ngón. (Kéo dài trục ngón ra sau thì sai số bị phóng to.)
                k, f2 = f"{side}Hand{digit}1", f"{side}Hand{digit}2"
                heads[k] = heads[f2] + (cur_heads[k] - cur_heads[f2])
            report.append(f"{side}{digit} dài {(fs[5]-fs[4])*100:.1f}->{(fd[5]-fd[4])*100:.1f}cm")
    # Đối xứng trái-phải.
    for n in list(heads):
        m = "Right" + n[4:] if n.startswith("Left") else None
        if m and m in heads:
            q, r = heads[n], heads[m]
            avg = Vector(((q.x - r.x) / 2, (q.y + r.y) / 2, (q.z + r.z) / 2))
            heads[n], heads[m] = avg, Vector((-avg.x, avg.y, avg.z))
    return heads, report


def vertex_weights(obj):
    names = {vg.index: vg.name for vg in obj.vertex_groups}
    return [{names[g.group]: g.weight for g in v.groups if g.weight > 0} for v in obj.data.vertices]


def apply_heads(arm, heads):
    """Đặt head các bone (thế giới) rồi chỉnh lại hướng bone."""
    Ai = arm.matrix_world.inverted()
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    ebs = arm.data.edit_bones
    # Bone "connected": đầu bone con dính vào đuôi bone cha, dời cái này kéo theo cái kia.
    # Tạm tách ra để đặt từng khớp độc lập (aim_bones sau đó nối đuôi về đúng đầu con).
    for n in heads:
        ebs[n].use_connect = False
        for c in ebs[n].children:
            c.use_connect = False
    for b in arm.data.bones:                     # cha trước con
        if b.name not in heads:
            continue
        eb = ebs[b.name]
        old_z = eb.z_axis.copy()
        vec = eb.tail - eb.head
        eb.head = Ai @ heads[b.name]
        eb.tail = eb.head + vec
        eb.align_roll(old_z)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig_utils.aim_bones(arm)


# ---------------------------------------------------------------- weight
def transfer_weights(source, target, max_influences=4):
    """Chép weight theo bề mặt gần nhất.

    Với mỗi đỉnh của target: tìm điểm gần nhất trên bề mặt source (BVHTree),
    lấy weight các đỉnh của mặt đó, trộn theo vị trí điểm trong mặt
    (poly_3d_calc). Giữ max_influences xương mạnh nhất rồi chuẩn hoá tổng = 1.
    """
    Ws, Wt = source.matrix_world, target.matrix_world
    src_co = [Ws @ v.co for v in source.data.vertices]
    polys = [tuple(p.vertices) for p in source.data.polygons]
    bvh = BVHTree.FromPolygons(src_co, polys)
    src_names = {vg.index: vg.name for vg in source.vertex_groups}
    src_w = [{src_names[g.group]: g.weight for g in v.groups if g.weight > 0}
             for v in source.data.vertices]

    groups = {}
    dists = []
    for v in target.data.vertices:
        p = Wt @ v.co
        hit, _n, idx, dist = bvh.find_nearest(p)
        dists.append(dist)
        corners = polys[idx]
        bary = poly_3d_calc([src_co[i] for i in corners], hit)
        acc = {}
        for i, b in zip(corners, bary):
            for name, w in src_w[i].items():
                acc[name] = acc.get(name, 0.0) + w * b
        top = sorted(acc.items(), key=lambda kv: kv[1], reverse=True)[:max_influences]
        total = sum(w for _, w in top) or 1.0
        for name, w in top:
            if w / total < 1e-3:
                continue
            vg = groups.get(name) or target.vertex_groups.get(name) or target.vertex_groups.new(name=name)
            groups[name] = vg
            vg.add([v.index], w / total, "REPLACE")
    dists.sort()
    return len(groups), (dists[len(dists) // 2], dists[-1])


# ---------------------------------------------------------------- texture
def fix_textures(tex_dir, work_dir):
    """Gắn lại ảnh bị mất theo tên file, đổi .exr -> .png, rồi nhúng hết."""
    report = []
    for img in list(bpy.data.images):
        if img.source != "FILE" or img.packed_file:
            continue
        if not os.path.isfile(bpy.path.abspath(img.filepath)) and tex_dir:
            # Windows path "..\..\a.png": basename của Linux không tách "\", nên tự tách.
            name = bpy.path.abspath(img.filepath).replace("\\", "/").split("/")[-1]
            cand = os.path.join(tex_dir, name)
            if os.path.isfile(cand):
                img.filepath = cand
                img.reload()
        if not os.path.isfile(bpy.path.abspath(img.filepath)):
            report.append(f"THIẾU {img.name}")
            continue
        if img.filepath.lower().endswith(".exr") and work_dir:
            png = os.path.join(work_dir, os.path.splitext(os.path.basename(img.filepath))[0] + ".png")
            img.reload()
            w, h = img.size
            px = np.empty(w * h * 4, dtype=np.float32)
            img.pixels.foreach_get(px)
            lo, hi = float(px.min()), float(px.max())
            np.clip(px, 0.0, 1.0, out=px)
            # Ảnh mới kiểu 8-bit (float_buffer=False) nên PNG lưu ra là 8-bit, nhẹ.
            new = bpy.data.images.new(img.name.rsplit(".", 1)[0] + ".png", w, h,
                                      alpha=False, float_buffer=False)
            new.colorspace_settings.name = img.colorspace_settings.name
            new.pixels.foreach_set(px)
            new.filepath_raw = png
            new.file_format = "PNG"
            new.save()                                           # ghi PNG ra thư mục tạm
            img.user_remap(new)                                  # material dùng ảnh mới
            report.append(f"{img.name}: exr -> png 8-bit (giá trị gốc {lo:.2f}..{hi:.2f})")
            img = new
        img.pack()
        report.append(f"nhúng {os.path.basename(img.filepath)} {tuple(img.size)}")
    return report


# ---------------------------------------------------------------- chính
def main():
    mesh_path, skel_path, sample_path, out_path, tex_dir, work_dir = parse_args()
    if work_dir:
        os.makedirs(work_dir, exist_ok=True)

    bpy.ops.wm.open_mainfile(filepath=mesh_path, load_ui=False)
    targets = [o for o in bpy.data.objects if o.type == "MESH"]
    if not targets:
        raise SystemExit("File không có mesh")
    if any(o.type == "ARMATURE" for o in bpy.data.objects):
        raise SystemExit("File đã có armature, không rig lại")
    for o in list(bpy.data.objects):            # bỏ camera, đèn, empty
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)

    arm = append_objects(skel_path, lambda n: True)
    arm = [o for o in arm if o.type == "ARMATURE"][0]
    samples = append_objects(sample_path, lambda n: True)
    sample_meshes = [o for o in samples if o.type == "MESH"]
    bpy.context.view_layer.update()
    for o in sample_meshes:                     # tách khỏi armature mẫu, giữ vị trí thế giới
        W = o.matrix_world.copy()
        o.parent = None
        o.matrix_world = W
    for o in samples:                           # armature của model mẫu không cần
        if o.type != "MESH":
            bpy.data.objects.remove(o, do_unlink=True)

    A = arm.matrix_world
    bones = arm.data.bones
    x_sh = abs((A @ bones["LeftArm"].head_local).x)
    hip_z = (A @ bones["LeftUpLeg"].head_local).z

    src_pts, dst_pts = world_verts(sample_meshes), world_verts(targets)
    src_m, dst_m = measure(src_pts, x_sh), measure(dst_pts, x_sh)
    f, info = make_warp(src_m, dst_m, x_sh, hip_z)
    print("[rig] mốc mẫu ", {k: round(v, 3) for k, v in src_m.items()})
    print("[rig] mốc mới ", {k: round(v, 3) for k, v in dst_m.items()})
    print("[rig] kéo giãn", {k: round(v, 3) for k, v in info.items()})

    # 1. Đặt khớp theo mẫu, rồi chỉnh hướng bone.
    old_head, new_head, report = fit_joints(arm, src_pts, dst_pts, f)
    print("[rig] khớp (% trong mặt cắt):", "; ".join(report))
    old_seg = {b.name: (A @ b.head_local, A @ b.tail_local) for b in bones}
    Ai = A.inverted()
    bpy.context.view_layer.objects.active = arm
    bpy.ops.object.mode_set(mode="EDIT")
    for eb in arm.data.edit_bones:
        old_z = eb.z_axis.copy()
        vec = eb.tail - eb.head
        eb.head = Ai @ new_head[eb.name]
        eb.tail = eb.head + vec
        eb.align_roll(old_z)
    bpy.ops.object.mode_set(mode="OBJECT")
    rig_utils.aim_bones(arm)                    # hướng bone chuẩn như skeleton reference
    new_seg = {b.name: (A @ b.head_local, A @ b.tail_local) for b in bones}
    moved = sorted(((new_seg[n][0] - old_seg[n][0]).length, n) for n in new_seg)[-3:]
    print("[rig] khớp dời nhiều nhất:", [(n, f"{d*100:.1f} cm") for d, n in moved])

    # 2. Gộp mesh mẫu thành một nguồn weight, kéo theo khớp mới.
    for o in sample_meshes:
        o.data = o.data.copy()
        for m in list(o.modifiers):
            o.modifiers.remove(m)
    bpy.ops.object.select_all(action="DESELECT")
    for o in sample_meshes:
        o.select_set(True)
    bpy.context.view_layer.objects.active = sample_meshes[0]
    if len(sample_meshes) > 1:
        bpy.ops.object.join()
    source = bpy.context.view_layer.objects.active
    base = [source.matrix_world @ v.co for v in source.data.vertices]
    warp_by_bones(source, base, old_seg, new_seg)
    src_empty = sum(1 for v in source.data.vertices if not v.groups)
    print(f"[rig] nguồn weight: {len(source.data.vertices)} đỉnh, "
          f"{len(source.vertex_groups)} group, {src_empty} đỉnh không weight")

    # 3. Chép weight, rồi đặt khớp ngón tay theo ngón của mesh mới.
    for t in targets:
        transfer_weights(source, t)
    src_weights = vertex_weights(source)                      # weight gốc của model mẫu
    src_heads = {n: seg[0] for n, seg in old_seg.items()}     # khớp gốc của skeleton reference
    base_of = {s: old_seg[f"{s}Hand"][0] for s in ("Left", "Right")}
    for it in range(FINGER_PASSES):
        dst_coords = [t.matrix_world @ v.co for t in targets for v in t.data.vertices]
        dst_weights = [w for t in targets for w in vertex_weights(t)]
        cur = {b.name: A @ b.head_local for b in bones}
        heads, report = fit_fingers(base, src_weights, src_heads, dst_coords, dst_weights,
                                    base_of, cur)
        if it == 0:
            print("[rig] ngón tay:", "; ".join(report))
        moved = max((heads[n] - (A @ bones[n].head_local)).length for n in heads) if heads else 0
        print(f"[rig] ngón tay lượt {it + 1}: đặt {len(heads)} khớp, dời nhiều nhất {moved*100:.2f} cm")
        apply_heads(arm, heads)
        new_seg = {b.name: (A @ b.head_local, A @ b.tail_local) for b in bones}
        warp_by_bones(source, base, old_seg, new_seg)
        for t in targets:
            t.vertex_groups.clear()
            transfer_weights(source, t)

    # 4. Gắn mesh mới vào armature giống model mẫu.
    coll = targets[0].users_collection[0]
    for t in targets:
        used, far = len(t.vertex_groups), None
        hit_d = []
        bvh = BVHTree.FromPolygons([source.matrix_world @ v.co for v in source.data.vertices],
                                   [tuple(p.vertices) for p in source.data.polygons])
        for v in t.data.vertices:
            hit_d.append(bvh.find_nearest(t.matrix_world @ v.co)[3])
        hit_d.sort()
        far = (hit_d[len(hit_d) // 2], hit_d[-1])
        W = t.matrix_world.copy()
        t.parent = arm
        t.matrix_parent_inverse.identity()
        t.data.transform(Ai @ W)                # đỉnh sang không gian armature (như mẫu)
        t.matrix_basis.identity()               # transform local = 0, scale 1
        mod = t.modifiers.new("Armature", "ARMATURE")
        mod.object = arm
        print(f"[rig] {t.name}: {len(t.data.vertices)} đỉnh, {used} xương dùng, "
              f"khoảng cách tới mesh mẫu: trung vị {far[0]*100:.1f} cm, xa nhất {far[1]*100:.1f} cm")
    if coll not in arm.users_collection:        # Armature vào cùng collection với mesh
        coll.objects.link(arm)
    for c in list(arm.users_collection):
        if c is not coll:
            c.objects.unlink(arm)

    bpy.data.objects.remove(source, do_unlink=True)
    arm.name = "Armature"
    arm.data.name = "Armature"

    # 5. Texture.
    for line in fix_textures(tex_dir, work_dir):
        print("[rig] texture:", line)
    bpy.data.orphans_purge(do_local_ids=True, do_linked_ids=True, do_recursive=True)

    rig_utils.save_blend(out_path)
    print(f"[rig] -> {out_path}")


main()
