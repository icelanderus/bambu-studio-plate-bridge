import sys
import os
import re
import json
import time
import uuid
import math
import struct
import shutil
import zipfile
import tempfile
import xml.etree.ElementTree as ET
from datetime import datetime

NS_3MF = "http://schemas.microsoft.com/3dmanufacturing/core/2015/02"
NS_PROD = "http://schemas.microsoft.com/3dmanufacturing/production/2015/06"
NS_BAMBU = "http://schemas.bambulab.com/package/2021"
NS_RELS = "http://schemas.openxmlformats.org/package/2006/relationships"

ET.register_namespace("", NS_3MF)
ET.register_namespace("p", NS_PROD)
ET.register_namespace("BambuStudio", NS_BAMBU)

# Authoritative per-filament array keys in Bambu Studio Metadata/project_settings.config
# (Explicit list prevents touching per-nozzle arrays like nozzle_diameter on 1-filament targets.)
PER_FILAMENT_KEYS = {
    "activate_air_filtration", "additional_cooling_fan_speed", "chamber_temperatures",
    "circle_compensation_speed", "close_fan_the_first_x_layers", "complete_print_exhaust_fan_speed",
    "cool_plate_temp", "cool_plate_temp_initial_layer", "cooling_perimeter_transition_distance",
    "cooling_slowdown_logic", "counter_coef_1", "counter_coef_2", "counter_coef_3",
    "counter_limit_max", "counter_limit_min", "default_filament_colour", "diameter_limit",
    "during_print_exhaust_fan_speed", "enable_overhang_bridge_fan", "enable_pressure_advance",
    "eng_plate_temp", "eng_plate_temp_initial_layer", "fan_cooling_layer_time", "fan_max_speed",
    "fan_min_speed", "first_x_layer_fan_speed", "full_fan_speed_layer", "hole_coef_1",
    "hole_coef_2", "hole_coef_3", "hole_limit_max", "hole_limit_min", "hot_plate_temp",
    "hot_plate_temp_initial_layer", "impact_strength_z", "long_retractions_when_ec",
    "no_slow_down_for_cooling_on_outwalls", "nozzle_temperature", "nozzle_temperature_initial_layer",
    "nozzle_temperature_range_high", "nozzle_temperature_range_low", "overhang_fan_speed",
    "overhang_fan_threshold", "overhang_threshold_participating_cooling", "override_process_overhang_speed",
    "pre_start_fan_time", "pressure_advance", "reduce_fan_stop_start_freq", "required_nozzle_HRC",
    "retraction_distances_when_ec", "slow_down_for_layer_cooling", "slow_down_layer_time",
    "slow_down_min_speed", "supertack_plate_temp", "supertack_plate_temp_initial_layer",
    "temperature_vitrification", "textured_plate_temp", "textured_plate_temp_initial_layer",
    "volumetric_speed_coefficients",
}

# Object-overridable global print settings: if source global differs from target global
# and an object does not already specify its own override, inject it onto the pasted object
# so the pasted plate is an exact clone without altering target's other plates.
OBJECT_OVERRIDABLE_SETTINGS = (
    # Brim & skirt
    "brim_type", "brim_width", "brim_object_gap",
    "brim_ears_detection_length", "brim_ears_max_angle",
    # Supports & raft
    "enable_support", "support_type", "support_style", "support_threshold_angle",
    "support_on_build_plate_only", "support_critical_regions_only",
    "support_remove_small_overhang", "support_top_z_distance", "support_bottom_z_distance",
    "support_base_pattern", "support_base_pattern_spacing",
    "support_interface_top_layers", "support_interface_bottom_layers",
    "support_interface_spacing", "support_interface_pattern", "support_object_xy_distance",
    "tree_support_branch_angle", "tree_support_branch_diameter",
    "tree_support_branch_diameter_angle", "tree_support_branch_distance",
    "tree_support_tip_diameter", "tree_support_wall_count",
    "raft_layers", "raft_contact_distance", "raft_expansion",
    # Walls, shells, infill
    "wall_loops", "wall_generator", "wall_sequence", "alternate_extra_wall",
    "detect_thin_wall", "detect_overhang_wall",
    "top_shell_layers", "top_shell_thickness", "bottom_shell_layers", "bottom_shell_thickness",
    "top_surface_pattern", "bottom_surface_pattern", "internal_solid_infill_pattern",
    "sparse_infill_density", "sparse_infill_pattern", "sparse_infill_line_width",
    "infill_direction", "infill_wall_overlap", "infill_combination",
    "ensure_vertical_shell_thickness", "minimum_sparse_infill_area",
    # Quality, seam, ironing, fuzzy, line widths, compensation
    "seam_position", "staggered_inner_seams",
    "ironing_type", "ironing_pattern", "ironing_flow", "ironing_speed", "ironing_spacing",
    "fuzzy_skin", "fuzzy_skin_thickness", "fuzzy_skin_point_distance",
    "xy_contour_compensation", "xy_hole_compensation", "elefant_foot_compensation",
    "outer_wall_line_width", "inner_wall_line_width", "top_surface_line_width",
    "internal_solid_infill_line_width", "line_width", "bridge_flow", "bridge_density",
    "thick_bridges", "only_one_wall_top", "slicing_mode", "spiral_mode",
    # Speeds
    "outer_wall_speed", "inner_wall_speed", "sparse_infill_speed",
    "internal_solid_infill_speed", "top_surface_speed", "gap_infill_speed",
    "enable_overhang_speed",
)


def copy_zip_entry_raw(zin, info, zout, dst_filename=None):
    """Copy an untouched ZIP entry's already-compressed bytes without decompressing or recompressing.
    Up to 200x faster on 100 MB+ multi-plate .3mf projects while preserving exact CRC & integrity."""
    out_name = dst_filename or info.filename
    if (
        info.file_size > zipfile.ZIP64_LIMIT
        or info.compress_size > zipfile.ZIP64_LIMIT
        or info.header_offset > zipfile.ZIP64_LIMIT
        or zout.fp.tell() > zipfile.ZIP64_LIMIT
    ):
        zout.writestr(out_name, zin.read(info.filename))
        return

    zin.fp.seek(info.header_offset)
    lhdr = zin.fp.read(30)
    if len(lhdr) < 30 or lhdr[:4] != b"PK\x03\x04":
        zout.writestr(out_name, zin.read(info.filename))
        return

    fname_len, extra_len = struct.unpack("<HH", lhdr[26:30])
    zin.fp.seek(info.header_offset + 30 + fname_len + extra_len)
    comp_data = zin.fp.read(info.compress_size)

    ni = zipfile.ZipInfo(filename=out_name, date_time=info.date_time)
    ni.compress_type = info.compress_type
    ni.comment = info.comment
    ni.extra = b""
    ni.create_system = info.create_system
    ni.create_version = info.create_version
    ni.extract_version = max(info.extract_version, 20)
    ni.flag_bits = info.flag_bits & ~0x08  # sizes & CRC live in header, no data descriptor
    ni.internal_attr = info.internal_attr
    ni.external_attr = info.external_attr
    ni.CRC = info.CRC
    ni.compress_size = info.compress_size
    ni.file_size = info.file_size
    ni.header_offset = zout.fp.tell()

    zout.fp.write(ni.FileHeader(False))
    zout.fp.write(comp_data)
    zout.filelist.append(ni)
    zout.NameToInfo[ni.filename] = ni
    zout._didModify = True
    zout.start_dir = zout.fp.tell()


