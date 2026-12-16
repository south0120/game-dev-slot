"""
Blender 4.0 Procedural High-Detail Luxury Casino Slot Cabinet Builder
Run with:
    blender --background --python blender/build_slot_cabinet.py

Exports:
    - blender/slot_cabinet.blend  (editable Blender source scene)
    - assets/slot_cabinet.glb     (glTF 2.0 binary with Y-up matching WebGL scene)

Coordinate mapping helper:
    WebGL (wx, wy, wz) -> Blender (wx, -wz, wy)
    When exported with export_yup=True, Blender (x, y, z) maps back to WebGL (x, z, -y) = (wx, wy, wz).
"""

import math
import os
import bpy
import bmesh
from mathutils import Vector, Matrix

ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BLEND_OUT = os.path.join(ROOT_DIR, "blender", "slot_cabinet.blend")
GLB_OUT = os.path.join(ROOT_DIR, "assets", "slot_cabinet.glb")
os.makedirs(os.path.dirname(GLB_OUT), exist_ok=True)


def B(wx, wy, wz):
    """Convert WebGL (X right, Y up, Z front) -> Blender (X right, Y back, Z up)."""
    return Vector((wx, -wz, wy))


def clear_scene():
    bpy.ops.wm.read_factory_settings(use_empty=True)


def ensure_material(name, color, metallic=0.0, roughness=0.4):
    if name in bpy.data.materials:
        return bpy.data.materials[name]
    mat = bpy.data.materials.new(name=name)
    mat.use_nodes = True
    bsdf = mat.node_tree.nodes.get("Principled BSDF")
    if bsdf:
        bsdf.inputs["Base Color"].default_value = (*color, 1.0)
        bsdf.inputs["Metallic"].default_value = metallic
        bsdf.inputs["Roughness"].default_value = roughness
    return mat


def finalize_obj(obj, mat, bevel_width=0.0, bevel_segs=2, smooth=True):
    if obj.data.materials:
        obj.data.materials[0] = mat
    else:
        obj.data.materials.append(mat)

    if bevel_width > 0:
        mod = obj.modifiers.new(name="Bevel", type="BEVEL")
        mod.width = bevel_width
        mod.segments = bevel_segs
        mod.limit_method = "ANGLE"
        mod.angle_limit = math.radians(32)
        mod.harden_normals = False
        bpy.context.view_layer.objects.active = obj
        bpy.ops.object.modifier_apply(modifier=mod.name)

    if smooth:
        for poly in obj.data.polygons:
            poly.use_smooth = True
        # Blender 4.0 edge split / smooth by angle via weighted normal or sharp edges
        bm = bmesh.new()
        bm.from_mesh(obj.data)
        for e in bm.edges:
            if len(e.link_faces) == 2:
                ang = e.calc_face_angle(0.0)
                e.smooth = ang < math.radians(48)
        bm.to_mesh(obj.data)
        bm.free()

    # Generate clean box-projected UVs so procedural textures work seamlessly
    bm = bmesh.new()
    bm.from_mesh(obj.data)
    uv_layer = bm.loops.layers.uv.verify()
    for f in bm.faces:
        n = f.normal
        ax, ay, az = abs(n.x), abs(n.y), abs(n.z)
        for loop in f.loops:
            co = loop.vert.co
            if ax >= ay and ax >= az:
                u, v = co.y * 0.5, co.z * 0.5
            elif ay >= ax and ay >= az:
                u, v = co.x * 0.5, co.z * 0.5
            else:
                u, v = co.x * 0.5, co.y * 0.5
            loop[uv_layer].uv = (u, v)
    bm.to_mesh(obj.data)
    bm.free()
    obj.data.update()
    return obj


