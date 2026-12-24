"""사진 이름을 '촬영날짜_순번' 형식(예: 2026-05-03_001.jpg)으로 바꿉니다.

촬영날짜는 JPEG의 EXIF 촬영일시(DateTimeOriginal)를 쓰고,
EXIF가 없으면 파일 수정 시각을 씁니다. 순번은 날짜별로 촬영 시각 순서대로 매깁니다.

기본은 미리보기(dry-run)로, 바뀔 이름 목록만 보여 줍니다.

    py -3 rename_photos.py              # 사진 폴더 미리보기
    py -3 rename_photos.py 사진 --apply  # 실제로 이름 변경
"""
import argparse
import struct
import sys
import uuid
from datetime import datetime
from pathlib import Path

PHOTO_EXTS = {".jpg", ".jpeg", ".png", ".heic", ".gif", ".bmp", ".webp"}
TAG_EXIF_IFD = 0x8769
TAG_DATETIME = 0x0132
TAG_DATETIME_ORIGINAL = 0x9003


def _read_ifd(tiff: bytes, offset: int, endian: str) -> dict:
    """IFD 하나를 읽어 {태그: (형식, 개수, 값 또는 오프셋 위치)}를 돌려줍니다."""
    count = struct.unpack_from(endian + "H", tiff, offset)[0]
    entries = {}
    for i in range(count):
        pos = offset + 2 + i * 12
        tag, typ, n = struct.unpack_from(endian + "HHI", tiff, pos)
        entries[tag] = (typ, n, pos + 8)
    return entries


def _ascii_value(tiff: bytes, entry, endian: str) -> str:
    typ, n, value_pos = entry
    if n <= 4:
        raw = tiff[value_pos:value_pos + n]
    else:
        start = struct.unpack_from(endian + "I", tiff, value_pos)[0]
        raw = tiff[start:start + n]
    return raw.split(b"\x00")[0].decode("ascii", "ignore")


def exif_datetime(path: Path):
    """JPEG에서 EXIF 촬영일시를 읽습니다. 없거나 읽을 수 없으면 None."""
    try:
        data = path.read_bytes()
        if data[:2] != b"\xff\xd8":
            return None
        pos = 2
        while pos + 4 <= len(data) and data[pos] == 0xFF:
            marker = data[pos + 1]
            length = struct.unpack_from(">H", data, pos + 2)[0]
            segment = data[pos + 4:pos + 2 + length]
            if marker == 0xE1 and segment[:6] == b"Exif\x00\x00":
                tiff = segment[6:]
                endian = "<" if tiff[:2] == b"II" else ">"
                ifd0 = _read_ifd(tiff, struct.unpack_from(endian + "I", tiff, 4)[0], endian)
                text = None
                if TAG_EXIF_IFD in ifd0:
                    exif_off = struct.unpack_from(endian + "I", tiff, ifd0[TAG_EXIF_IFD][2])[0]
                    exif_ifd = _read_ifd(tiff, exif_off, endian)
                    if TAG_DATETIME_ORIGINAL in exif_ifd:
                        text = _ascii_value(tiff, exif_ifd[TAG_DATETIME_ORIGINAL], endian)
                if not text and TAG_DATETIME in ifd0:
                    text = _ascii_value(tiff, ifd0[TAG_DATETIME], endian)
                return datetime.strptime(text.strip(), "%Y:%m:%d %H:%M:%S") if text else None
            if marker == 0xDA:  # 이미지 데이터 시작: 더 볼 메타데이터 없음
                break
            pos += 2 + length
    except (OSError, ValueError, struct.error):
        pass
    return None


def taken_at(path: Path):
    dt = exif_datetime(path)
    if dt:
        return dt, "EXIF"
    return datetime.fromtimestamp(path.stat().st_mtime), "수정시각"


def plan_renames(folder: Path):
    photos = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in PHOTO_EXTS]
    infos = sorted(((taken_at(p), p) for p in photos), key=lambda x: (x[0][0], x[1].name.lower()))
    counters = {}
    plan = []
    for (dt, source), path in infos:
        day = dt.strftime("%Y-%m-%d")
        counters[day] = counters.get(day, 0) + 1
        new_name = f"{day}_{counters[day]:03d}{path.suffix.lower()}"
        plan.append((path, folder / new_name, dt, source))
    return plan


def apply_renames(plan):
    # 새 이름이 다른 원본 이름과 겹칠 수 있으므로 임시 이름을 거쳐 두 단계로 바꿉니다.
    temp = []
    for src, dst, _, _ in plan:
        if src == dst:
            continue
        tmp = src.with_name(f".renaming_{uuid.uuid4().hex}{src.suffix}")
        src.rename(tmp)
        temp.append((tmp, dst))
    for tmp, dst in temp:
        if dst.exists():
            sys.exit(f"이미 있는 파일이라 중단합니다: {dst} (임시 파일: {tmp})")
        tmp.rename(dst)


def main():
    parser = argparse.ArgumentParser(description="사진 이름을 촬영날짜_순번으로 변경")
    parser.add_argument("folder", nargs="?", default="사진")
    parser.add_argument("--apply", action="store_true", help="실제로 이름을 바꿈")
    args = parser.parse_args()

    folder = Path(args.folder).resolve()
    if not folder.is_dir():
        sys.exit(f"폴더가 없습니다: {folder}")

    plan = plan_renames(folder)
    if not plan:
        print("이름을 바꿀 사진이 없습니다.")
        return

    print(f"{'[실제 변경]' if args.apply else '[미리보기 - 바꾸지 않음]'} {folder}\n")
    width = max(len(src.name) for src, *_ in plan)
    for src, dst, dt, source in plan:
        mark = "  (그대로)" if src == dst else ""
        print(f"  {src.name:<{width}}  ->  {dst.name}   [{source} {dt:%Y-%m-%d %H:%M}]{mark}")

    if args.apply:
        apply_renames(plan)
    print(f"\n총 {len(plan)}개 사진", "이름 변경 완료" if args.apply else "(바꾸려면 --apply)")


if __name__ == "__main__":
    main()
