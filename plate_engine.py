import sys
import os
import re
import json
import uuid
import math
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

        # Keep only used <object>s in 3dmodel.model <resources> and collect referenced model files
        needed_object_files = set()
        for obj in list(resources.findall(f"{{{NS_3MF}}}object")):
            if obj.attrib.get("id") not in used_obj_ids:
                resources.remove(obj)
            else:
                for comp in obj.findall(f".//{{{NS_3MF}}}component"):
                    ppath = comp.attrib.get(f"{{{NS_PROD}}}path", "")
                    if ppath:
                        needed_object_files.add(ppath.lstrip("/"))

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

        # Write standalone clipboard 3MF
        os.makedirs(os.path.dirname(os.path.abspath(out_clipboard_3mf)), exist_ok=True)
        with zipfile.ZipFile(out_clipboard_3mf, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            # Essential standard files
            for f in ["[Content_Types].xml", "_rels/.rels", "Metadata/project_settings.config", "Metadata/slice_info.config", "Metadata/filament_sequence.json"]:
                if f in names:
                    zout.writestr(f, z.read(f))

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
                    zout.writestr(dst_t, z.read(src_t))

            # Copy needed object mesh files
            for obj_file in sorted(needed_object_files):
                if obj_file in names:
                    zout.writestr(obj_file, z.read(obj_file))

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
    """Surgically appends the plate from clipboard_3mf as a new plate inside target_3mf, preserving 100% of objects, coordinates, painting, modifiers, and per-object/plate settings."""
    if not os.path.exists(clipboard_3mf):
        raise FileNotFoundError("Clipboard is empty. Copy a plate first!")
    if not os.path.exists(target_3mf):
        raise FileNotFoundError(f"Target 3MF not found: {target_3mf}")

    if backup_dir:
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y%m%d_%H%M%S")
        bname = f"{os.path.basename(target_3mf)}.{ts}.bak"
        shutil.copy2(target_3mf, os.path.join(backup_dir, bname))

    with zipfile.ZipFile(clipboard_3mf, "r") as zsrc, zipfile.ZipFile(target_3mf, "r") as zdst:
        src_names = set(zsrc.namelist())
        dst_names = set(zdst.namelist())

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

        # Compute max IDs in destination so there are ZERO ID collisions
        max_obj_id = 0
        for obj in dst_res.findall(f"{{{NS_3MF}}}object"):
            oid = safe_int(obj.attrib.get("id", "0"))
            if oid > max_obj_id:
                max_obj_id = oid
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
                # Also scan sub-object IDs inside existing sub-model files so new IDs never collide
                try:
                    sub_txt = zdst.read(nm).decode("utf-8", errors="ignore")
                    for sub_m in re.finditer(r'<object\b[^>]*\bid="(\d+)"', sub_txt):
                        sid = safe_int(sub_m.group(1))
                        if sid > max_obj_id:
                            max_obj_id = sid
                except Exception:
                    pass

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

        # Allocate new globally unique IDs and remap object mesh files + sub-object IDs/UUIDs
        next_id_box = [max(max_obj_id, max_file_num) + 1]

        def alloc_id():
            val = next_id_box[0]
            next_id_box[0] += 1
            return val

        obj_id_map = {}
        file_path_map = {}
        sub_id_map = {}       # (old_ppath, old_sub_id) -> new_sub_id
        obj_part_id_map = {}  # (old_oid, old_sub_id) -> new_sub_id
        new_object_files = {}  # dst_zip_path -> bytes

        for src_obj in src_res.findall(f"{{{NS_3MF}}}object"):
            old_oid = src_obj.attrib.get("id")
            new_oid = str(alloc_id())
            obj_id_map[old_oid] = new_oid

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

        # Copy <object> metadata & parts into destination model_settings.config
        for src_ms_obj in src_ms.findall("object"):
            old_oid = src_ms_obj.attrib.get("id")
            if old_oid not in obj_id_map:
                continue
            new_ms_obj = ET.fromstring(ET.tostring(src_ms_obj, encoding="utf-8"))
            new_ms_obj.attrib["id"] = obj_id_map[old_oid]
            for part in new_ms_obj.findall("part"):
                old_pid = part.attrib.get("id", "")
                if (old_oid, old_pid) in obj_part_id_map:
                    part.attrib["id"] = obj_part_id_map[(old_oid, old_pid)]
                if "uuid" in part.attrib:
                    part.attrib["uuid"] = str(uuid.uuid4())
            # Insert before first <plate> for clean structure
            plates_in_dst = dst_ms.findall("plate")
            if plates_in_dst:
                insert_idx = list(dst_ms).index(plates_in_dst[0])
                dst_ms.insert(insert_idx, new_ms_obj)
            else:
                dst_ms.append(new_ms_obj)

        # Copy <plate> entry into destination model_settings.config
        src_plate = src_ms.find("plate")
        if src_plate is not None:
            new_plate = ET.Element("plate")
            for md in src_plate.findall("metadata"):
                k = md.attrib.get("key")
                v = md.attrib.get("value", "")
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
                ET.SubElement(new_plate, "metadata", {"key": k, "value": v})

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
                    t = parse_transform(new_ai.attrib.get("offset", "0 0 0"))
                    dst_asm.append(new_ai)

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

        # Write atomically to temp file then replace target_3mf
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

        tmp_out = target_3mf + ".bambu_bridge_tmp"
        with zipfile.ZipFile(tmp_out, "w", compression=zipfile.ZIP_DEFLATED) as zout:
            skip = {"3D/3dmodel.model", "Metadata/model_settings.config", "3D/_rels/3dmodel.model.rels"} | replace_thumbs
            for item_info in zdst.infolist():
                if item_info.filename in skip:
                    continue
                zout.writestr(item_info, zdst.read(item_info.filename))

            # Add new object meshes
            for new_zip_path, data in new_object_files.items():
                zout.writestr(new_zip_path, data)

            # Add copied plate thumbnails under new_plater_id
            for src_t, dst_t in thumb_map.items():
                if src_t in src_names and (dst_t in replace_thumbs or dst_t not in dst_names):
                    zout.writestr(dst_t, zsrc.read(src_t))

            # Write updated core XMLs
            zout.writestr("3D/_rels/3dmodel.model.rels", dst_rels_bytes)
            zout.writestr("3D/3dmodel.model", ET.tostring(dst_m3d, encoding="utf-8", xml_declaration=True))
            zout.writestr("Metadata/model_settings.config", ET.tostring(dst_ms, encoding="utf-8", xml_declaration=True))

    shutil.move(tmp_out, target_3mf)
    return {
        "ok": True,
        "target_file": target_3mf,
        "new_plater_id": new_plater_id,
        "pasted_objects": pasted_count,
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