def add_box(name, center_w, size_w, rot_x_deg=0.0, rot_y_deg=0.0, rot_z_deg=0.0,
            mat=None, bevel=0.028, segs=2):
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    # Blender size: (sx, sz_webgl, sy_webgl)
    sx, sy, sz = size_w
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((sx, sz, sy)), verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()

    obj.location = B(*center_w)
    # Apply rotation in WebGL coords -> Blender Euler
    # WebGL +X rot = Blender +X rot; WebGL +Y rot = Blender +Z rot; WebGL +Z rot = Blender -Y rot
    obj.rotation_euler = (
        math.radians(rot_x_deg),
        math.radians(-rot_z_deg),
        math.radians(rot_y_deg),
    )
    bpy.context.view_layer.objects.active = obj
    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
    return finalize_obj(obj, mat, bevel_width=bevel, bevel_segs=segs)


def add_extruded_profile_x(name, profile_yz_webgl, x0, x1, mat, bevel=0.032, segs=3):
    """Extrude a 2D (wy, wz) silhouette along X from x0 to x1."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()

    v_left = [bm.verts.new(B(x0, wy, wz)) for (wy, wz) in profile_yz_webgl]
    v_right = [bm.verts.new(B(x1, wy, wz)) for (wy, wz) in profile_yz_webgl]
    bm.faces.new(list(reversed(v_left)))
    bm.faces.new(v_right)
    n = len(profile_yz_webgl)
    for i in range(n):
        j = (i + 1) % n
        bm.faces.new([v_left[i], v_left[j], v_right[j], v_right[i]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return finalize_obj(obj, mat, bevel_width=bevel, bevel_segs=segs)


def add_arch_extrude_z(name, rx, ry, thickness, y_base, z0, z1, segs_arc=24, mat=None, bevel=0.02):
    """Build a classic Las Vegas semicircular/elliptical top arch."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()

    pts = []
    # Outer arc from right (0) to left (pi)
    for i in range(segs_arc + 1):
        a = (i / segs_arc) * math.pi
        pts.append((math.cos(a) * rx, y_base + math.sin(a) * ry))
    # Inner arc back if thickness > 0, else solid dome
    if thickness > 0:
        for i in range(segs_arc, -1, -1):
            a = (i / segs_arc) * math.pi
            pts.append((math.cos(a) * (rx - thickness), y_base + math.sin(a) * (ry - thickness)))

    v_back = [bm.verts.new(B(wx, wy, z0)) for (wx, wy) in pts]
    v_front = [bm.verts.new(B(wx, wy, z1)) for (wx, wy) in pts]

    if thickness > 0:
        half = segs_arc + 1
        for i in range(segs_arc):
            o0, o1 = i, i + 1
            in0, in1 = len(pts) - 1 - i, len(pts) - 2 - i
            bm.faces.new([v_front[o0], v_front[o1], v_front[in1], v_front[in0]])
            bm.faces.new([v_back[o1], v_back[o0], v_back[in0], v_back[in1]])
    else:
        bm.faces.new(v_front)
        bm.faces.new(list(reversed(v_back)))

    m = len(pts)
    for i in range(m):
        j = (i + 1) % m
        bm.faces.new([v_back[i], v_back[j], v_front[j], v_front[i]])

    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return finalize_obj(obj, mat, bevel_width=bevel, bevel_segs=2)