def parse_brim_ear_points(raw_bytes):
    """Returns (version_int, [(ordinal_int, payload_str), ...]) from Metadata/brim_ear_points.txt."""
    text = raw_bytes.decode("utf-8", errors="ignore")
    version = 0
    entries = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("brim_points_format_version="):
            version = safe_int(s.split("=", 1)[1], 0)
        elif s.startswith("object_id=") and "|" in s:
            left, payload = s.split("|", 1)
            oid_ord = safe_int(left.split("=", 1)[1], 0)
            if oid_ord > 0 and payload.strip():
                entries.append((oid_ord, payload.strip()))
    return version, entries


def upgrade_brim_payload_v0_to_v1(payload):
    """Upgrade brim ear points payload from format v0 (4 floats: x y z r) to v1 (5 tokens: x y z r -1)."""
    tokens = payload.split()
    if len(tokens) < 4 or len(tokens) % 4 != 0:
        return payload
    out = []
    for i in range(0, len(tokens), 4):
        out.extend(tokens[i:i + 4])
        out.append("-1")
    return " ".join(out)


def serialize_brim_ear_points(version, entries):
    lines = [f"brim_points_format_version={version}"]
    for oid_ord, payload in entries:
        lines.append(f"object_id={oid_ord}|{payload}")
    return ("\n".join(lines) + "\n").encode("utf-8")


def parse_layer_heights_profile(raw_bytes):
    """Returns [(ordinal_int, payload_str), ...] from Metadata/layer_heights_profile.txt."""
    text = raw_bytes.decode("utf-8", errors="ignore")
    entries = []
    for line in text.splitlines():
        s = line.strip()
        if s.startswith("object_id=") and "|" in s:
            left, payload = s.split("|", 1)
            oid_ord = safe_int(left.split("=", 1)[1], 0)
            if oid_ord > 0 and payload.strip():
                entries.append((oid_ord, payload.strip()))
    return entries


def serialize_layer_heights_profile(entries):
    lines = [f"object_id={oid_ord}|{payload}" for oid_ord, payload in entries]
    return ("\n".join(lines) + "\n").encode("utf-8")


def merge_filaments_into_dst_project(src_ps, dst_ps, used_slots):
    """Ensures every 1-based filament slot used by the copied plate exists in dst_ps.
    Reuses exact matching (type, settings_id, colour) slots, or appends new filament slots
    across all per-filament arrays + flush_volumes_matrix/vector + different_settings_to_system.
    Returns (slot_map: dict[int, int], dst_ps_modified: bool)."""
    slot_map = {}
    if not src_ps or not dst_ps:
        for s in used_slots:
            slot_map[s] = s
        return slot_map, False

    src_colours = src_ps.get("filament_colour") or []
    src_types = src_ps.get("filament_type") or []
    src_ids = src_ps.get("filament_settings_id") or []
    dst_colours = dst_ps.get("filament_colour") or []
    dst_types = dst_ps.get("filament_type") or []
    dst_ids = dst_ps.get("filament_settings_id") or []

    if not src_colours or not dst_colours:
        for s in used_slots:
            slot_map[s] = s
        return slot_map, False

    orig_dst_n = len(dst_colours)
    per_fil_keys = [
        k for k, v in dst_ps.items()
        if isinstance(v, list) and len(v) == orig_dst_n
        and (k in PER_FILAMENT_KEYS or k.startswith("filament_"))
    ]
    # Ensure core keys are included if present as lists
    for core_k in ("filament_colour", "filament_type", "filament_settings_id", "filament_ids"):
        if core_k in dst_ps and isinstance(dst_ps[core_k], list) and len(dst_ps[core_k]) == orig_dst_n and core_k not in per_fil_keys:
            per_fil_keys.append(core_k)

    def sig(types, ids, colours, idx):
        t = str(types[idx]).strip().upper() if idx < len(types) else ""
        sid = str(ids[idx]).strip().lower() if idx < len(ids) else ""
        col = str(colours[idx]).strip().upper() if idx < len(colours) else ""
        return (t, sid, col)

    existing_sigs = {}
    for i in range(orig_dst_n):
        s_key = sig(dst_types, dst_ids, dst_colours, i)
        if s_key not in existing_sigs:
            existing_sigs[s_key] = i + 1

    added_src_indices = []
    cur_n = orig_dst_n

    for old_slot in sorted(used_slots):
        old_idx = old_slot - 1
        if old_idx < 0 or old_idx >= len(src_colours):
            slot_map[old_slot] = 1
            continue
        s_key = sig(src_types, src_ids, src_colours, old_idx)
        if s_key in existing_sigs:
            slot_map[old_slot] = existing_sigs[s_key]
            continue

        # Append a brand-new filament slot to dst_ps!
        cur_n += 1
        new_slot = cur_n
        slot_map[old_slot] = new_slot
        existing_sigs[s_key] = new_slot
        added_src_indices.append(old_idx)

        for k in per_fil_keys:
            if k == "filament_self_index":
                dst_ps[k].append(str(new_slot))
            elif k in src_ps and isinstance(src_ps[k], list) and old_idx < len(src_ps[k]):
                dst_ps[k].append(src_ps[k][old_idx])
            elif len(dst_ps[k]) > 0:
                dst_ps[k].append(dst_ps[k][0])

    if not added_src_indices:
        return slot_map, False

    new_n = cur_n
    # Resize different_settings_to_system (length == num_filaments + 2: [print, fil1..filN, printer])
    d_diff = dst_ps.get("different_settings_to_system")
    s_diff = src_ps.get("different_settings_to_system")
    if isinstance(d_diff, list) and len(d_diff) == orig_dst_n + 2:
        printer_entry = d_diff.pop()
        for old_idx in added_src_indices:
            if isinstance(s_diff, list) and (1 + old_idx) < len(s_diff) - 1:
                d_diff.append(s_diff[1 + old_idx])
            else:
                d_diff.append("")
        d_diff.append(printer_entry)

    # Resize flush_volumes_matrix from orig_dst_n x orig_dst_n -> new_n x new_n
    old_mat = dst_ps.get("flush_volumes_matrix")
    if isinstance(old_mat, list) and len(old_mat) == orig_dst_n * orig_dst_n:
        new_mat = []
        for r in range(new_n):
            for c in range(new_n):
                if r < orig_dst_n and c < orig_dst_n:
                    new_mat.append(old_mat[r * orig_dst_n + c])
                elif r == c:
                    new_mat.append("0")
                else:
                    new_mat.append("280")
        dst_ps["flush_volumes_matrix"] = new_mat

    # Resize flush_volumes_vector from 2 * orig_dst_n -> 2 * new_n
    old_vec = dst_ps.get("flush_volumes_vector")
    if isinstance(old_vec, list) and len(old_vec) == orig_dst_n * 2:
        old_vec.extend(["140"] * (2 * len(added_src_indices)))

    return slot_map, True


def parse_printable_area(project_settings_bytes):
    """Returns (bed_w, bed_h) from Metadata/project_settings.config."""
    try:
        ps = json.loads(project_settings_bytes.decode("utf-8", errors="ignore"))
        area = ps.get("printable_area")
        if area and isinstance(area, list):
            xs, ys = [], []
            for pt in area:
                parts = str(pt).split("x")
                if len(parts) == 2:
                    xs.append(float(parts[0]))
                    ys.append(float(parts[1]))
            if xs and ys:
                return (max(xs) - min(xs), max(ys) - min(ys))
    except Exception:
        pass
    return (256.0, 256.0)


def parse_transform(t_str):
    parts = [float(x) for x in t_str.strip().split()]
    if len(parts) != 12:
        return [1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0, 1.0, 0.0, 0.0, 0.0]
    return parts


