import os
import shutil
import uuid
import struct
import base64
from datetime import datetime
from PIL import Image
from ts4.dbpf import Package, IndexEntry

def create_tattoo_package(png_path, out_path, options):
    """
    Создает .package файл татуировки путем патчинга шаблона.
    options = {
        'body_type': int,
        'ages_flags': int,
        'gender_flags': int,
        'catalog_thumb': str (path or None),
        'swatch_thumb': str (path or None),
        'swatch_color': str (hex color '#RRGGBB')
    }
    """
    try:
        template_path = os.path.join('ts4', 'templates', 'testtattoo.package')
        if not os.path.exists(template_path):
            return "Ошибка: Не найден шаблон testtattoo.package в ts4/templates/"
        
        # Open template
        pkg = Package(template_path)
        
        # Generate new instances
        new_casp_inst = uuid.uuid4().int & 0xFFFFFFFFFFFFFFFF
        new_tex_inst = uuid.uuid4().int & 0xFFFFFFFFFFFFFFFF
        
        old_casp_inst = 0xA2E0C1E982BD5C5E
        old_tex_inst = 0x788C2B25374A3711
        
        out_entries = []
        
        for entry in pkg.entries:
            data = pkg.read(entry)
            
            if entry.type == 0x034AEECB:
                # CAS Part
                data = bytearray(data)
                v = struct.unpack_from('<I', data, 0)[0]
                old_tgi_off = struct.unpack_from('<I', data, 4)[0]

                target_bt = int(options.get('body_type', 51))
                gender_flags = int(options.get('gender_flags', 0x3000))
                ages_flags = int(options.get('ages_flags', 0x0078))
                age_gender = ages_flags | gender_flags

                # 1. Update Name (starts at offset 12 with 7-bit encoded length prefix + UTF-16BE)
                author = options.get('author', 'Creator')
                time_str = datetime.now().strftime("%Y%m%d%H%M%S%f")[:-2]
                new_name = f"{author}_Tattoo_Sims4Viewer_{time_str}"
                new_name_b = new_name.encode('utf-16-be')

                def _string7_prefix(n):
                    out = bytearray()
                    while True:
                        byte = n & 0x7F
                        n >>= 7
                        if n:
                            out.append(byte | 0x80)
                        else:
                            out.append(byte)
                            return bytes(out)

                p = 12
                old_len = 0
                shift = 0
                while True:
                    byte = data[p]
                    p += 1
                    old_len |= (byte & 0x7F) << shift
                    if not byte & 0x80:
                        break
                    shift += 7
                old_end = p + old_len

                new_field = _string7_prefix(len(new_name_b)) + new_name_b
                diff = len(new_field) - (old_end - 12)
                new_tgi_off = old_tgi_off + diff

                new_data = bytearray(data[:12]) + bytearray(new_field) + bytearray(data[old_end:])
                new_data[4:8] = struct.pack('<I', new_tgi_off)
                new_name_end = 12 + len(new_field)

                # 2. Generate unique outfit_id (CAS PartId) so separate items aren't merged as swatches
                new_outfit_id = int(options.get('outfit_id') or ((uuid.uuid4().int & 0x7FFFFFFF) or 1))
                new_data[new_name_end + 6 : new_name_end + 10] = struct.pack('<I', new_outfit_id)

                # 3. Patch Texture Instance
                new_data = bytearray(bytes(new_data).replace(struct.pack('<Q', old_tex_inst), struct.pack('<Q', new_tex_inst)))

                # 4. Dynamically locate tags_end to find exact offsets of body_type, age_gender, and swatch_color
                p2 = new_name_end + 14 + (2 if v >= 39 else 1)
                if v >= 50:
                    p2 += 2
                if v >= 51:
                    cnt = struct.unpack_from('<i', new_data, p2)[0]
                    p2 += 4 + cnt * 8
                else:
                    p2 += 16 if v >= 41 else 8
                p2 += 8 if v > 36 else 4
                tag_count = struct.unpack_from('<i', new_data, p2)[0]
                tag_size = 6 if v >= 37 else 4
                tags_end = p2 + 4 + tag_count * tag_size

                tp2 = tags_end + 12  # price, title, desc
                if v >= 0x2B:
                    tp2 += 4
                tp2 += 1  # texture_space

                body_type_pos = tp2
                age_gender_pos = tp2 + 8

                # Записываем точные динамические поля BodyType и AgeGender
                new_data[body_type_pos:body_type_pos + 4] = struct.pack('<I', target_bt)
                new_data[age_gender_pos:age_gender_pos + 4] = struct.pack('<I', age_gender)

                # 5. Update Swatch Color
                tp2 += 12  # body_type, body_sub_type, age_gender
                if v >= 32:
                    tp2 += 4  # species
                if v >= 34:
                    tp2 += 12  # pack_id, pack_flags, 9 skip
                else:
                    u2 = new_data[tp2]
                    tp2 += 1
                    if u2 > 0:
                        tp2 += 1

                color_count = new_data[tp2]
                tp2 += 1
                swatch_hex = str(options.get('swatch_color', '#000000') or '#000000').strip().lstrip('#')
                if color_count > 0 and len(swatch_hex) == 6:
                    try:
                        r_val = int(swatch_hex[0:2], 16)
                        g_val = int(swatch_hex[2:4], 16)
                        b_val = int(swatch_hex[4:6], 16)
                        argb = (0xFF << 24) | (r_val << 16) | (g_val << 8) | b_val
                        new_data[tp2:tp2 + 4] = struct.pack('<I', argb)
                    except ValueError:
                        pass

                # 6. Update TGI-relative fields before TGI position
                tgi_pos = new_tgi_off + 8
                extra_tail = 0
                if v >= 29:
                    extra_tail += 1
                if v >= 42:
                    extra_tail += 1
                if v >= 49:
                    extra_tail += 1
                if v >= 52:
                    extra_tail += 1
                uv_pos = tgi_pos - extra_tail - 4

                # uv_override (AdditionalTextureSpace / sharedUVMapSpace)
                new_data[uv_pos:uv_pos + 4] = struct.pack('<I', target_bt)
                # Shadow map index must be 0 for tattoos / overlays
                new_data[uv_pos - 6] = 0
                # CompositionMethod
                new_data[uv_pos - 5] = int(options.get('composition_method', 1))

                # 7. Apply Fashion Choice tags (Category 111) via cas_editor so the item is never hidden by CAS filters
                from ts4 import cas_editor
                is_m = bool(gender_flags & 0x1000)
                is_f = bool(gender_flags & 0x2000)
                new_data = bytearray(cas_editor.patch_casp_data(new_data, {
                    'bodyType': target_bt,
                    'fashionChoice': {
                        'Masculine': is_m or (not is_m and not is_f),
                        'Feminine': is_f or (not is_m and not is_f)
                    }
                }))

                out_entries.append((0x034AEECB, 0x80000000, new_casp_inst, bytes(new_data)))
                
            elif entry.type == 0x3453CF95:
                # Texture RLE2
                # Convert the image to RLE2 directly!
                img = Image.open(png_path).convert('RGBA')
                from ts4.dxt5 import create_rle2
                rle2_data = create_rle2(img)
                
                # We write the new entry with type 0x3453CF95 and group 0x80000000
                out_entries.append((0x3453CF95, 0x80000000, new_tex_inst, rle2_data))
                
            elif entry.type == 0x3C1AF1F2:
                # We handle thumbnails manually later
                pass
            else:
                out_entries.append((entry.type, entry.group, entry.instance, pkg.read(entry)))

        # Append Thumbnails if provided (after the loop)
        import io
        male_thumb_b64 = options.get('male_thumbnail')
        female_thumb_b64 = options.get('female_thumbnail')
        
        if male_thumb_b64:
            if ',' in male_thumb_b64:
                male_thumb_b64 = male_thumb_b64.split(',')[1]
            raw_data = base64.b64decode(male_thumb_b64)
            thumb_img = Image.open(io.BytesIO(raw_data)).convert('RGBA')
            thumb_img = thumb_img.resize((104, 148), Image.Resampling.LANCZOS)
            bg = Image.new('RGB', (104, 148), (200, 200, 200)) # gray background
            bg.paste(thumb_img, mask=thumb_img.split()[3])
            out_io = io.BytesIO()
            bg.save(out_io, format='JPEG', quality=95)
            male_thumb_data = out_io.getvalue()
            out_entries.append((0x3C1AF1F2, 0x00000102, new_casp_inst, male_thumb_data))
            
        if female_thumb_b64:
            if ',' in female_thumb_b64:
                female_thumb_b64 = female_thumb_b64.split(',')[1]
            raw_data = base64.b64decode(female_thumb_b64)
            thumb_img = Image.open(io.BytesIO(raw_data)).convert('RGBA')
            thumb_img = thumb_img.resize((104, 148), Image.Resampling.LANCZOS)
            bg = Image.new('RGB', (104, 148), (200, 200, 200)) # gray background
            bg.paste(thumb_img, mask=thumb_img.split()[3])
            out_io = io.BytesIO()
            bg.save(out_io, format='JPEG', quality=95)
            female_thumb_data = out_io.getvalue()
            out_entries.append((0x3C1AF1F2, 0x00000002, new_casp_inst, female_thumb_data))

        # Write to disk manually
        with open(out_path, 'wb') as f:
            f.write(b'DBPF')
            f.write(struct.pack('<II', 2, 1)) # version 2.1
            f.write(b'\x00' * 24)
            f.write(struct.pack('<I', len(out_entries))) # count
            f.write(b'\x00' * 4) # unknown
            f.write(struct.pack('<I', len(out_entries) * 32 + 4)) # index size (entries + flags)
            f.write(b'\x00' * 12)
            f.write(struct.pack('<I', 3)) # index version
            # index position will be updated later
            f.write(struct.pack('<I', 0))
            # Reserved tail of the DBPF 2.1 header: the header is EXACTLY 96 bytes.
            # Resource data must start at offset 96, otherwise the game treats the package as corrupted.
            f.write(b'\x00' * 28)
            assert f.tell() == 96
            
            # Write data
            index_data = bytearray()
            import zlib
            for t, g, inst, d in out_entries:
                offset = f.tell()
                
                if t == 0x034AEECB:
                    # Compress CAS Part
                    compressed_d = zlib.compress(d)
                    f.write(compressed_d)
                    size = len(compressed_d)
                    memsize = len(d)
                    sz_flag = size | 0x80000000
                    comp_comm = 0x5A42 | (1 << 16) # compression=0x5A42, committed=1
                else:
                    # Leave image resources (Thumbnails, RLE2) uncompressed
                    f.write(d)
                    size = len(d)
                    memsize = len(d)
                    sz_flag = size | 0x80000000 # Must set this flag so S4S expects the 32-byte index entry
                    comp_comm = 0x0000 | (1 << 16) # compression=0x0000 (uncompressed), committed=1
                
                index_data.extend(struct.pack('<IIIIIII', t, g, (inst >> 32) & 0xFFFFFFFF, inst & 0xFFFFFFFF, offset, sz_flag, memsize))
                index_data.extend(struct.pack('<I', comp_comm))
                
            # Rewrite header with correct index size
            f.seek(44)
            f.write(struct.pack('<I', len(index_data) + 4)) # index size (entries + flags)
            
            # Write index
            f.seek(0, 2) # EOF
            idx_pos = f.tell()
            f.write(struct.pack('<I', 0)) # Flags
            f.write(index_data)
            
            # Fix idx pos
            f.seek(64)
            f.write(struct.pack('<I', idx_pos))
        return None # Success
        
    except Exception as e:
        import traceback
        traceback.print_exc()
        return str(e)