def add_lathe_x(name, profile_xr, center_w, mat, segs=24):
    """Lathe a profile of (offset_x, radius) around the X axis."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()
    cx, cy, cz = center_w
    rings = []
    for (ox, rad) in profile_xr:
        r = max(0.002, rad)
        ring = []
        for s in range(segs):
            a = (s / segs) * math.tau
            wy = cy + math.sin(a) * r
            wz = cz + math.cos(a) * r
            ring.append(bm.verts.new(B(cx + ox, wy, wz)))
        rings.append(ring)
    for ri in range(len(rings) - 1):
        r0, r1 = rings[ri], rings[ri + 1]
        for s in range(segs):
            sn = (s + 1) % segs
            bm.faces.new([r0[s], r0[sn], r1[sn], r1[s]])
    bm.faces.new(list(reversed(rings[0])))
    bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return finalize_obj(obj, mat, bevel_width=0.0, smooth=True)


def add_swept_tube(name, spine_pts_w, radii, mat, segs=16, cap_ends=True):
    """Sweep a circular cross-section along a 3D WebGL-space spine curve."""
    mesh = bpy.data.meshes.new(name)
    obj = bpy.data.objects.new(name, mesh)
    bpy.context.collection.objects.link(obj)
    bm = bmesh.new()

    pts = [B(*p) for p in spine_pts_w]
    rings = []
    n = len(pts)
    for i, pt in enumerate(pts):
        if i == 0:
            tan = (pts[1] - pts[0]).normalized()
        elif i == n - 1:
            tan = (pts[-1] - pts[-2]).normalized()
        else:
            tan = (pts[i + 1] - pts[i - 1]).normalized()
        up = Vector((0, 0, 1)) if abs(tan.z) < 0.92 else Vector((1, 0, 0))
        side = tan.cross(up).normalized()
        normal = side.cross(tan).normalized()
        r = radii[i]
        ring = []
        for s in range(segs):
            a = (s / segs) * math.tau
            v = pt + (side * math.cos(a) + normal * math.sin(a)) * r
            ring.append(bm.verts.new(v))
        rings.append(ring)

    for i in range(n - 1):
        r0, r1 = rings[i], rings[i + 1]
        for s in range(segs):
            sn = (s + 1) % segs
            bm.faces.new([r0[s], r0[sn], r1[sn], r1[s]])
    if cap_ends:
        bm.faces.new(list(reversed(rings[0])))
        bm.faces.new(rings[-1])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh)
    bm.free()
    return finalize_obj(obj, mat, bevel_width=0.0, smooth=True)


def join_objects(objs, final_name):
    bpy.ops.object.select_all(action="DESELECT")
    for o in objs:
        o.select_set(True)
    bpy.context.view_layer.objects.active = objs[0]
    if len(objs) > 1:
        bpy.ops.object.join()
    out = bpy.context.view_layer.objects.active
    out.name = final_name
    return out


def build_casino_slot_cabinet():
    clear_scene()

    mat_wood = ensure_material("cab_wood", (0.24, 0.06, 0.06), metallic=0.15, roughness=0.28)
    mat_brass = ensure_material("cab_brass", (0.90, 0.70, 0.28), metallic=0.92, roughness=0.22)
    mat_chrome = ensure_material("cab_chrome", (0.92, 0.94, 0.96), metallic=0.98, roughness=0.10)
    mat_leather = ensure_material("cab_leather", (0.14, 0.05, 0.05), metallic=0.02, roughness=0.52)
    mat_dark = ensure_material("cab_dark", (0.06, 0.05, 0.05), metallic=0.30, roughness=0.65)
    mat_knob = ensure_material("lever_knob", (0.88, 0.12, 0.18), metallic=0.20, roughness=0.12)
    mat_dice = ensure_material("prop_dice", (0.95, 0.92, 0.86), metallic=0.05, roughness=0.22)

    wood_parts = []
    brass_parts = []
    chrome_parts = []
    leather_parts = []
    dark_parts = []

    # -------------------------------------------------------------------------
    # 1. SCULPTED LAS VEGAS CABINET WOOD BODY (Sweeping Classic Profile!)
    # -------------------------------------------------------------------------
    # Main rear cabinet chassis (behind reels, tapered back & grounded base)
    rear_profile = [
        (-2.21, -1.42),
        (-2.21,  0.76),
        (-1.26,  0.76),
        (-0.82, -0.06),
        ( 1.24, -0.06),
        ( 1.54,  0.76),
        ( 2.42,  0.76),
        ( 2.42, -0.35),
        ( 2.02, -1.42),
    ]
    wood_parts.append(add_extruded_profile_x("rear_body", rear_profile, -1.78, 1.78, mat_wood, bevel=0.045, segs=3))

    # Sculpted sweeping left & right side cheeks framing the recessed reel bay & console
    cheek_profile = [
        (-2.21, -0.15),
        (-2.21,  0.86),
        (-1.32,  0.86),
        (-1.14,  1.42),
        (-0.88,  1.38),
        (-0.74,  0.84),
        ( 1.62,  0.84),
        ( 2.44,  0.80),
        ( 2.44, -0.15),
    ]
    wood_parts.append(add_extruded_profile_x("cheek_L", cheek_profile, -1.82, -1.52, mat_wood, bevel=0.036, segs=3))
    wood_parts.append(add_extruded_profile_x("cheek_R", cheek_profile,  1.52,  1.82, mat_wood, bevel=0.036, segs=3))

    # Sloped ergonomic control console deck body
    wood_parts.append(add_box("console_deck", (0, -1.04, 0.96), (3.44, 0.24, 0.96), rot_x_deg=20.0, mat=mat_wood, bevel=0.03, segs=2))

    # Classic Las Vegas Arched Crown Dome above Marquee
    wood_parts.append(add_arch_extrude_z("topper_dome", 1.76, 0.42, 0.0, 2.38, -0.30, 0.72, segs_arc=22, mat=mat_wood, bevel=0.025))

    # Grounded plinth pedestal base
    wood_parts.append(add_box("base_plinth", (0, -2.14, 0.10), (3.80, 0.16, 1.88), mat=mat_wood, bevel=0.028, segs=2))

    # -------------------------------------------------------------------------
    # 2. SCULPTED ART-DECO BRASS & GOLD MOLDINGS
    # -------------------------------------------------------------------------
    # Arched Vegas Crown Brass Rim
    brass_parts.append(add_arch_extrude_z("crown_rim", 1.84, 0.48, 0.13, 2.38, 0.50, 0.83, segs_arc=24, mat=mat_brass, bevel=0.018))
    # Crown Apex Crest Emblem
    brass_parts.append(add_box("crown_crest", (0, 2.86, 0.74), (0.28, 0.18, 0.16), rot_z_deg=45.0, mat=mat_brass, bevel=0.022, segs=2))

    # Stepped Horizontal Moldings (Marquee top, Marquee bottom, Header top, Window top & bottom)
    brass_parts.append(add_box("trim_marq_top", (0, 2.43, 0.78), (3.68, 0.10, 0.14), mat=mat_brass, bevel=0.02, segs=2))
    brass_parts.append(add_box("trim_marq_bot", (0, 1.63, 0.78), (3.64, 0.09, 0.14), mat=mat_brass, bevel=0.02, segs=2))
    brass_parts.append(add_box("trim_win_top",  (0, 1.23, 0.80), (3.56, 0.14, 0.18), mat=mat_brass, bevel=0.026, segs=2))
    brass_parts.append(add_box("trim_win_bot",  (0, -0.71, 0.80), (3.56, 0.14, 0.18), mat=mat_brass, bevel=0.026, segs=2))

    # Fluted Art-Deco Vertical Side Columns (3 sculpted ribs per side!)
    for sign in (-1, 1):
        for r_idx, (dx, dz, rw) in enumerate([(-0.07, 0.0, 0.055), (0.0, 0.035, 0.07), (0.07, 0.0, 0.055)]):
            cx = sign * (1.67 + dx * sign)
            brass_parts.append(add_box(f"flute_{sign}_{r_idx}", (cx, 0.26, 0.81 + dz), (rw, 2.50, 0.08), mat=mat_brass, bevel=0.014, segs=2))
        # Upper marquee side trim pillars
        brass_parts.append(add_box(f"marq_side_{sign}", (sign * 1.72, 2.03, 0.78), (0.14, 0.78, 0.14), mat=mat_brass, bevel=0.02, segs=2))
        # Lower belly side brass rails
        brass_parts.append(add_box(f"belly_side_{sign}", (sign * 1.67, -1.62, 0.80), (0.14, 0.92, 0.14), mat=mat_brass, bevel=0.02, segs=2))

    # Tapered Reel Bay Vertical Mullion Dividers
    for dx in (-0.50, 0.50):
        brass_parts.append(add_box(f"div_{dx}", (dx, 0.26, 0.75), (0.06, 1.82, 0.14), mat=mat_brass, bevel=0.015, segs=2))

    # Belly Paytable Beveled Brass Frame
    brass_parts.append(add_box("belly_frame_top", (0, -1.29, 0.80), (3.12, 0.07, 0.10), mat=mat_brass, bevel=0.014, segs=2))
    brass_parts.append(add_box("belly_frame_bot", (0, -1.84, 0.80), (3.12, 0.07, 0.10), mat=mat_brass, bevel=0.014, segs=2))

    # Base Plinth Brass Trim Strip
    brass_parts.append(add_box("base_trim", (0, -2.18, 1.04), (3.86, 0.08, 0.10), mat=mat_brass, bevel=0.016, segs=2))

    # Leather Bolster End Caps (Brass)
    for sign in (-1, 1):
        brass_parts.append(add_lathe_x(
            f"bolster_cap_{sign}",
            [(-0.06, 0.105), (0.0, 0.112), (0.05, 0.095), (0.07, 0.06)],
            (sign * 1.66, -1.21, 1.40), mat_brass, segs=18
        ))

    # Brass Coin-Slot Escutcheon Plate on right deck corner
    brass_parts.append(add_box("coin_slot_plate", (1.42, -0.82, 0.90), (0.18, 0.04, 0.24), rot_x_deg=20.0, mat=mat_brass, bevel=0.008, segs=2))

    # -------------------------------------------------------------------------
    # 3. PLUSH PADDED LEATHER WRIST BOLSTER (Classic Casino Console Cushion!)
    # -------------------------------------------------------------------------
    leather_parts.append(add_lathe_x(
        "wrist_bolster",
        [(-1.60, 0.098), (-1.52, 0.112), (0.0, 0.115), (1.52, 0.112), (1.60, 0.098)],
        (0.0, -1.21, 1.40), mat_leather, segs=22
    ))

    # -------------------------------------------------------------------------
    # 4. MIRROR-POLISHED CHROME HARDWARE (Coin Hopper, Bezels, Lever Boss)
    # -------------------------------------------------------------------------
    # Sculpted Recessed Chrome Coin Payout Hopper Scoop
    hopper_profile = [
        (-2.14,  0.66),
        (-2.14,  1.26),
        (-2.06,  1.34),
        (-1.92,  1.34),
        (-1.90,  1.25),
        (-2.03,  1.21),
        (-2.05,  0.76),
        (-1.88,  0.72),
        (-1.88,  0.66),
    ]
    chrome_parts.append(add_extruded_profile_x("coin_hopper_scoop", hopper_profile, -1.26, 1.26, mat_chrome, bevel=0.018, segs=2))
    # Coin Hopper Side Cheeks
    for sign in (-1, 1):
        chrome_parts.append(add_box(f"hopper_cheek_{sign}", (sign * 1.28, -2.01, 1.03), (0.09, 0.26, 0.62), mat=mat_chrome, bevel=0.016, segs=2))

    # Chrome Button Surround Bezels on Sloped Deck
    for bx in (-1.08, -0.38, 0.32):
        chrome_parts.append(add_box(f"btn_bezel_{bx}", (bx, -0.92, 1.02), (0.54, 0.06, 0.35), rot_x_deg=20.0, mat=mat_chrome, bevel=0.014, segs=2))
    chrome_parts.append(add_box("spin_bezel", (1.14, -0.92, 1.02), (0.72, 0.07, 0.42), rot_x_deg=20.0, mat=mat_chrome, bevel=0.016, segs=2))

    # Machined Lathed Chrome Lever Mounting Hub (Right Side Wall)
    chrome_parts.append(add_lathe_x(
        "lever_hub",
        [(0.0, 0.34), (0.04, 0.34), (0.06, 0.28), (0.14, 0.26), (0.18, 0.19), (0.24, 0.16), (0.27, 0.12)],
        (1.78, -0.35, 0.20), mat_chrome, segs=24
    ))

    # Chrome Trim Accents on Console Side Cheeks
    for sign in (-1, 1):
        chrome_parts.append(add_box(f"deck_side_rail_{sign}", (sign * 1.76, -1.03, 1.02), (0.06, 0.10, 0.92), rot_x_deg=20.0, mat=mat_chrome, bevel=0.012, segs=2))

    # -------------------------------------------------------------------------
    # 5. MATTE DARK INTERIOR CAVITY & ACOUSTIC SPEAKER GRILLES
    # -------------------------------------------------------------------------
    dark_parts.append(add_box("reel_bay_ceil", (0, 1.15, 0.32), (3.08, 0.10, 0.84), mat=mat_dark, bevel=0.01, segs=1))
    dark_parts.append(add_box("reel_bay_floor", (0, -0.66, 0.32), (3.08, 0.10, 0.84), mat=mat_dark, bevel=0.01, segs=1))
    dark_parts.append(add_box("reel_bay_back", (0, 0.25, 0.02), (3.12, 1.88, 0.08), mat=mat_dark, bevel=0.005, segs=1))
    dark_parts.append(add_box("header_backing", (0, 1.44, 0.72), (3.24, 0.36, 0.12), mat=mat_dark, bevel=0.01, segs=1))
    dark_parts.append(add_box("coin_chute_mouth", (0, -1.96, 0.78), (1.90, 0.14, 0.12), mat=mat_dark, bevel=0.01, segs=1))
    dark_parts.append(add_box("coin_slot_slit", (1.42, -0.80, 0.90), (0.03, 0.03, 0.14), rot_x_deg=20.0, mat=mat_dark, bevel=0.002, segs=1))
    # Acoustic speaker slats flanking belly panel
    for sign in (-1, 1):
        for si in range(5):
            dark_parts.append(add_box(f"slat_{sign}_{si}", (sign * 1.48, -1.42 - si * 0.075, 0.78), (0.16, 0.025, 0.04), mat=mat_dark, bevel=0.005, segs=1))

    # -------------------------------------------------------------------------
    # 6. SEPARATE ANIMATED S-CURVED CHROME LEVER ARM & KNOB (Pivot at origin!)
    # -------------------------------------------------------------------------
    # Pivot in WebGL will be at (2.04, -0.35, 0.20), so build lever in local space around (0, 0, 0)!
    lever_spine = [
        (-0.08, 0.00, 0.00),
        ( 0.08, 0.00, 0.00),
        ( 0.14, 0.06, 0.02),
        ( 0.16, 0.28, 0.05),
        ( 0.15, 0.68, 0.07),
        ( 0.12, 1.12, 0.05),
        ( 0.10, 1.48, 0.01),
        ( 0.10, 1.62, 0.00),
    ]
    lever_radii = [0.062, 0.062, 0.058, 0.050, 0.046, 0.044, 0.052, 0.076]
    lever_arm = add_swept_tube("lever_arm", lever_spine, lever_radii, mat_chrome, segs=18)

    # Smooth glossy handle knob sphere at local (0.10, 1.78, 0.0)
    mesh_k = bpy.data.meshes.new("lever_knob")
    obj_k = bpy.data.objects.new("lever_knob", mesh_k)
    bpy.context.collection.objects.link(obj_k)
    bm = bmesh.new()
    bmesh.ops.create_uvsphere(bm, u_segments=24, v_segments=16, radius=0.22)
    bmesh.ops.translate(bm, vec=B(0.10, 1.78, 0.0), verts=bm.verts)
    bm.to_mesh(mesh_k)
    bm.free()
    finalize_obj(obj_k, mat_knob, bevel_width=0.0, smooth=True)

    # -------------------------------------------------------------------------
    # 7. BEVELED CASINO DICE, GROOVED POKER CHIP & TACTILE DECK BUTTON CAP
    # -------------------------------------------------------------------------
    mesh_d = bpy.data.meshes.new("prop_dice")
    obj_d = bpy.data.objects.new("prop_dice", mesh_d)
    bpy.context.collection.objects.link(obj_d)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=0.34)
    bm.to_mesh(mesh_d)
    bm.free()
    finalize_obj(obj_d, mat_dice, bevel_width=0.052, bevel_segs=3, smooth=True)

    # Beveled tactile push-button cap at origin (scaled/placed per button in WebGL!)
    mesh_b = bpy.data.meshes.new("deck_btn")
    obj_b = bpy.data.objects.new("deck_btn", mesh_b)
    bpy.context.collection.objects.link(obj_b)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=Vector((1.0, 1.0, 1.0)), verts=bm.verts)
    bm.to_mesh(mesh_b)
    bm.free()
    finalize_obj(obj_b, mat_knob, bevel_width=0.14, bevel_segs=3, smooth=True)

    # Grooved beveled poker chip at origin (Y-up cylinder in WebGL = Z-up in Blender!)
    mesh_c = bpy.data.meshes.new("prop_chip")
    obj_c = bpy.data.objects.new("prop_chip", mesh_c)
    bpy.context.collection.objects.link(obj_c)
    bm = bmesh.new()
    segs_c = 28
    # Lathe around Blender Z (= WebGL Y): (radius, z_height)
    chip_prof = [
        (0.004, -0.032), (0.145, -0.032), (0.155, -0.038), (0.205, -0.038),
        (0.218, -0.024), (0.218,  0.024), (0.205,  0.038), (0.155,  0.038),
        (0.145,  0.032), (0.004,  0.032),
    ]
    rings = []
    for rad, hz in chip_prof:
        ring = []
        for s in range(segs_c):
            a = (s / segs_c) * math.tau
            ring.append(bm.verts.new(Vector((math.cos(a) * rad, math.sin(a) * rad, hz))))
        rings.append(ring)
    for ri in range(len(rings) - 1):
        r0, r1 = rings[ri], rings[ri + 1]
        for s in range(segs_c):
            sn = (s + 1) % segs_c
            bm.faces.new([r0[s], r0[sn], r1[sn], r1[s]])
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces)
    bm.to_mesh(mesh_c)
    bm.free()
    finalize_obj(obj_c, mat_brass, bevel_width=0.0, smooth=True)

    # Join static cabinet material groups into clean semantic meshes!
    join_objects(wood_parts, "cab_wood")
    join_objects(brass_parts, "cab_brass")
    join_objects(chrome_parts, "cab_chrome")
    join_objects(leather_parts, "cab_leather")
    join_objects(dark_parts, "cab_dark")

    # Apply identity world transforms to EVERY object so all glTF nodes have zero offset!
    bpy.ops.object.select_all(action="DESELECT")
    for o in bpy.data.objects:
        if o.type == "MESH":
            o.select_set(True)
            bpy.context.view_layer.objects.active = o
            bpy.ops.object.transform_apply(location=True, rotation=True, scale=True)
            o.select_set(False)

    # Save editable .blend source
    bpy.ops.wm.save_as_mainfile(filepath=BLEND_OUT)

    # Export clean Y-up glTF 2.0 binary (.glb)
    bpy.ops.export_scene.gltf(
        filepath=GLB_OUT,
        export_format="GLB",
        export_yup=True,
        export_apply=True,
        export_normals=True,
        export_texcoords=True,
        export_materials="EXPORT",
    )

    total_verts = sum(len(o.data.vertices) for o in bpy.data.objects if o.type == "MESH")
    total_polys = sum(len(o.data.polygons) for o in bpy.data.objects if o.type == "MESH")
    glb_size = os.path.getsize(GLB_OUT)
    print(f"SUCCESS! Exported {GLB_OUT} ({glb_size/1024:.1f} KB) | Meshes: {[o.name for o in bpy.data.objects]} | Verts: {total_verts}, Polys: {total_polys}")


if __name__ == "__main__":
    build_casino_slot_cabinet()