def safe_int(val, default=0):
    try:
        return int(val)
    except Exception:
        return default


def format_transform(vals):
    return " ".join(f"{v:.8g}" for v in vals)


def get_plate_grid_cols(total_plates):
    """Bambu Studio arranges plates in an N x N grid: cols = ceil(sqrt(total_plates)).
    1->1, 2..4->2, 5..9->3, 10..16->4, 17..25->5, 26..36->6."""
    if total_plates <= 1:
        return 1
    return int(math.ceil(math.sqrt(total_plates)))


def detect_plate_origin(items_xyz, bed_w, bed_h):
    """Infer exact (origin_x, origin_y) of a plate from the objects on it."""
    stride_x = bed_w * 1.2
    stride_y = bed_h * 1.2
    if not items_xyz:
        return (0.0, 0.0)
    avg_x = sum(x for x, y in items_xyz) / len(items_xyz)
    avg_y = sum(y for x, y in items_xyz) / len(items_xyz)
    col = int(round((avg_x - bed_w * 0.5) / stride_x))
    row = int(round((bed_h * 0.5 - avg_y) / stride_y))
    return (col * stride_x, -row * stride_y)


def inspect_3mf(path, thumb_out_dir=None):
    """Inspect a .3mf file and return JSON list of plates with thumbnails & object counts."""
    if not os.path.exists(path):
        raise FileNotFoundError(f"3MF not found: {path}")

    with zipfile.ZipFile(path, "r") as z:
        names = set(z.namelist())
        if "Metadata/model_settings.config" not in names:
            return {"file": path, "plates": []}

        ms = ET.fromstring(z.read("Metadata/model_settings.config"))
        obj_names = {}
        for obj in ms.findall("object"):
            oid = obj.attrib.get("id", "")
            oname = ""
            for md in obj.findall("metadata"):
                if md.attrib.get("key") == "name":
                    oname = md.attrib.get("value", "")
                    break
            obj_names[oid] = oname

        if thumb_out_dir:
            os.makedirs(thumb_out_dir, exist_ok=True)

        plates = []
        for plate in ms.findall("plate"):
            meta = {}
            for md in plate.findall("metadata"):
                meta[md.attrib.get("key", "")] = md.attrib.get("value", "")
            pid = meta.get("plater_id", "")
            pname = meta.get("plater_name", "")
            instances = plate.findall("model_instance")
            sample_objs = []
            for mi in instances:
                for md in mi.findall("metadata"):
                    if md.attrib.get("key") == "object_id":
                        oid = md.attrib.get("value", "")
                        if oid in obj_names and obj_names[oid]:
                            sample_objs.append(obj_names[oid])

            thumb_path = ""
            for cand in [
                meta.get("thumbnail_file", ""),
                f"Metadata/plate_{pid}.png",
                f"Metadata/plate_{pid}_small.png",
            ]:
                if cand and cand in names and thumb_out_dir:
                    out_png = os.path.join(thumb_out_dir, f"plate_{pid}.png")
                    with open(out_png, "wb") as f:
                        f.write(z.read(cand))
                    thumb_path = out_png
                    break

            plates.append({
                "plater_id": int(pid) if pid.isdigit() else len(plates) + 1,
                "name": pname,
                "object_count": len(instances),
                "sample_objects": list(dict.fromkeys(sample_objs))[:3],
                "thumbnail": thumb_path,
            })

    return {"file": path, "plates": plates}


def extract_plate(src_3mf, plater_id, out_clipboard_3mf):
    """Extracts a single plate (plater_id) with 100% of meshes, painting, modifiers, settings into a standalone single-plate clipboard .3mf."""
    plater_id_str = str(plater_id)
    with zipfile.ZipFile(src_3mf, "r") as z:
        names = set(z.namelist())
        if "Metadata/model_settings.config" not in names or "3D/3dmodel.model" not in names:
            raise ValueError("Source file is not a valid Bambu Studio project 3MF.")

        bed_w, bed_h = (256.0, 256.0)
        if "Metadata/project_settings.config" in names:
            bed_w, bed_h = parse_printable_area(z.read("Metadata/project_settings.config"))

        ms_root = ET.fromstring(z.read("Metadata/model_settings.config"))
        target_plate = None
        for p in ms_root.findall("plate"):
            for md in p.findall("metadata"):
                if md.attrib.get("key") == "plater_id" and md.attrib.get("value") == plater_id_str:
                    target_plate = p
                    break
            if target_plate is not None:
                break

        if target_plate is None:
            raise ValueError(f"Plate {plater_id} not found in {src_3mf}")

        # Collect (object_id, instance_id) pairs on this plate
        plate_instances = []
        used_obj_ids = set()
        for mi in target_plate.findall("model_instance"):
            oid, iid = None, "0"
            for md in mi.findall("metadata"):
                k = md.attrib.get("key")
                if k == "object_id":
                    oid = md.attrib.get("value")
                elif k == "instance_id":
                    iid = md.attrib.get("value", "0")
            if oid is not None:
                plate_instances.append((oid, int(iid)))
                used_obj_ids.add(oid)

        if not used_obj_ids:
            raise ValueError(f"Plate {plater_id} has no objects on it.")

        # Parse 3D/3dmodel.model
        m3d_root = ET.fromstring(z.read("3D/3dmodel.model"))
        resources = m3d_root.find(f"{{{NS_3MF}}}resources")
        build = m3d_root.find(f"{{{NS_3MF}}}build")

        # Group build items by objectid in order -> instance_id
        build_items_by_obj = {}
        for item in list(build.findall(f"{{{NS_3MF}}}item")):
            oid = item.attrib.get("objectid")
            build_items_by_obj.setdefault(oid, []).append(item)

        # Find exact items belonging to this plate and compute plate origin
        kept_items = []
        items_xy = []
        for oid, iid in plate_instances:
            lst = build_items_by_obj.get(oid, [])
            if 0 <= iid < len(lst):
                it = lst[iid]
                kept_items.append((oid, iid, it))
                t = parse_transform(it.attrib.get("transform", ""))
                items_xy.append((t[9], t[10]))

        src_ox, src_oy = detect_plate_origin(items_xy, bed_w, bed_h)

        # Normalize all kept items to Plate 1 origin (0, 0) inside the clipboard 3MF!
        for item in list(build):
            build.remove(item)
        new_instance_counts = {}
        normalized_plate_instances = []
        for oid, old_iid, it in kept_items:
            t = parse_transform(it.attrib.get("transform", ""))
            t[9] -= src_ox
            t[10] -= src_oy
            it.attrib["transform"] = format_transform(t)
            build.append(it)
            new_iid = new_instance_counts.get(oid, 0)
            new_instance_counts[oid] = new_iid + 1
            normalized_plate_instances.append((oid, new_iid))

        # Record 1-based ordinal index of each object in source 3dmodel.model <resources>
        # (Bambu Studio's brim_ear_points.txt and layer_heights_profile.txt key objects by this 1-based ordinal!)
        src_oid_to_ord = {}
        for idx_res, obj in enumerate(resources.findall(f"{{{NS_3MF}}}object")):
            src_oid_to_ord[obj.attrib.get("id")] = idx_res + 1

        # Keep only used <object>s in 3dmodel.model <resources> and collect referenced model files
        needed_object_files = set()
        src_ord_to_clip_ord = {}
        clip_ord_counter = 0
        for obj in list(resources.findall(f"{{{NS_3MF}}}object")):
            oid = obj.attrib.get("id")
            if oid not in used_obj_ids:
                resources.remove(obj)
            else:
                clip_ord_counter += 1
                old_ord = src_oid_to_ord.get(oid)
                if old_ord is not None:
                    src_ord_to_clip_ord[old_ord] = clip_ord_counter
                for comp in obj.findall(f".//{{{NS_3MF}}}component"):
                    ppath = comp.attrib.get(f"{{{NS_PROD}}}path", "")
                    if ppath:
                        needed_object_files.add(ppath.lstrip("/"))

        # Filter Metadata/brim_ear_points.txt (painted brim ears) using 1-based <resources> ordinals
        brim_ear_bytes = None
        if "Metadata/brim_ear_points.txt" in names:
            brim_ver, brim_entries = parse_brim_ear_points(z.read("Metadata/brim_ear_points.txt"))
            kept_brim = [
                (src_ord_to_clip_ord[o], payload)
                for (o, payload) in brim_entries
                if o in src_ord_to_clip_ord
            ]
            if kept_brim:
                brim_ear_bytes = serialize_brim_ear_points(brim_ver, kept_brim)

        # Filter Metadata/layer_heights_profile.txt (variable layer height) using 1-based <resources> ordinals
        layer_height_bytes = None
        if "Metadata/layer_heights_profile.txt" in names:
            lh_entries = parse_layer_heights_profile(z.read("Metadata/layer_heights_profile.txt"))
            kept_lh = [
                (src_ord_to_clip_ord[o], payload)
                for (o, payload) in lh_entries
                if o in src_ord_to_clip_ord
            ]
            if kept_lh:
                layer_height_bytes = serialize_layer_heights_profile(kept_lh)

        # Filter Metadata/custom_gcode_per_layer.xml (per-plate pauses / filament swaps / custom G-code)
        custom_gcode_bytes = None
        if "Metadata/custom_gcode_per_layer.xml" in names:
            try:
                cg_root = ET.fromstring(z.read("Metadata/custom_gcode_per_layer.xml"))
                new_cg = ET.Element("custom_gcodes_per_layer")
                for pl_el in cg_root.findall("plate"):
                    pinfo = pl_el.find("plate_info")
                    if pinfo is not None and pinfo.attrib.get("id") == plater_id_str:
                        cloned_pl = ET.fromstring(ET.tostring(pl_el, encoding="utf-8"))
                        cloned_pl.find("plate_info").attrib["id"] = "1"
                        new_cg.append(cloned_pl)
                if len(new_cg) > 0:
                    custom_gcode_bytes = ET.tostring(new_cg, encoding="utf-8", xml_declaration=True)
            except Exception:
                pass

        # Filter Metadata/model_settings.config to keep only used objects + this single plate (as plater_id=1)
        new_ms = ET.Element("config")
        for obj in ms_root.findall("object"):
            if obj.attrib.get("id") in used_obj_ids:
                new_ms.append(obj)

        # Rewrite plate metadata as plater_id = 1
        new_plate = ET.Element("plate")
        for md in target_plate.findall("metadata"):
            k = md.attrib.get("key")
            v = md.attrib.get("value", "")
            if k == "plater_id":
                v = "1"
            elif k == "thumbnail_file":
                v = "Metadata/plate_1.png"
            elif k == "thumbnail_no_light_file":
                v = "Metadata/plate_no_light_1.png"
            elif k == "top_file":
                v = "Metadata/top_1.png"
            elif k == "pick_file":
                v = "Metadata/pick_1.png"
            ET.SubElement(new_plate, "metadata", {"key": k, "value": v})

        for idx_mi, (oid, new_iid) in enumerate(normalized_plate_instances):
            mi_el = ET.SubElement(new_plate, "model_instance")
            ET.SubElement(mi_el, "metadata", {"key": "object_id", "value": str(oid)})
            ET.SubElement(mi_el, "metadata", {"key": "instance_id", "value": str(new_iid)})
            ET.SubElement(mi_el, "metadata", {"key": "identify_id", "value": str(100 + idx_mi)})
        new_ms.append(new_plate)

        # Preserve <assemble> entries for kept objects if present
        old_asm = ms_root.find("assemble")
        if old_asm is not None:
            new_asm = ET.Element("assemble")
            for ai in old_asm.findall("assemble_item"):
                if ai.attrib.get("object_id") in used_obj_ids:
                    new_asm.append(ai)
            if len(new_asm) > 0:
                new_ms.append(new_asm)

        # Filter 3D/_rels/3dmodel.model.rels
        rels_bytes = None
        if "3D/_rels/3dmodel.model.rels" in names:
            rels_root = ET.fromstring(z.read("3D/_rels/3dmodel.model.rels"))
            ET.register_namespace("", NS_RELS)
            for rel in list(rels_root):
                tgt = rel.attrib.get("Target", "").lstrip("/")
                if tgt.startswith("3D/Objects/") and tgt not in needed_object_files:
                    rels_root.remove(rel)
            rels_bytes = ET.tostring(rels_root, encoding="utf-8", xml_declaration=True)
            ET.register_namespace("", NS_3MF)

        # Write standalone clipboard 3MF (fast raw copy for untouched meshes/thumbnails)
        os.makedirs(os.path.dirname(os.path.abspath(out_clipboard_3mf)), exist_ok=True)
        with zipfile.ZipFile(out_clipboard_3mf, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zout:
            # Essential standard files
            for f in ["[Content_Types].xml", "_rels/.rels", "Metadata/project_settings.config", "Metadata/slice_info.config", "Metadata/filament_sequence.json"]:
                if f in names:
                    copy_zip_entry_raw(z, z.getinfo(f), zout)

            # Copy thumbnails of this plate renamed to plate_1
            thumb_map = {
                f"Metadata/plate_{plater_id_str}.png": "Metadata/plate_1.png",
                f"Metadata/plate_{plater_id_str}_small.png": "Metadata/plate_1_small.png",
                f"Metadata/plate_no_light_{plater_id_str}.png": "Metadata/plate_no_light_1.png",
                f"Metadata/top_{plater_id_str}.png": "Metadata/top_1.png",
                f"Metadata/pick_{plater_id_str}.png": "Metadata/pick_1.png",
            }
            for src_t, dst_t in thumb_map.items():
                if src_t in names:
                    copy_zip_entry_raw(z, z.getinfo(src_t), zout, dst_filename=dst_t)

            # Copy needed object mesh files (zero recompression)
            for obj_file in sorted(needed_object_files):
                if obj_file in names:
                    copy_zip_entry_raw(z, z.getinfo(obj_file), zout)

            # Write per-plate / per-object extras (painted brim ears, variable layer height, custom G-code)
            if brim_ear_bytes:
                zout.writestr("Metadata/brim_ear_points.txt", brim_ear_bytes)
            if layer_height_bytes:
                zout.writestr("Metadata/layer_heights_profile.txt", layer_height_bytes)
            if custom_gcode_bytes:
                zout.writestr("Metadata/custom_gcode_per_layer.xml", custom_gcode_bytes)

            # Write updated XMLs
            if rels_bytes:
                zout.writestr("3D/_rels/3dmodel.model.rels", rels_bytes)
            zout.writestr("3D/3dmodel.model", ET.tostring(m3d_root, encoding="utf-8", xml_declaration=True))
            zout.writestr("Metadata/model_settings.config", ET.tostring(new_ms, encoding="utf-8", xml_declaration=True))

    return {
        "ok": True,
        "source_file": src_3mf,
        "source_plate": int(plater_id),
        "object_count": len(normalized_plate_instances),
        "clipboard_3mf": out_clipboard_3mf,
    }


def remap_submodel_object_ids(raw_bytes, alloc_id_fn):
    """Rewrite <object id=... p:UUID=...> inside a 3D/Objects/object_N.model file so sub-object IDs
    and UUIDs are globally unique across the entire destination .3mf (Bambu Studio indexes sub-object
    meshes globally by ID/UUID, so collisions cause wrong meshes to render!).
    Preserves all mesh vertices, triangles, paint_color, and namespaces byte-for-byte."""
    text = raw_bytes.decode("utf-8")
    id_map = {}

    def _replace_obj_tag(match):
        tag = match.group(0)
        m_id = re.search(r'\bid="([^"]+)"', tag)
        if not m_id:
            return tag
        old_id = m_id.group(1)
        new_id = str(alloc_id_fn())
        id_map[old_id] = new_id
        tag = re.sub(r'\bid="[^"]+"', f'id="{new_id}"', tag, count=1)
        if re.search(r'\bp:UUID="[^"]+"', tag):
            tag = re.sub(r'\bp:UUID="[^"]+"', f'p:UUID="{uuid.uuid4()}"', tag, count=1)
        return tag

    new_text = re.sub(r'<object\b[^>]*>', _replace_obj_tag, text)
    return new_text.encode("utf-8"), id_map


def paste_plate(clipboard_3mf, target_3mf, backup_dir=None):
    """Surgically appends the plate from clipboard_3mf as a new plate inside target_3mf,
    cloning 100% of objects, coordinates, painting, modifiers, outer brim & print overrides,
    painted brim ears, variable layer height, custom per-layer G-code, and filaments."""
    t_start = time.perf_counter()
    if not os.path.exists(clipboard_3mf):
        raise FileNotFoundError("Clipboard is empty. Copy a plate first!")
    if not os.path.exists(target_3mf):
        raise FileNotFoundError(f"Target 3MF not found: {target_3mf}")

    if backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bname = f"{os.path.basename(target_3mf)}.{ts}.bak"
        shutil.copy2(target_3mf, os.path.join(backup_dir, bname))

    filaments_added = 0
    brim_ears_copied = 0
    layer_heights_copied = 0
    custom_gcode_copied = 0

    with zipfile.ZipFile(clipboard_3mf, "r") as zsrc, zipfile.ZipFile(target_3mf, "r") as zdst:
        src_names = set(zsrc.namelist())
        dst_names = set(zdst.namelist())

        # Parse project_settings.config from both source and target
        src_ps = {}
        dst_ps = {}
        if "Metadata/project_settings.config" in src_names:
            try:
                src_ps = json.loads(zsrc.read("Metadata/project_settings.config").decode("utf-8", errors="ignore"))
            except Exception:
                src_ps = {}
        if "Metadata/project_settings.config" in dst_names:
            try:
                dst_ps = json.loads(zdst.read("Metadata/project_settings.config").decode("utf-8", errors="ignore"))
            except Exception:
                dst_ps = {}

        bed_w, bed_h = (256.0, 256.0)
        if "Metadata/project_settings.config" in dst_names:
            bed_w, bed_h = parse_printable_area(zdst.read("Metadata/project_settings.config"))
        stride_x = bed_w * 1.2
        stride_y = bed_h * 1.2

        # Parse destination XMLs
        dst_m3d = ET.fromstring(zdst.read("3D/3dmodel.model"))
        dst_res = dst_m3d.find(f"{{{NS_3MF}}}resources")
        dst_build = dst_m3d.find(f"{{{NS_3MF}}}build")
        dst_ms = ET.fromstring(zdst.read("Metadata/model_settings.config"))

        # Parse source XMLs
        src_m3d = ET.fromstring(zsrc.read("3D/3dmodel.model"))
        src_res = src_m3d.find(f"{{{NS_3MF}}}resources")
        src_build = src_m3d.find(f"{{{NS_3MF}}}build")
        src_ms = ET.fromstring(zsrc.read("Metadata/model_settings.config"))

        # Record count of existing <object> elements in destination <resources> BEFORE appending
        # (Bambu Studio keys brim_ear_points.txt and layer_heights_profile.txt by 1-based ordinal here!)
        base_dst_ordinal = len(dst_res.findall(f"{{{NS_3MF}}}object"))

        # Compute max IDs in destination WITHOUT decompressing 100 MB of existing mesh files
        max_obj_id = 0
        for obj in dst_res.findall(f"{{{NS_3MF}}}object"):
            oid = safe_int(obj.attrib.get("id", "0"))
            if oid > max_obj_id:
                max_obj_id = oid
            for comp in obj.findall(f".//{{{NS_3MF}}}component"):
                cid = safe_int(comp.attrib.get("objectid", "0"))
                if cid > max_obj_id:
                    max_obj_id = cid
        for obj in dst_ms.findall("object"):
            oid = safe_int(obj.attrib.get("id", "0"))
            if oid > max_obj_id:
                max_obj_id = oid
            for part in obj.findall("part"):
                pid = safe_int(part.attrib.get("id", "0"))
                if pid > max_obj_id:
                    max_obj_id = pid

        max_file_num = max_obj_id
        for nm in dst_names:
            m = re.match(r"^3D/Objects/object_(\d+)\.model$", nm)
            if m:
                n = safe_int(m.group(1))
                if n > max_file_num:
                    max_file_num = n

        max_identify_id = 100
        existing_plates = dst_ms.findall("plate")
        max_plater_id = 0
        dst_build_by_obj = {}
        for it in dst_build.findall(f"{{{NS_3MF}}}item"):
            dst_build_by_obj.setdefault(it.attrib.get("objectid"), []).append(it)

        existing_plate_items = []
        for pl in existing_plates:
            pid = 0
            for md in pl.findall("metadata"):
                if md.attrib.get("key") == "plater_id":
                    pid = safe_int(md.attrib.get("value", "0"))
            if pid > max_plater_id:
                max_plater_id = pid
            pts = []
            pl_items = []
            for mi in pl.findall("model_instance"):
                oid, iid = None, 0
                for md in mi.findall("metadata"):
                    k = md.attrib.get("key")
                    if k == "object_id":
                        oid = md.attrib.get("value")
                    elif k == "instance_id":
                        iid = safe_int(md.attrib.get("value", "0"))
                    elif k == "identify_id":
                        ident = safe_int(md.attrib.get("value", "0"))
                        if ident > max_identify_id:
                            max_identify_id = ident
                if oid and oid in dst_build_by_obj and iid < len(dst_build_by_obj[oid]):
                    it = dst_build_by_obj[oid][iid]
                    t = parse_transform(it.attrib.get("transform", ""))
                    pts.append((t[9], t[10]))
                    pl_items.append(it)
            existing_plate_items.append((pts, pl_items))

        # Determine target plate: reuse an existing EMPTY plate if present, otherwise create Plate N+1
        empty_plate_el = None
        empty_plater_id = None
        empty_plate_idx = None
        for idx_pl, pl in enumerate(existing_plates):
            if len(pl.findall("model_instance")) == 0:
                for md in pl.findall("metadata"):
                    if md.attrib.get("key") == "plater_id":
                        empty_plate_el = pl
                        empty_plater_id = safe_int(md.attrib.get("value", "1"), 1)
                        empty_plate_idx = idx_pl
                        break
                if empty_plate_el is not None:
                    break

        if empty_plate_el is not None:
            new_plater_id = empty_plater_id
            plate_idx = empty_plate_idx
            total_plates = len(existing_plates)
        else:
            new_plater_id = max_plater_id + 1
            plate_idx = len(existing_plates)
            total_plates = len(existing_plates) + 1

        cols = get_plate_grid_cols(total_plates)

        # Re-align existing plates if total_plates crossed a grid column boundary (e.g. 4->5 changes cols 2->3)
        shifted_items = set()
        for idx_pl, (pts, pl_items) in enumerate(existing_plate_items):
            if not pts or idx_pl == empty_plate_idx:
                continue
            old_ox, old_oy = detect_plate_origin(pts, bed_w, bed_h)
            target_ox = (idx_pl % cols) * stride_x
            target_oy = -(idx_pl // cols) * stride_y
            dx = target_ox - old_ox
            dy = target_oy - old_oy
            if abs(dx) > 1e-3 or abs(dy) > 1e-3:
                for it in pl_items:
                    if id(it) in shifted_items:
                        continue
                    shifted_items.add(id(it))
                    t = parse_transform(it.attrib.get("transform", ""))
                    t[9] += dx
                    t[10] += dy
                    it.attrib["transform"] = format_transform(t)

        new_col = plate_idx % cols
        new_row = plate_idx // cols
        dst_ox = new_col * stride_x
        dst_oy = -new_row * stride_y

        # Collect all 1-based filament slots used by copied objects/parts & custom G-code
        used_slots = set()
        for src_ms_obj in src_ms.findall("object"):
            obj_ext = None
            for md in src_ms_obj.findall("metadata"):
                if md.attrib.get("key") == "extruder":
                    e_val = safe_int(md.attrib.get("value", "0"), 0)
                    if e_val > 0:
                        obj_ext = e_val
            used_slots.add(obj_ext if obj_ext is not None else 1)
            for part in src_ms_obj.findall("part"):
                for md in part.findall("metadata"):
                    if md.attrib.get("key") == "extruder":
                        pe_val = safe_int(md.attrib.get("value", "0"), 0)
                        if pe_val > 0:
                            used_slots.add(pe_val)

        src_cg_root = None
        if "Metadata/custom_gcode_per_layer.xml" in src_names:
            try:
                src_cg_root = ET.fromstring(zsrc.read("Metadata/custom_gcode_per_layer.xml"))
                for ly in src_cg_root.findall(".//layer"):
                    le_val = safe_int(ly.attrib.get("extruder", "0"), 0)
                    if le_val > 0:
                        used_slots.add(le_val)
            except Exception:
                src_cg_root = None

        # Merge source filaments (colors / materials like TPU, PLA+, PETG) into destination project_settings.config
        orig_dst_fil_count = len(dst_ps.get("filament_colour") or [])
        slot_map, dst_ps_modified = merge_filaments_into_dst_project(src_ps, dst_ps, used_slots)
        if dst_ps_modified:
            filaments_added = len(dst_ps.get("filament_colour") or []) - orig_dst_fil_count

        # If target project was completely empty (0 existing objects), preserve source global layer_height too
        if base_dst_ordinal == 0 and src_ps and dst_ps:
            if src_ps.get("nozzle_diameter") == dst_ps.get("nozzle_diameter"):
                for gk in ("layer_height", "initial_layer_print_height"):
                    if gk in src_ps and gk in dst_ps and str(src_ps[gk]) != str(dst_ps[gk]):
                        dst_ps[gk] = src_ps[gk]
                        dst_ps_modified = True

        # Compute differing object-overridable global print settings (outer brim, supports, infill, walls, etc.)
        inherited_overrides = {}
        if src_ps and dst_ps:
            for k in OBJECT_OVERRIDABLE_SETTINGS:
                if k in src_ps and k in dst_ps:
                    sv = src_ps[k]
                    dv = dst_ps[k]
                    if isinstance(sv, (str, int, float, bool)) and isinstance(dv, (str, int, float, bool)):
                        sv_str = str(sv)
                        if sv_str != str(dv):
                            inherited_overrides[k] = sv_str

        # Allocate new globally unique IDs and remap object mesh files + sub-object IDs/UUIDs
        next_id_box = [max(max_obj_id, max_file_num) + 1]

        def alloc_id():
            val = next_id_box[0]
            next_id_box[0] += 1
            return val

        obj_id_map = {}
        src_ord_to_dst_ord = {}
        file_path_map = {}
        sub_id_map = {}       # (old_ppath, old_sub_id) -> new_sub_id
        obj_part_id_map = {}  # (old_oid, old_sub_id) -> new_sub_id
        new_object_files = {}  # dst_zip_path -> bytes

        for idx_s, src_obj in enumerate(src_res.findall(f"{{{NS_3MF}}}object")):
            old_oid = src_obj.attrib.get("id")
            new_oid = str(alloc_id())
            obj_id_map[old_oid] = new_oid
            src_ord_to_dst_ord[idx_s + 1] = base_dst_ordinal + idx_s + 1

            new_obj = ET.fromstring(ET.tostring(src_obj, encoding="utf-8"))
            new_obj.attrib["id"] = new_oid
            if f"{{{NS_PROD}}}UUID" in new_obj.attrib:
                new_obj.attrib[f"{{{NS_PROD}}}UUID"] = str(uuid.uuid4())

            for comp in new_obj.findall(f".//{{{NS_3MF}}}component"):
                old_ppath = comp.attrib.get(f"{{{NS_PROD}}}path", "")
                old_comp_oid = comp.attrib.get("objectid", "")
                if old_ppath:
                    src_zip_path = old_ppath.lstrip("/")
                    if old_ppath not in file_path_map and src_zip_path in src_names:
                        new_fnum = alloc_id()
                        new_zip_path = f"3D/Objects/object_{new_fnum}.model"
                        file_path_map[old_ppath] = "/" + new_zip_path
                        remapped_bytes, file_sub_map = remap_submodel_object_ids(
                            zsrc.read(src_zip_path), alloc_id
                        )
                        new_object_files[new_zip_path] = remapped_bytes
                        for k_old, v_new in file_sub_map.items():
                            sub_id_map[(old_ppath, k_old)] = v_new
                    if old_ppath in file_path_map:
                        comp.attrib[f"{{{NS_PROD}}}path"] = file_path_map[old_ppath]
                    if (old_ppath, old_comp_oid) in sub_id_map:
                        new_comp_oid = sub_id_map[(old_ppath, old_comp_oid)]
                        comp.attrib["objectid"] = new_comp_oid
                        obj_part_id_map[(old_oid, old_comp_oid)] = new_comp_oid
                if f"{{{NS_PROD}}}UUID" in comp.attrib:
                    comp.attrib[f"{{{NS_PROD}}}UUID"] = str(uuid.uuid4())

            dst_res.append(new_obj)

        # Copy build items shifted cleanly to (dst_ox, dst_oy)
        pasted_count = 0
        for src_item in src_build.findall(f"{{{NS_3MF}}}item"):
            old_oid = src_item.attrib.get("objectid")
            if old_oid not in obj_id_map:
                continue
            new_item = ET.fromstring(ET.tostring(src_item, encoding="utf-8"))
            new_item.attrib["objectid"] = obj_id_map[old_oid]
            if f"{{{NS_PROD}}}UUID" in new_item.attrib:
                new_item.attrib[f"{{{NS_PROD}}}UUID"] = str(uuid.uuid4())
            t = parse_transform(new_item.attrib.get("transform", ""))
            t[9] += dst_ox
            t[10] += dst_oy
            new_item.attrib["transform"] = format_transform(t)
            dst_build.append(new_item)
            pasted_count += 1

        # Copy <object> metadata & parts into destination model_settings.config,
        # remapping filament extruder slots and injecting differing global print overrides
        for src_ms_obj in src_ms.findall("object"):
            old_oid = src_ms_obj.attrib.get("id")
            if old_oid not in obj_id_map:
                continue
            new_ms_obj = ET.fromstring(ET.tostring(src_ms_obj, encoding="utf-8"))
            new_ms_obj.attrib["id"] = obj_id_map[old_oid]

            existing_keys = set()
            has_extruder = False
            for md in new_ms_obj.findall("metadata"):
                mk = md.attrib.get("key", "")
                existing_keys.add(mk)
                if mk == "extruder":
                    has_extruder = True
                    old_e = safe_int(md.attrib.get("value", "0"), 0)
                    if old_e <= 0:
                        old_e = 1
                    md.attrib["value"] = str(slot_map.get(old_e, old_e))

            # Find insertion point right before first <part> so <metadata> stays cleanly grouped
            insert_pos = len(list(new_ms_obj))
            for idx_ch, ch in enumerate(list(new_ms_obj)):
                if ch.tag == "part":
                    insert_pos = idx_ch
                    break

            if not has_extruder:
                mapped_default = slot_map.get(1, 1)
                if mapped_default != 1:
                    md_ext = ET.Element("metadata", {"key": "extruder", "value": str(mapped_default)})
                    new_ms_obj.insert(insert_pos, md_ext)
                    insert_pos += 1
                    existing_keys.add("extruder")

            for ov_k, ov_v in inherited_overrides.items():
                if ov_k not in existing_keys:
                    md_ov = ET.Element("metadata", {"key": ov_k, "value": ov_v})
                    new_ms_obj.insert(insert_pos, md_ov)
                    insert_pos += 1

            for part in new_ms_obj.findall("part"):
                old_pid = part.attrib.get("id", "")
                if (old_oid, old_pid) in obj_part_id_map:
                    part.attrib["id"] = obj_part_id_map[(old_oid, old_pid)]
                if "uuid" in part.attrib:
                    part.attrib["uuid"] = str(uuid.uuid4())
                for md in part.findall("metadata"):
                    if md.attrib.get("key") == "extruder":
                        pe_val = safe_int(md.attrib.get("value", "0"), 0)
                        if pe_val > 0 and pe_val in slot_map:
                            md.attrib["value"] = str(slot_map[pe_val])

            # Insert before first <plate> for clean structure
            plates_in_dst = dst_ms.findall("plate")
            if plates_in_dst:
                insert_idx = list(dst_ms).index(plates_in_dst[0])
                dst_ms.insert(insert_idx, new_ms_obj)
            else:
                dst_ms.append(new_ms_obj)

        # Copy <plate> entry into destination model_settings.config
        slots_remapped = any(k != v for k, v in slot_map.items())
        src_plate = src_ms.find("plate")
        if src_plate is not None:
            new_plate = ET.Element("plate")
            plate_keys = set()
            for md in src_plate.findall("metadata"):
                k = md.attrib.get("key")
                v = md.attrib.get("value", "")
                if (dst_ps_modified or slots_remapped) and k in ("filament_maps", "filament_volume_maps"):
                    continue
                if k == "plater_id":
                    v = str(new_plater_id)
                elif k == "thumbnail_file":
                    v = f"Metadata/plate_{new_plater_id}.png"
                elif k == "thumbnail_no_light_file":
                    v = f"Metadata/plate_no_light_{new_plater_id}.png"
                elif k == "top_file":
                    v = f"Metadata/top_{new_plater_id}.png"
                elif k == "pick_file":
                    v = f"Metadata/pick_{new_plater_id}.png"
                plate_keys.add(k)
                ET.SubElement(new_plate, "metadata", {"key": k, "value": v})

            # Preserve source bed type on this plate if different from target global bed type
            src_bed = src_ps.get("curr_bed_type")
            dst_bed = dst_ps.get("curr_bed_type")
            if src_bed and dst_bed and src_bed != dst_bed and "curr_bed_type" not in plate_keys:
                ET.SubElement(new_plate, "metadata", {"key": "curr_bed_type", "value": str(src_bed)})

            for mi in src_plate.findall("model_instance"):
                new_mi = ET.SubElement(new_plate, "model_instance")
                for md in mi.findall("metadata"):
                    k = md.attrib.get("key")
                    v = md.attrib.get("value", "")
                    if k == "object_id" and v in obj_id_map:
                        v = obj_id_map[v]
                    elif k == "identify_id":
                        max_identify_id += 1
                        v = str(max_identify_id)
                    ET.SubElement(new_mi, "metadata", {"key": k, "value": v})

            # Replace empty plate in-place or insert right after last <plate>
            if empty_plate_el is not None:
                empty_idx = list(dst_ms).index(empty_plate_el)
                dst_ms.remove(empty_plate_el)
                dst_ms.insert(empty_idx, new_plate)
            elif existing_plates:
                last_pl_idx = list(dst_ms).index(existing_plates[-1])
                dst_ms.insert(last_pl_idx + 1, new_plate)
            else:
                dst_ms.append(new_plate)

        # Copy <assemble> entries if present
        src_asm = src_ms.find("assemble")
        if src_asm is not None:
            dst_asm = dst_ms.find("assemble")
            if dst_asm is None:
                dst_asm = ET.SubElement(dst_ms, "assemble")
            for ai in src_asm.findall("assemble_item"):
                old_oid = ai.attrib.get("object_id")
                if old_oid in obj_id_map:
                    new_ai = ET.fromstring(ET.tostring(ai, encoding="utf-8"))
                    new_ai.attrib["object_id"] = obj_id_map[old_oid]
                    dst_asm.append(new_ai)

        # Merge Metadata/brim_ear_points.txt (painted brim ears) using 1-based <resources> ordinals
        merged_brim_bytes = None
        if "Metadata/brim_ear_points.txt" in src_names:
            src_bver, src_bentries = parse_brim_ear_points(zsrc.read("Metadata/brim_ear_points.txt"))
            dst_bver, dst_bentries = (0, [])
            if "Metadata/brim_ear_points.txt" in dst_names:
                dst_bver, dst_bentries = parse_brim_ear_points(zdst.read("Metadata/brim_ear_points.txt"))
            target_bver = max(src_bver, dst_bver)
            final_bentries = []
            for o_ord, payload in dst_bentries:
                if dst_bver == 0 and target_bver == 1:
                    payload = upgrade_brim_payload_v0_to_v1(payload)
                final_bentries.append((o_ord, payload))
            for s_ord, payload in src_bentries:
                if s_ord in src_ord_to_dst_ord:
                    if src_bver == 0 and target_bver == 1:
                        payload = upgrade_brim_payload_v0_to_v1(payload)
                    final_bentries.append((src_ord_to_dst_ord[s_ord], payload))
                    brim_ears_copied += 1
            if brim_ears_copied > 0:
                merged_brim_bytes = serialize_brim_ear_points(target_bver, final_bentries)

        # Merge Metadata/layer_heights_profile.txt (variable layer height) using 1-based <resources> ordinals
        merged_lh_bytes = None
        if "Metadata/layer_heights_profile.txt" in src_names:
            src_lh = parse_layer_heights_profile(zsrc.read("Metadata/layer_heights_profile.txt"))
            dst_lh = []
            if "Metadata/layer_heights_profile.txt" in dst_names:
                dst_lh = parse_layer_heights_profile(zdst.read("Metadata/layer_heights_profile.txt"))
            final_lh = list(dst_lh)
            for s_ord, payload in src_lh:
                if s_ord in src_ord_to_dst_ord:
                    final_lh.append((src_ord_to_dst_ord[s_ord], payload))
                    layer_heights_copied += 1
            if layer_heights_copied > 0:
                merged_lh_bytes = serialize_layer_heights_profile(final_lh)

        # Merge Metadata/custom_gcode_per_layer.xml (pauses / filament swaps / custom G-code)
        merged_cg_bytes = None
        if src_cg_root is not None:
            try:
                if "Metadata/custom_gcode_per_layer.xml" in dst_names:
                    dst_cg_root = ET.fromstring(zdst.read("Metadata/custom_gcode_per_layer.xml"))
                else:
                    dst_cg_root = ET.Element("custom_gcodes_per_layer")
                if empty_plate_el is not None:
                    for existing_pl in list(dst_cg_root.findall("plate")):
                        pi = existing_pl.find("plate_info")
                        if pi is not None and pi.attrib.get("id") == str(new_plater_id):
                            dst_cg_root.remove(existing_pl)
                for pl_el in src_cg_root.findall("plate"):
                    cloned_pl = ET.fromstring(ET.tostring(pl_el, encoding="utf-8"))
                    pi = cloned_pl.find("plate_info")
                    if pi is None:
                        pi = ET.SubElement(cloned_pl, "plate_info")
                    pi.attrib["id"] = str(new_plater_id)
                    for ly in cloned_pl.findall("layer"):
                        le_val = safe_int(ly.attrib.get("extruder", "0"), 0)
                        if le_val > 0 and le_val in slot_map:
                            ly.attrib["extruder"] = str(slot_map[le_val])
                    dst_cg_root.append(cloned_pl)
                    custom_gcode_copied += 1
                if custom_gcode_copied > 0:
                    merged_cg_bytes = ET.tostring(dst_cg_root, encoding="utf-8", xml_declaration=True)
            except Exception:
                merged_cg_bytes = None

        # Update 3D/_rels/3dmodel.model.rels
        ET.register_namespace("", NS_RELS)
        if "3D/_rels/3dmodel.model.rels" in dst_names:
            dst_rels = ET.fromstring(zdst.read("3D/_rels/3dmodel.model.rels"))
        else:
            dst_rels = ET.Element(f"{{{NS_RELS}}}Relationships")

        max_rid = 0
        for rel in dst_rels:
            rid = rel.attrib.get("Id", "")
            m = re.match(r"rel-(\d+)", rid)
            if m:
                max_rid = max(max_rid, int(m.group(1)))

        for new_zip_path in sorted(new_object_files.keys()):
            max_rid += 1
            ET.SubElement(dst_rels, f"{{{NS_RELS}}}Relationship", {
                "Target": "/" + new_zip_path,
                "Id": f"rel-{max_rid}",
                "Type": "http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel",
            })
        dst_rels_bytes = ET.tostring(dst_rels, encoding="utf-8", xml_declaration=True)
        ET.register_namespace("", NS_3MF)

        # Write atomically to temp file using ultra-fast raw ZIP copy for untouched entries
        thumb_map = {
            "Metadata/plate_1.png": f"Metadata/plate_{new_plater_id}.png",
            "Metadata/plate_1_small.png": f"Metadata/plate_{new_plater_id}_small.png",
            "Metadata/plate_no_light_1.png": f"Metadata/plate_no_light_{new_plater_id}.png",
            "Metadata/top_1.png": f"Metadata/top_{new_plater_id}.png",
            "Metadata/pick_1.png": f"Metadata/pick_{new_plater_id}.png",
        }
        replace_thumbs = {
            dst_t for src_t, dst_t in thumb_map.items()
            if src_t in src_names and (empty_plate_el is not None or dst_t not in dst_names)
        }

        skip = {"3D/3dmodel.model", "Metadata/model_settings.config", "3D/_rels/3dmodel.model.rels"} | replace_thumbs
        if dst_ps_modified:
            skip.add("Metadata/project_settings.config")
        if merged_brim_bytes is not None:
            skip.add("Metadata/brim_ear_points.txt")
        if merged_lh_bytes is not None:
            skip.add("Metadata/layer_heights_profile.txt")
        if merged_cg_bytes is not None:
            skip.add("Metadata/custom_gcode_per_layer.xml")

        tmp_out = target_3mf + ".bambu_bridge_tmp"
        with zipfile.ZipFile(tmp_out, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zout:
            for item_info in zdst.infolist():
                if item_info.filename in skip:
                    continue
                copy_zip_entry_raw(zdst, item_info, zout)

            # Add new object meshes
            for new_zip_path, data in new_object_files.items():
                zout.writestr(new_zip_path, data)

            # Add copied plate thumbnails under new_plater_id (raw copy)
            for src_t, dst_t in thumb_map.items():
                if src_t in src_names and (dst_t in replace_thumbs or dst_t not in dst_names):
                    copy_zip_entry_raw(zsrc, zsrc.getinfo(src_t), zout, dst_filename=dst_t)

            # Write updated metadata / extras
            if dst_ps_modified:
                zout.writestr(
                    "Metadata/project_settings.config",
                    json.dumps(dst_ps, indent=4, ensure_ascii=False).encode("utf-8"),
                )
            if merged_brim_bytes is not None:
                zout.writestr("Metadata/brim_ear_points.txt", merged_brim_bytes)
            if merged_lh_bytes is not None:
                zout.writestr("Metadata/layer_heights_profile.txt", merged_lh_bytes)
            if merged_cg_bytes is not None:
                zout.writestr("Metadata/custom_gcode_per_layer.xml", merged_cg_bytes)

            # Write updated core XMLs
            zout.writestr("3D/_rels/3dmodel.model.rels", dst_rels_bytes)
            zout.writestr("3D/3dmodel.model", ET.tostring(dst_m3d, encoding="utf-8", xml_declaration=True))
            zout.writestr("Metadata/model_settings.config", ET.tostring(dst_ms, encoding="utf-8", xml_declaration=True))

    shutil.move(tmp_out, target_3mf)
    elapsed_ms = int((time.perf_counter() - t_start) * 1000)
    return {
        "ok": True,
        "target_file": target_3mf,
        "new_plater_id": new_plater_id,
        "pasted_objects": pasted_count,
        "filaments_added": filaments_added,
        "brim_ears_copied": brim_ears_copied,
        "layer_heights_copied": layer_heights_copied,
        "custom_gcode_copied": custom_gcode_copied,
        "elapsed_ms": elapsed_ms,
    }


def main():
    if len(sys.argv) < 2:
        print(json.dumps({"ok": False, "error": "Missing command"}))
        sys.exit(1)
    cmd = sys.argv[1]
    try:
        if cmd == "inspect":
            path = sys.argv[2]
            thumb_dir = sys.argv[3] if len(sys.argv) > 3 else None
            print(json.dumps(inspect_3mf(path, thumb_dir), ensure_ascii=False))
        elif cmd == "extract":
            src = sys.argv[2]
            pid = sys.argv[3]
            out_path = sys.argv[4]
            print(json.dumps(extract_plate(src, pid, out_path), ensure_ascii=False))
        elif cmd == "paste":
            clip = sys.argv[2]
            tgt = sys.argv[3]
            bdir = sys.argv[4] if len(sys.argv) > 4 else None
            print(json.dumps(paste_plate(clip, tgt, bdir), ensure_ascii=False))
        else:
            print(json.dumps({"ok": False, "error": f"Unknown command: {cmd}"}))
            sys.exit(1)
    except Exception as e:
        print(json.dumps({"ok": False, "error": str(e)}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
